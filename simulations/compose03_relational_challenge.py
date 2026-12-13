"""Adversarial database checks for the refined relational simulation adapter."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event
from time import perf_counter_ns, sleep
import os
import platform

import psycopg

from compose03 import Admission, Grant, Lifecycle, Scheduling, fingerprint, identity
from compose03_postgres import connect
from compose03_relational import RelationalRepository
from empirical_observer import measure, write_receipt


def run(output: Path) -> int:
    """Use the already-qualified matched schema; add isolated challenge tenants."""
    repo=RelationalRepository()
    a,l=Admission(repo),Lifecycle(repo)
    s=Scheduling(repo,a)
    checks,observations=[],[]
    def check(name,expected,actual):
        checks.append({"id":name,"expected":expected,"actual":actual,"passed":expected==actual})
    intent={"paid":False,"deadline":40,"effects":{"e":{"target":"probe"}}}
    tenant="boundary"
    other="boundary-other"
    grant=Grant(tenant,"p",fingerprint(intent),30)
    foreign=Grant(other,"p",fingerprint(intent),30)
    k1=a.submit(tenant,"p","a",intent,grant)
    k2=a.submit(tenant,"p","b",intent,grant)
    k3=a.submit(other,"p","c",intent,foreign)
    check("distinct_commands",3,len({k1,k2,k3}))
    # Server-observed contention on one command must not block unrelated work.
    started=Event()
    def waiting_claim():
        with connect() as conn:
            waiting_claim.pid=conn.info.backend_pid
            started.set()
            return measure("same_command_lock","blocked",lambda:conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                (identity("command",k1),)).fetchone() is not None)
    with ThreadPoolExecutor(max_workers=2) as pool:
        with connect() as holder:
            holder.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",(identity("command",k1),))
            wait=pool.submit(waiting_claim)
            if not started.wait(5):
                raise TimeoutError("Waiter did not start")
            blocked=False
            with connect() as observer:
                for _ in range(100):
                    if holder.info.backend_pid in observer.execute(
                        "SELECT pg_blocking_pids(%s)",(waiting_claim.pid,)).fetchone()[0]:
                        blocked=True
                        break
                    sleep(.01)
            check("server_confirmed_same_command_block",True,blocked)
            unrelated=pool.submit(measure,"unrelated_claim","independent",lambda:l.claim(k2,tenant,"w2"))
            row=unrelated.result(timeout=5)
            observations.append(row)
            check("unrelated_claim_before_release",1,row["result"])
            check("same_command_still_waiting",False,wait.done())
            holder.commit()
        row=wait.result(timeout=5)
        observations.append(row)
        check("same_command_lock_released",True,row["result"])
    check("claim_first",1,l.claim(k1,tenant,"w1"))
    check("claim_other",1,l.claim(k3,other,"w3"))
    for k,w in ((k1,"w1"),(k2,"w2"),(k3,"w3")):
        check("effect:"+w,True,l.effect(k,w,1,"e",{"target":"probe"}))
    # Collision witness must be loaded across commands of the same tenant.
    barrier=Barrier(2)
    def receipt(k,w):
        barrier.wait(timeout=5)
        return measure("receipt_collision",w,lambda:l.receipt(k,w,1,"e","shared","SUCCESS","digest"))
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(receipt,k,w) for k,w in ((k1,"w1"),(k2,"w2"))]
        rows=[f.result(timeout=15) for f in futures]
    observations.extend(rows)
    check("one_receipt_collision_winner",1,sum(r["result"] is True for r in rows))
    check("one_receipt_collision_rejected",1,sum(r["result"] is False for r in rows))
    check("cross_tenant_receipt_id_allowed",True,l.receipt(k3,"w3",1,"e","shared","SUCCESS","digest"))
    loser,worker=(k2,"w2") if rows[0]["result"] else (k1,"w1")
    before=repo.snapshot()
    check("receipt_rollback_return",False,l.receipt(loser,worker,1,"e","rolled","SUCCESS","digest",fault=True))
    check("receipt_rollback_state",before,repo.snapshot())
    check("cross_tenant_claim_rejected",None,l.claim(k1,other,"intruder"))
    check("cross_tenant_cancel_rejected",False,l.cancel(k1,other,"p","bad"))
    check("cross_tenant_readback_rejected",None,a.readback(k1,other,"p",True))
    with connect() as conn:
        command_scope=repo.read_scope(conn,("command",k1,"shared"))
        admission_scope=repo.read_scope(conn,("admission",tenant))
    check("command_scope_exact",[k1],sorted(command_scope["commands"]))
    check("admission_scope_tenant_only",True,all(r["tenant"]==tenant for r in admission_scope["commands"].values()))
    check("admission_scope_no_lifecycle_history",True,all(not admission_scope[n] for n in ("attempts","effects","receipts","events")))
    def denied(name,statement,args,code):
        """Require the intended SQLSTATE and verify no committed mutation."""
        before=repo.snapshot()
        try:
            with connect() as conn:
                conn.execute(statement,args)
            actual="accepted"
        except psycopg.Error as exc:
            actual=exc.sqlstate
        check(name,code,actual)
        check(name+":unchanged",before,repo.snapshot())
    denied("foreign_tenant_event","INSERT INTO compose03_relational.events VALUES (%s,%s,%s,99,'forged')",
           ("forged-event",other,k1),"23503")
    denied("foreign_tenant_attempt","INSERT INTO compose03_relational.attempts VALUES (%s,%s,%s,'w',99,5)",
           ("forged-attempt",other,k1),"23503")
    denied("orphan_effect_inventory","INSERT INTO compose03_relational.effects VALUES (%s,%s,%s,'unknown',1,'x','intent')",
           ("forged-effect",tenant,k1),"23503")
    denied("duplicate_event_version","INSERT INTO compose03_relational.events VALUES (%s,%s,%s,1,'forged')",
           ("duplicate-event",tenant,k1),"23505")
    denied("immutable_receipt","UPDATE compose03_relational.receipts SET digest='forged' WHERE key=%s",
           (identity(tenant,"shared"),),"23514")
    denied("immutable_event","DELETE FROM compose03_relational.events WHERE command=%s",(k1,),"23514")
    denied("immutable_inventory","UPDATE compose03_relational.required_effects SET payload='{}' WHERE command=%s",(k1,),"23514")
    check("schedule_configured",True,s.configure(tenant,"job","p",1,intent))
    before=repo.snapshot()
    check("scheduled_atomic_rollback",None,s.submit(tenant,"job","p","manual","slot",1,intent,grant,fault=True))
    check("scheduled_atomic_rollback_state",before,repo.snapshot())
    key=s.submit(tenant,"job","p","manual","slot",1,intent,grant)
    check("schedule_replay",key,s.submit(tenant,"job","p","manual","slot",1,intent,grant))
    check("schedule_cap",None,s.submit(tenant,"job","p","manual","extra",1,intent,grant))
    check("unexpected_observation_errors",0,sum(r["error"] is not None for r in observations))
    with connect() as conn:
        version=conn.execute("SHOW server_version").fetchone()[0]
    body={"schema_version":1,"evidence_class":"disposable_postgresql",
          "revision":os.environ.get("SUBJECT_SHA","local-unpinned"),
          "environment":{"python":platform.python_version(),"postgres":version},
          "checks":checks,"observations":observations,"final_state":repo.snapshot(),
          "limitations":["Cooperative advisory locks, not authorization enforcement.",
                         "Synthetic receipts and clock; no real provider calls.",
                         "Direct SQL negative controls test constraints, not complete privileged-writer containment."],
          "passed":all(c["passed"] for c in checks)}
    write_receipt(output,body)
    print(f"RELATIONAL_BOUNDARY checks={len(checks)} passed={sum(c['passed'] for c in checks)}")
    for row in observations:
        print(f"RELATIONAL_BOUNDARY operation={row['operation']} case={row['case_id']} elapsed_ms={row['elapsed_ns']/1e6:.3f}")
    return 0 if body["passed"] else 1


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,required=True)
    raise SystemExit(run(p.parse_args().output))
