"""Cross-command saga qualification using the canonical workforce DAG."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import unittest
from compose03 import Admission, Grant, Lifecycle, fingerprint
from compose04 import Workforce
from compose03_relational import initialize as init_base
from compose04_relational import WorkforceRelationalRepository, initialize
from compose05 import Saga
from empirical_observer import write_receipt


class EffectWorkforce(Workforce):
    """Synthetic fixture supplies effect inventory; production planner unchanged."""
    def _intent(self, db, parent, task):
        intent = super()._intent(db,parent,task)
        if intent is not None:
            intent["effects"] = {"create":{"task":task}}
            intent["compensations"] = {"create":{"undo":task}}
        return intent


class Cases(unittest.TestCase):
    def setUp(self):
        from compose03_postgres import connect
        with connect() as conn:
            conn.execute("DROP SCHEMA IF EXISTS compose03_relational CASCADE")
        init_base()
        initialize()
        self.repo=WorkforceRelationalRepository()
        self.life=Lifecycle(self.repo)
        self.work=EffectWorkforce(self.repo)
        self.saga=Saga(self.repo)
        self.tasks=[{"id":k,"role":"executor","goal":k,"deps":d,"cap":1}
                    for k,d in (("a",[]),("b",["a"]),("c",["a"]),("d",["b","c"]))]
        intent=self.work.parent_intent(self.tasks,4,100)
        self.parent=Admission(self.repo).submit("t","p","parent",intent,self.grant(intent))
        self.assertTrue(self.work.attach(self.parent,"t","p",self.tasks,4))
        self.assertEqual(1,self.life.claim(self.parent,"t","parent-worker"))
        self.children={}

    def grant(self,intent):
        return Grant("t","p",fingerprint(intent),90)

    def forward(self,task,unknown=False):
        intent=self.work.proposal(self.parent,task)
        self.assertIsNotNone(intent)
        key=self.work.dispatch(self.parent,task,"t","p",self.grant(intent))
        self.assertIsNotNone(key)
        self.children[task]=key
        self.assertEqual(1,self.life.claim(key,"t","worker"))
        self.assertTrue(self.life.effect(key,"worker",1,"create",{"task":task}))
        if not unknown:
            self.assertTrue(self.life.receipt(key,"worker",1,"create","forward-"+task,"SUCCESS","proof"))
            self.assertTrue(self.life.finish(key,"worker",1,"artifact",True))

    def stop(self):
        self.assertTrue(self.work.cancellation(self.parent,"t","p","stop"))
        self.repo.now=5
        self.assertTrue(self.life.recover(self.parent))
        for key in self.children.values():
            if self.repo.snapshot()["commands"][key]["state"]=="executing":
                self.assertTrue(self.life.recover(key))

    def propose(self,task):
        return self.saga.proposal(self.children[task],"create","t","p",100)

    def undo(self,task):
        intent=self.propose(task)
        self.assertIsNotNone(intent)
        source=self.children[task]
        key=self.saga.dispatch(source,"create","t","p",100,self.grant(intent))
        self.assertIsNotNone(key)
        self.assertEqual(1,self.life.claim(key,"t","undo"))
        self.assertTrue(self.life.effect(key,"undo",1,"compensate",intent["effects"]["compensate"]))
        self.assertTrue(self.life.receipt(key,"undo",1,"compensate","undo-"+task,"SUCCESS","proof"))
        self.assertTrue(self.life.finish(key,"undo",1,"artifact",True))
        self.assertEqual("compensated",self.saga.observe(source,"create","t","p"))
        return key

    def test_reverse_diamond(self):
        from concurrent.futures import ThreadPoolExecutor
        for task in ("a","b","c","d"):
            self.forward(task)
        self.assertIsNone(self.propose("d"))
        self.assertEqual("forward_not_stopped",self.saga.workforce_aggregate(self.parent,"t","p")["status"])
        self.stop()
        original=self.repo.snapshot()
        self.assertEqual("compensation_pending",self.saga.workforce_aggregate(self.parent,"t","p")["status"])
        self.assertEqual("compensation_pending",self.saga.aggregate(self.children["d"],"t","p")["status"])
        for task in ("a","b","c"):
            self.assertIsNone(self.propose(task))
        self.undo("d")
        self.assertEqual("resolved",self.saga.aggregate(self.children["d"],"t","p")["status"])
        self.assertEqual("compensation_pending",self.saga.workforce_aggregate(self.parent,"t","p")["status"])
        with ThreadPoolExecutor(max_workers=2) as pool:
            keys=list(pool.map(self.undo,("b","c")))
        self.assertEqual(2,len(set(keys)))
        self.assertEqual({"b","c","d"},set(self.propose("a")["compensation_of"]["workforce_resolution"]["dependents"]))
        self.undo("a")
        after=self.repo.snapshot()
        view=Saga(WorkforceRelationalRepository()).workforce_aggregate(self.parent,"t","p")
        self.assertEqual("resolved",view["status"])
        self.assertTrue(all(c["status"]=="resolved" for c in view["children"].values()))
        self.assertEqual(after,self.repo.snapshot())
        self.assertEqual(original["plans"],after["plans"])
        self.assertEqual(original["bindings"],after["bindings"])
        for key in [self.parent,*self.children.values()]:
            self.assertEqual(original["commands"][key],after["commands"][key])
        self.assertEqual(original["receipts"],{k:after["receipts"][k] for k in original["receipts"]})

    def test_unknown_descendant(self):
        for task in ("a","b","c"):
            self.forward(task)
        self.forward("d",unknown=True)
        self.stop()
        for task in self.children:
            self.assertIsNone(self.propose(task))
        self.assertEqual("reconciliation_required",self.saga.workforce_aggregate(self.parent,"t","p")["status"])

    def test_unadmitted_descendants(self):
        self.forward("a")
        self.stop()
        self.undo("a")
        view=self.saga.workforce_aggregate(self.parent,"t","p")
        self.assertEqual("resolved",view["status"])
        self.assertEqual("unadmitted",view["children"]["d"]["status"])

    def test_owner_and_rollback(self):
        self.forward("a")
        self.stop()
        source=self.children["a"]
        self.assertIsNone(self.saga.workforce_aggregate(self.parent,"other","p"))
        self.assertIsNone(self.saga.workforce_aggregate(self.parent,"t","other"))
        self.assertIsNone(self.saga.proposal(source,"create","other","p",100))
        self.assertIsNone(self.saga.proposal(source,"create","t","other",100))
        intent=self.propose("a")
        before=self.repo.snapshot()
        self.assertIsNone(self.saga.dispatch(source,"create","t","p",100,self.grant(intent),fault=True))
        self.assertEqual(before,self.repo.snapshot())


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Cases))
    write_receipt(args.output,{"revision":os.environ.get("SUBJECT_SHA","local-unpinned"),
        "tests":result.testsRun,"passed":result.wasSuccessful(),
        "failures":[[str(t),e] for t,e in result.failures],
        "errors":[[str(t),e] for t,e in result.errors],
        "limitations":["Synthetic effect inventory fixture.","Single workforce parent, bounded diamond.",
                       "No provider or financial execution."]})
    raise SystemExit(0 if result.wasSuccessful() else 1)
