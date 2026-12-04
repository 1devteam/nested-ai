"""Measure actual PostgreSQL execution of the combined synthetic operation model."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import platform
import os
import random
from time import perf_counter_ns
from typing import Callable

from compose03 import Admission, Grant, Lifecycle, Scheduling, fingerprint
from compose03_postgres import PostgresRepository, connect, initialize
from empirical_observer import measure, summarize, write_receipt

SEED = 56903
LEVELS = (1, 4, 8)
UNIQUE = 12
DUPLICATES = 3


def parallel(label: str, tasks: list[tuple[str, Callable]], workers: int) -> tuple[list[dict], dict]:
    start = perf_counter_ns()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        rows = list(pool.map(lambda task: measure(label, task[0], task[1]), tasks))
    elapsed = (perf_counter_ns()-start)/1_000_000_000
    return rows, {**summarize(rows), "wall_seconds": elapsed,
                  "operations_per_second": len(rows)/elapsed, "workers": workers}


def audit(tenant: str, backend: str = "aggregate") -> dict:
    """Read committed database state independently, with SQL read-only transaction."""
    with connect() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        root = {"aggregate": "compose03_empirical.aggregate", "relational": "compose03_relational.snapshot"}[backend]
        row = conn.execute(f"""WITH root AS (SELECT body FROM {root}),
          commands AS (SELECT key, value FROM root, jsonb_each(body->'commands')
                       WHERE value->>'tenant'=%s),
          events AS (SELECT value FROM root, jsonb_each(body->'events')),
          occurrences AS (SELECT value FROM root, jsonb_each(body->'occurrences')),
          effects AS (SELECT value FROM root, jsonb_each(body->'effects')),
          receipts AS (SELECT value FROM root, jsonb_each(body->'receipts'))
          SELECT (SELECT count(*) FROM commands),
                 (SELECT count(*) FROM commands WHERE value->>'state'='succeeded'),
                 (SELECT count(*) FROM events JOIN commands ON events.value->>'command'=commands.key),
                 (SELECT count(*) FROM occurrences JOIN commands ON occurrences.value->>'command'=commands.key),
                 (SELECT count(*) FROM effects JOIN commands ON effects.value->>'command'=commands.key),
                 (SELECT count(*) FROM receipts JOIN commands ON receipts.value->>'command'=commands.key),
                 (SELECT count(*) FROM commands c WHERE (c.value->>'version')::int <>
                    (SELECT count(*) FROM events e WHERE e.value->>'command'=c.key))""",
          (tenant,)).fetchone()
    return dict(zip(("commands","succeeded","events","occurrences","effects","receipts","version_mismatch"), row))


def run(output: Path, backend: str = "aggregate") -> int:
    if backend == "aggregate":
        initialize()
        repo = PostgresRepository()
    elif backend == "relational":
        from compose03_relational import RelationalRepository, initialize as init_relational
        init_relational()
        repo = RelationalRepository()
    else:
        raise ValueError("Unsupported backend")
    a, l = Admission(repo), Lifecycle(repo)
    s = Scheduling(repo,a)
    rng = random.Random(SEED)
    checks = []
    observations = []
    phases = []
    def check(name: str, expected, actual) -> None:
        checks.append({"id":name,"expected":expected,"actual":actual,"passed":expected==actual})
    intent = {"paid":False,"deadline":40,"effects":{"e":{"target":"synthetic"}}}
    for workers in LEVELS:
        tenant, principal, schedule = f"tenant-{workers}","principal","schedule"
        grant = Grant(tenant,principal,fingerprint(intent),30)
        check(f"{tenant}:config",True,s.configure(tenant,schedule,principal,UNIQUE,intent))
        def submit(i: int, **kwargs):
            return s.submit(tenant,schedule,principal,"manual",f"slot-{i}",1,intent,grant,**kwargs)
        before = repo.snapshot()
        row = measure("admission_rollback",tenant,lambda:submit(-1,fault=True))
        observations.append(row)
        check(f"{tenant}:rollback_return",None,row["result"])
        check(f"{tenant}:rollback_state",before,repo.snapshot())
        tasks = [(f"{tenant}:{i}:{repeat}",lambda i=i:submit(i))
                 for i in range(UNIQUE) for repeat in range(DUPLICATES)]
        rng.shuffle(tasks)
        rows, stats = parallel("scheduled_admission",tasks,workers)
        observations.extend(rows); phases.append({"phase":"scheduled_admission",**stats})
        keys = sorted({row["result"] for row in rows if row["result"] is not None})
        check(f"{tenant}:ack_count",UNIQUE*DUPLICATES,sum(row["result"] is not None for row in rows))
        check(f"{tenant}:unique",UNIQUE,len(keys))
        check(f"{tenant}:cap",None,submit(999))
        s.pause(tenant,schedule,delete=True)
        check(f"{tenant}:historical_readback",True,submit(0) in keys)
        tasks = [(f"{tenant}:{i}:{w}",lambda k=k,w=w:l.claim(k,tenant,f"worker-{w}"))
                 for i,k in enumerate(keys) for w in range(2)]
        rng.shuffle(tasks)
        rows, stats = parallel("claim",tasks,workers)
        observations.extend(rows); phases.append({"phase":"claim",**stats})
        check(f"{tenant}:claim_winners",UNIQUE,sum(row["result"]==1 for row in rows))
        state = repo.snapshot()
        owners = [(k,state["commands"][k]["worker"]) for k in keys]
        tasks = [(f"{tenant}:{i}",lambda k=k,w=w:l.effect(k,w,1,"e",{"target":"synthetic"}))
                 for i,(k,w) in enumerate(owners)]
        rows, stats = parallel("effect",tasks,workers)
        observations.extend(rows); phases.append({"phase":"effect",**stats})
        check(f"{tenant}:effect_count",UNIQUE,sum(row["result"] is True for row in rows))
        tasks = [(f"{tenant}:{i}",lambda i=i,k=k,w=w:l.receipt(k,w,1,"e",f"r-{i}","SUCCESS",f"digest-{i}"))
                 for i,(k,w) in enumerate(owners)]
        rows, stats = parallel("receipt",tasks,workers)
        observations.extend(rows); phases.append({"phase":"receipt",**stats})
        check(f"{tenant}:receipt_count",UNIQUE,sum(row["result"] is True for row in rows))
        tasks = [(f"{tenant}:{i}",lambda k=k,w=w:l.finish(k,w,1,"artifact",True))
                 for i,(k,w) in enumerate(owners)]
        rows, stats = parallel("finish",tasks,workers)
        observations.extend(rows); phases.append({"phase":"finish",**stats})
        check(f"{tenant}:finish_count",UNIQUE,sum(row["result"] is True for row in rows))
        check(f"{tenant}:sql_audit",{"commands":UNIQUE,"succeeded":UNIQUE,"events":UNIQUE*5,
            "occurrences":UNIQUE,"effects":UNIQUE,"receipts":UNIQUE,"version_mismatch":0},audit(tenant,backend))
    # Separate, sequential cancellation/lease-expiry case: logical time, real DB writes.
    tenant="recovery"
    grant=Grant(tenant,"p",fingerprint(intent),30)
    key=a.submit(tenant,"p","recovery-key",intent,grant)
    check("recovery:claim",1,l.claim(key,tenant,"w"))
    check("recovery:intent",True,l.effect(key,"w",1,"e",{"target":"synthetic"}))
    check("recovery:cancel",True,l.cancel(key,tenant,"p","stop"))
    repo.now=6
    row=measure("recover","recovery",lambda:l.recover(key))
    observations.append(row)
    check("recovery:return",True,row["result"])
    check("recovery:state","reconciliation_required",repo.snapshot()["commands"][key]["state"])
    check("recovery:stale_receipt",False,l.receipt(key,"w",1,"e","late","SUCCESS","digest"))
    with connect() as conn:
        version=conn.execute("SHOW server_version").fetchone()[0]
    errors=sum(row["error"] is not None for row in observations)
    check("unexpected_operation_errors",0,errors)
    receipt={"schema_version":1,"evidence_class":"disposable_postgresql",
        "qualification":"BOUNDED_EMPIRICAL_NOT_APPLICATION_PROOF",
        "revision":os.environ.get("SUBJECT_SHA","local-unpinned"),"seed":SEED,"backend":backend,
        "environment":{"python":platform.python_version(),"platform":platform.platform(),"postgres":version},
        "workload":{"workers":LEVELS,"unique_per_level":UNIQUE,"duplicates_per_identity":DUPLICATES},
        "limitations":[("Single JSONB aggregate lock serializes all writes." if backend=="aggregate" else
            "Scoped advisory locks and relational rows; transaction reads limited to declared scope; no production throughput claim."),
            "Synthetic logical clock, grants, worker identity, provider receipts and artifact proof.",
            "Connection setup included in latency; no isolated lock wait measurement.",
            "No authenticated actor proof, full lifecycle, actual provider or transport integration; relational schema is simulation-only."],
        "checks":checks,"phases":phases,"observations":observations,
        "final_state":repo.snapshot(),"passed":all(check["passed"] for check in checks)}
    write_receipt(output,receipt)
    print(f"EMPIRICAL checks={len(checks)} passed={sum(c['passed'] for c in checks)} observations={len(observations)} errors={errors}")
    for phase in phases:
        print(f"MEASURE workers={phase['workers']} phase={phase['phase']} n={phase['count']} p50_ms={phase['p50_ms']:.3f} p95_ms={phase['p95_ms']:.3f} ops_s={phase['operations_per_second']:.3f}")
    return 0 if receipt["passed"] else 1


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--backend",choices=("aggregate","relational"),default="aggregate")
    args=parser.parse_args()
    raise SystemExit(run(args.output,args.backend))
