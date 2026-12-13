"""Disposable PostgreSQL concurrency and workload receipt for COMPOSE-04."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from time import perf_counter_ns

from compose03 import Admission, Grant, Lifecycle, fingerprint
from compose03_relational import initialize as init_base
from compose04 import Workforce
from compose04_relational import WorkforceRelationalRepository, initialize
from empirical_observer import measure, summarize, write_receipt


def run(output: Path) -> int:
    checks, observations, phases = [], [], []
    def check(name,expected,actual):
        passed=expected==actual
        checks.append({"id":name,"expected":expected,"actual":actual,"passed":passed})
        print(f"CHECK {name} passed={passed}",flush=True)
        if not passed:
            raise AssertionError(name)

    try:
        init_base()
        initialize()
        repo=WorkforceRelationalRepository()
        admission, life, work=Admission(repo), Lifecycle(repo), Workforce(repo)

        def parent(tenant,count):
            tasks=[{"id":str(i),"role":"researcher","goal":"synthetic","deps":[],"cap":1}
                   for i in range(count)]
            intent=work.parent_intent(tasks,count,40)
            key=admission.submit(tenant,"p","parent",intent,Grant(tenant,"p",fingerprint(intent),30))
            check(tenant+":attach",True,work.attach(key,tenant,"p",tasks,count))
            check(tenant+":claim",1,life.claim(key,tenant,"parent-worker"))
            return key

        for clients in (1,4,8,16):
            tenant=f"scale-{clients}"
            count=32
            key=parent(tenant,count)
            check(tenant+":early_finish_rejected",False,life.finish(key,"parent-worker",1,"forged",True))
            # Precompute proposals outside timing: measure canonical dispatch and lifecycle.
            grants=[Grant(tenant,"p",fingerprint(work.proposal(key,str(i))),30) for i in range(count)]
            def execute(i):
                child=work.dispatch(key,str(i),tenant,"p",grants[i])
                if child is None or life.claim(child,tenant,"worker")!=1:
                    raise RuntimeError("Child admission or claim failed")
                if not life.finish(child,"worker",1,f"artifact-{i}",True):
                    raise RuntimeError("Child completion failed")
                return child
            start=perf_counter_ns()
            with ThreadPoolExecutor(max_workers=clients) as pool:
                rows=list(pool.map(lambda i:measure("child_workflow",f"{tenant}:{i}",lambda:execute(i)),range(count)))
            elapsed=perf_counter_ns()-start
            observations.extend(rows)
            check(tenant+":no_errors",0,sum(r["error"] is not None for r in rows))
            check(tenant+":unique_children",count,len({r["result"] for r in rows}))
            check(tenant+":all_accepted",True,work.project(key,tenant,"p")["all_accepted"])
            check(tenant+":parent_complete",True,work.finish(key,tenant,"p","parent-worker",1))
            phases.append({"clients":clients,"count":count,"elapsed_ns":elapsed,
                "workflows_per_second":count*1e9/elapsed,"latency":summarize(rows)})

        tenant="contention"
        key=parent(tenant,2)
        grant=Grant(tenant,"p",fingerprint(work.proposal(key,"0")),30)
        check("rollback",None,work.dispatch(key,"0",tenant,"p",grant,fault=True))
        check("rollback_unbound",None,work.project(key,tenant,"p")["children"]["0"]["command"])
        with ThreadPoolExecutor(max_workers=16) as pool:
            keys=list(pool.map(lambda _:work.dispatch(key,"0",tenant,"p",grant),range(32)))
        check("duplicate_single_identity",1,len(set(keys)))
        check("duplicate_nonempty",True,keys[0] is not None)
        grant2=Grant(tenant,"p",fingerprint(work.proposal(key,"1")),30)
        with ThreadPoolExecutor(max_workers=2) as pool:
            a=pool.submit(work.dispatch,key,"1",tenant,"p",grant2)
            b=pool.submit(work.cancellation,key,tenant,"p","stop")
            raced=a.result()
            check("parent_cancel",True,b.result())
        view=Workforce(WorkforceRelationalRepository()).project(key,tenant,"p")
        check("restart_identity",keys[0],view["children"]["0"]["command"])
        check("cancel_existing","cancelled",view["children"]["0"]["state"])
        check("cancel_racing_child", "cancelled" if raced else "unadmitted",view["children"]["1"]["state"])
        check("cancel_blocks_new",None,work.proposal(key,"1"))
        state=repo.snapshot()
        check("expected_plans",5,len(state["plans"]))
        check("expected_bindings",129+int(raced is not None),len(state["bindings"]))
        write_receipt(output,{"revision":os.environ.get("SUBJECT_SHA","local-unpinned"),
            "evidence_class":"disposable_postgresql","checks":checks,"observations":observations,
            "phases":phases,"state":state,"passed":True,
            "limitations":["Synthetic logical clock, no actual provider effects or financial authority.",
              "Tenant admission lock serializes same-tenant dispatch; measured workload is not a maximum capacity claim.",
              "Cancellation fanout remains retryable, not atomic; child claim during propagation remains open.",
              "Single race sample; no complete comparative SIM-04 or production qualification."]})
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
