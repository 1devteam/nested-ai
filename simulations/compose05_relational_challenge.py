"""Disposable PostgreSQL saga evidence and concurrent idempotency challenge."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from time import perf_counter_ns

from compose03 import Admission, Grant, Lifecycle, Scheduling, fingerprint, identity
from compose03_relational import initialize as initialize_base
from compose04_relational import WorkforceRelationalRepository, initialize
from compose05 import Saga
from empirical_observer import measure, summarize, write_receipt


def run(output: Path) -> int:
    checks, observations, phases = [], [], []

    def check(name, expected, actual):
        passed = expected == actual
        checks.append({"id":name,"expected":expected,"actual":actual,"passed":passed})
        print(f"CHECK {name} passed={passed}", flush=True)
        if not passed:
            raise AssertionError(name)

    try:
        initialize_base()
        initialize()
        repo = WorkforceRelationalRepository()
        admission, life, saga = Admission(repo), Lifecycle(repo), Saga(repo)

        def prepare(tenant, token, outcome="SUCCESS"):
            intent = {"paid":False,"deadline":100,"effects":{"create":{"synthetic":True}},
                      "compensations":{"create":{"operation":"remove-synthetic"}}}
            source = admission.submit(tenant,"p",token,intent,
                Grant(tenant,"p",fingerprint(intent),90))
            check(token+":admit",True,source is not None)
            check(token+":claim",1,life.claim(source,tenant,"w"))
            check(token+":effect",True,life.effect(source,"w",1,"create",{"synthetic":True}))
            if outcome is not None:
                check(token+":receipt",True,life.receipt(source,"w",1,"create",
                    "original-"+token,outcome,"proof"))
            check(token+":cancel",True,life.cancel(source,tenant,"p","stop"))
            repo.now += 5
            check(token+":recover",True,life.recover(source))
            # Keep logical clock bounded between independent fixtures.
            repo.now = 0
            return source

        source = prepare("boundary","original")
        intent = saga.proposal(source,"create","boundary","p",80)
        check("proposal",True,intent is not None)
        grant = Grant("boundary","p",fingerprint(intent),70)
        before = repo.snapshot()
        token = identity("saga-compensation",source,"create")
        check("reserved_direct",None,admission.submit("boundary","p",token,intent,grant))
        check("unreserved_forgery",None,admission.submit("boundary","p","forged",intent,grant))
        check("wrong_principal",None,saga.proposal(source,"create","boundary","other",80))
        check("wrong_tenant",None,saga.proposal(source,"create","other","p",80))
        check("rollback",None,saga.dispatch(source,"create","boundary","p",80,grant,fault=True))
        check("rollback_exact",before,repo.snapshot())
        with ThreadPoolExecutor(max_workers=16) as pool:
            keys = list(pool.map(lambda _:saga.dispatch(source,"create","boundary","p",80,grant),range(32)))
        check("duplicate_identity",1,len(set(keys)))
        child = keys[0]
        check("nonempty",True,child is not None)
        check("conflicting_deadline",None,saga.dispatch(source,"create","boundary","p",81,
            Grant("boundary","p",fingerprint(saga.proposal(source,"create","boundary","p",81)),70)))
        check("claim",1,life.claim(child,"boundary","undo"))
        check("false_completion",False,life.finish(child,"undo",1,"fake",True))
        payload = intent["effects"]["compensate"]
        check("compensation_effect",True,life.effect(child,"undo",1,"compensate",payload))
        check("compensation_receipt",True,life.receipt(child,"undo",1,"compensate","undo-proof","SUCCESS","proof"))
        check("compensation_finish",True,life.finish(child,"undo",1,"artifact",True))
        check("reconstructed_observation","compensated",Saga(WorkforceRelationalRepository()).observe(
            source,"create","boundary","p"))
        after = repo.snapshot()
        check("source_unchanged",before["commands"][source],after["commands"][source])
        check("source_receipts_preserved",before["receipts"],
            {k:v for k,v in after["receipts"].items() if v["command"]==source})
        for outcome in ("NO_EFFECT",None):
            key=prepare("negative",str(outcome),outcome)
            check("negative_proposal:"+str(outcome),None,saga.proposal(key,"create","negative","p",80))
            check("negative_observe:"+str(outcome),"no_effect" if outcome else "reconciliation_required",
                saga.observe(key,"create","negative","p"))
        # Independent sources share tenant and use exactly one canonical admission identity each.
        for clients in (1,4,8,16):
            tenant=f"load-{clients}"
            sources=[prepare(tenant,f"{tenant}-{i}") for i in range(16)]
            intents=[saga.proposal(k,"create",tenant,"p",80) for k in sources]
            grants=[Grant(tenant,"p",fingerprint(v),70) for v in intents]
            def execute(i):
                key=saga.dispatch(sources[i],"create",tenant,"p",80,grants[i])
                if key is None or life.claim(key,tenant,"undo")!=1:
                    raise RuntimeError("admission or claim")
                if not life.effect(key,"undo",1,"compensate",intents[i]["effects"]["compensate"]):
                    raise RuntimeError("effect")
                if not life.receipt(key,"undo",1,"compensate",f"undo-{i}","SUCCESS","proof"):
                    raise RuntimeError("receipt")
                if not life.finish(key,"undo",1,"artifact",True):
                    raise RuntimeError("finish")
                return key
            start=perf_counter_ns()
            with ThreadPoolExecutor(max_workers=clients) as pool:
                rows=list(pool.map(lambda i:measure("compensation",f"{tenant}:{i}",lambda:execute(i)),range(16)))
            elapsed=perf_counter_ns()-start
            observations.extend(rows)
            check(tenant+":errors",0,sum(r["error"] is not None for r in rows))
            check(tenant+":unique",16,len({r["result"] for r in rows}))
            check(tenant+":verified",16,sum(saga.observe(k,"create",tenant,"p")=="compensated" for k in sources))
            phases.append({"clients":clients,"count":16,"elapsed_ns":elapsed,
                           "workflows_per_second":16e9/elapsed,"latency":summarize(rows)})
        write_receipt(output,{"revision":os.environ.get("SUBJECT_SHA","local-unpinned"),
            "evidence_class":"disposable_postgresql","checks":checks,"observations":observations,
            "phases":phases,"passed":True,"limitations":["Synthetic receipts, grants and clock.",
            "Single-effect compensation only; reverse dependency ordering unqualified.",
            "No actual provider calls, financial settlement or application wiring.",
            "Single sample per concurrency level; not capacity qualification."]})
        return 0
    except Exception as exc:
        write_receipt(output,{"revision":os.environ.get("SUBJECT_SHA","local-unpinned"),
            "checks":checks,"observations":observations,"phases":phases,"passed":False,
            "failure":{"type":type(exc).__name__,"message":str(exc)}})
        raise


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    raise SystemExit(run(parser.parse_args().output))
