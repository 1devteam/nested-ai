"""Compare coarse and exact workforce admission against disposable PostgreSQL."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from time import perf_counter_ns

from compose03 import Admission, Grant, Lifecycle, Scheduling, fingerprint, identity
from compose03_postgres import connect
from compose03_relational import RelationalRepository, initialize as init_base
from compose04 import Workforce
from compose04_relational import WorkforceRelationalRepository, initialize
from empirical_observer import measure, summarize, write_receipt


class CoarseControl(WorkforceRelationalRepository):
    """Matched domain and SQL writes; retain prior tenant-wide coordination scope."""
    @staticmethod
    def lock_scope(conn,scope):
        if scope[0]=="workforce":
            RelationalRepository.lock_scope(conn,("admission",scope[1]))
        WorkforceRelationalRepository.lock_scope(conn,scope)

    @staticmethod
    def read_scope(conn,scope):
        if scope[0]=="workforce":
            return conn.execute("""SELECT compose03_relational.admission_snapshot(%s)
                || compose03_relational.workforce_snapshot(%s)""",(scope[1],scope[2])).fetchone()[0]
        return WorkforceRelationalRepository.read_scope(conn,scope)

    def coordination_snapshot(self,parent):
        return self.snapshot()


def run(output: Path) -> int:
    checks, observations, phases=[],[],[]
    def check(name,expected,actual):
        passed=expected==actual
        checks.append({"id":name,"expected":expected,"actual":actual,"passed":passed})
        print(f"CHECK {name} passed={passed}",flush=True)
        if not passed:
            raise AssertionError(name)
    def setup(repo,tenant,token,count=1):
        work=Workforce(repo)
        tasks=[{"id":str(i),"role":"researcher","goal":"synthetic","deps":[],"cap":1}
               for i in range(count)]
        intent=work.parent_intent(tasks,count,40)
        key=Admission(repo).submit(tenant,"p",token,intent,Grant(tenant,"p",fingerprint(intent),30))
        if not key or not work.attach(key,tenant,"p",tasks,count) or Lifecycle(repo).claim(key,tenant,"parent")!=1:
            raise RuntimeError("Parent setup failed")
        return key

    try:
        init_base()
        initialize()
        repo=WorkforceRelationalRepository()
        work=Workforce(repo)
        life=Lifecycle(repo)
        # Each candidate uses an isolated tenant; history count is matched by phase.
        for history in (0,128):
            for clients in (1,4,8,16,32):
                for name,cls in (("coarse",CoarseControl),("exact",WorkforceRelationalRepository)):
                    adapter=cls()
                    worker=Workforce(adapter)
                    tenant=f"{history}-{clients}-{name}"
                    plain={"paid":False,"deadline":40,"effects":{}}
                    for i in range(history):
                        key=Admission(adapter).submit(tenant,"p",f"history-{i}",plain,
                            Grant(tenant,"p",fingerprint(plain),30))
                        if not key:
                            raise RuntimeError("History seed failed")
                    parents=[setup(adapter,tenant,f"parent-{i}") for i in range(32)]
                    grants=[Grant(tenant,"p",fingerprint(worker.proposal(p,"0")),30) for p in parents]
                    def dispatch(i):
                        return worker.dispatch(parents[i],"0",tenant,"p",grants[i])
                    start=perf_counter_ns()
                    with ThreadPoolExecutor(max_workers=clients) as pool:
                        rows=list(pool.map(lambda i:measure("dispatch",f"{tenant}:{i}",lambda:dispatch(i)),range(32)))
                    elapsed=perf_counter_ns()-start
                    observations.extend(rows)
                    check(tenant+":errors",0,sum(r["error"] is not None for r in rows))
                    check(tenant+":nonempty_unique",32,len({r["result"] for r in rows if r["result"]}))
                    for p,row in zip(parents,rows):
                        if worker.project(p,tenant,"p")["children"]["0"]["command"]!=row["result"]:
                            raise AssertionError("Binding readback")
                    phases.append({"candidate":name,"history":history,"clients":clients,
                        "count":32,"elapsed_ns":elapsed,"dispatches_per_second":32e9/elapsed,
                        "latency":summarize(rows)})
        # Exact lock witness: a held tenant admission lock must not block workforce.
        p=setup(repo,"witness","parent")
        g=Grant("witness","p",fingerprint(work.proposal(p,"0")),30)
        with connect() as blocker:
            RelationalRepository.lock_scope(blocker,("admission","witness"))
            with ThreadPoolExecutor(max_workers=1) as pool:
                pending=pool.submit(work.dispatch,p,"0","witness","p",g)
                try:
                    child=pending.result(timeout=3)
                finally:
                    blocker.rollback()
        check("tenant_lock_independence",True,child is not None)
        check("canonical_claim",1,life.claim(child,"witness","worker"))
        check("canonical_finish",True,life.finish(child,"worker",1,"artifact",True))
        check("parent_finish",True,work.finish(p,"witness","p","parent",1))
        # Direct versus workforce identity collision: whichever commits first owns key.
        for i in range(12):
            p=setup(repo,"collision",f"p-{i}")
            intent=work.proposal(p,"0")
            g=Grant("collision","p",fingerprint(intent),30)
            token=identity("workforce-child",p,"0")
            with ThreadPoolExecutor(max_workers=2) as pool:
                direct=pool.submit(Admission(repo).submit,"collision","p",token,intent,g)
                bound=pool.submit(work.dispatch,p,"0","collision","p",g)
                d,b=direct.result(),bound.result()
            check(f"collision_identity_{i}",True,d is not None and (b is None or b==d))
            check(f"collision_binding_{i}",b,work.project(p,"collision","p")["children"]["0"]["command"])
            if b is None:
                check(f"unbound_fenced_{i}",None,life.claim(d,"collision","worker"))
        # Scheduled and direct token collisions retain one canonical identity.
        s=Scheduling(repo,Admission(repo))
        intent={"paid":False,"deadline":40,"effects":{}}
        g=Grant("scheduled","p",fingerprint(intent),30)
        check("schedule_config",True,s.configure("scheduled","s","p",1,intent))
        oid=s.occurrence("scheduled","s","manual","fire","p")
        with ThreadPoolExecutor(max_workers=2) as pool:
            direct=pool.submit(Admission(repo).submit,"scheduled","p",oid,intent,g)
            scheduled=pool.submit(s.submit,"scheduled","s","p","manual","fire",1,intent,g)
            d,b=direct.result(),scheduled.result()
        check("schedule_canonical_identity",d,b)
        check("schedule_readback",d,s.project("scheduled","s","p")["command"])
        check("schedule_replay",d,s.submit("scheduled","s","p","manual","fire",1,intent,g))
        write_receipt(output,{"revision":os.environ.get("SUBJECT_SHA","local-unpinned"),
            "evidence_class":"disposable_postgresql","checks":checks,"observations":observations,
            "phases":phases,"passed":True,"limitations":["Single execution per phase, no confidence intervals.",
              "History 0/128 only; global database grows between phases.",
              "Coarse control retains exact identity lock in addition to old tenant lock.",
              "Same-parent contention remains intentionally serialized.",
              "Schedule configuration and occurrence still use tenant lock.",
              "Synthetic clock/grants, no provider effects or application wiring."]})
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
