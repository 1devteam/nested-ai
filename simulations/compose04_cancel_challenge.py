"""Atomic cancellation, child fencing and rollback against disposable PostgreSQL."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path

from compose03 import Admission, Grant, Lifecycle, fingerprint
from compose03_relational import initialize as init_base
from compose04 import Workforce
from compose04_relational import WorkforceRelationalRepository, initialize
from empirical_observer import write_receipt


class EffectWorkforce(Workforce):
    """Synthetic effect inventory only; normal admission and grants still apply."""
    def _intent(self, db, parent, task):
        intent=super()._intent(db,parent,task)
        if intent is not None:
            intent["effects"]={"e":{"synthetic":True}}
        return intent


def run(output: Path) -> int:
    checks=[]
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
        admission,life,work=Admission(repo),Lifecycle(repo),EffectWorkforce(repo)
        def setup(tenant, token, count):
            tasks=[{"id":str(i),"role":"researcher","goal":"synthetic","deps":[],"cap":1}
                   for i in range(count)]
            intent=work.parent_intent(tasks,count,40)
            parent=admission.submit(tenant,"p",token,intent,Grant(tenant,"p",fingerprint(intent),30))
            check(token+":attach",True,work.attach(parent,tenant,"p",tasks,count))
            check(token+":claim",1,life.claim(parent,tenant,"parent"))
            children=[]
            for task in tasks:
                tid=task["id"]
                proposal=work.proposal(parent,tid)
                child=work.dispatch(parent,tid,tenant,"p",Grant(tenant,"p",fingerprint(proposal),30))
                check(token+":child:"+tid,True,child is not None)
                children.append(child)
            return parent,children
        parent,(queued,running,done)=setup("t","atomic",3)
        for key in (running,done):
            check("claim:"+key,1,life.claim(key,"t","worker"))
            check("effect:"+key,True,life.effect(key,"worker",1,"e",{"synthetic":True}))
        check("done_receipt",True,life.receipt(done,"worker",1,"e","done","SUCCESS","digest"))
        check("done_finish",True,life.finish(done,"worker",1,"artifact",True))
        before=repo.snapshot()
        check("cancel_rollback",False,life.cancel(parent,"t","p","stop",fault=True))
        check("rollback_exact_state",before,repo.snapshot())
        check("wrong_principal",False,life.cancel(parent,"t","other","stop"))
        check("direct_parent_cancel",True,life.cancel(parent,"t","p","stop"))
        state=repo.snapshot()
        check("queued_cancelled","cancelled",state["commands"][queued]["state"])
        check("active_cancel_requested",True,bool(state["commands"][running]["cancel"]))
        check("completed_preserved",before["commands"][done],state["commands"][done])
        check("receipts_preserved",before["receipts"],state["receipts"])
        check("child_claim_fenced",None,life.claim(queued,"t","worker"))
        check("child_effect_fenced",False,life.effect(running,"worker",1,"e",{"synthetic":True}))
        check("child_finish_fenced",False,life.finish(running,"worker",1,"bad",True))
        check("cancel_replay",True,work.cancellation(parent,"t","p","stop"))
        check("cancel_replay_exact",state,repo.snapshot())
        check("conflicting_cancel",False,life.cancel(parent,"t","p","different"))
        check("late_definitive_receipt",True,life.receipt(running,"worker",1,"e","late","SUCCESS","late-digest"))
        check("late_finish_fenced",False,life.finish(running,"worker",1,"late",True))
        # Race a fresh child claim against direct canonical cancellation.
        for i in range(12):
            p,(child,)=setup("race",f"race-{i}",1)
            with ThreadPoolExecutor(max_workers=2) as pool:
                claim=pool.submit(life.claim,child,"race","worker")
                cancel=pool.submit(life.cancel,p,"race","p","stop")
                generation=claim.result()
                check(f"race_cancel_{i}",True,cancel.result())
            row=repo.snapshot()["commands"][child]
            check(f"race_child_fenced_{i}",True,bool(row["cancel"]))
            check(f"race_legal_state_{i}","executing" if generation else "cancelled",row["state"])
            check(f"race_no_effect_{i}",False,life.effect(child,"worker",1,"e",{"synthetic":True}))
        p,(unknown,)=setup("unknown","unknown",1)
        check("unknown_claim",1,life.claim(unknown,"unknown","worker"))
        check("unknown_effect",True,life.effect(unknown,"worker",1,"e",{"synthetic":True}))
        check("unknown_cancel",True,life.cancel(p,"unknown","p","stop"))
        repo.now=5
        check("unknown_recover",True,life.recover(unknown))
        check("unknown_not_false_cancel","reconciliation_required",repo.snapshot()["commands"][unknown]["state"])
        write_receipt(output,{"revision":os.environ.get("SUBJECT_SHA","local-unpinned"),
            "evidence_class":"disposable_postgresql","checks":checks,"state":repo.snapshot(),
            "passed":True,"limitations":["Synthetic clock, grants and effect receipts.",
              "Claim/cancel races sampled, not exhaustive scheduler exploration.",
              "Physical provider effect after authorization remains a reconciliation concern.",
              "No application wiring or production authorization proof."]})
        return 0
    except Exception as exc:
        write_receipt(output,{"revision":os.environ.get("SUBJECT_SHA","local-unpinned"),
            "checks":checks,"passed":False,"failure":{"type":type(exc).__name__,"message":str(exc)}})
        raise


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    raise SystemExit(run(parser.parse_args().output))
