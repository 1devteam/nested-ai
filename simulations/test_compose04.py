"""Connected mock probes. No provider, production or PostgreSQL claims."""
import unittest

from compose03 import Admission, Grant, Lifecycle, Scheduling, fingerprint, identity
from compose04 import Workforce, WorkforceRepository, validate_plan


def task(key, deps=(), cap=1, role="researcher"):
    return {"id": key, "role": role, "goal": "synthetic " + key, "deps": list(deps), "cap": cap}


class WorkforceCases(unittest.TestCase):
    def setUp(self):
        self.repo=WorkforceRepository()
        self.admission=Admission(self.repo)
        self.life=Lifecycle(self.repo)
        self.work=Workforce(self.repo)
        self.tasks=[task("b", ("a",)), task("a")]
        self.intent=self.work.parent_intent(self.tasks,2,40)
        self.grant=Grant("t","p",fingerprint(self.intent),30)
        self.parent=self.admission.submit("t","p","parent",self.intent,self.grant)
        self.assertTrue(self.work.attach(self.parent,"t","p",self.tasks,2))
        self.assertEqual(1,self.life.claim(self.parent,"t","w"))

    def grant_for(self, key):
        intent=self.work.proposal(self.parent,key)
        self.assertIsNotNone(intent)
        return Grant("t","p",fingerprint(intent),30)

    def dispatch(self, key, **kwargs):
        return self.work.dispatch(self.parent,key,"t","p",self.grant_for(key),**kwargs)

    def complete(self,key):
        self.assertEqual(1,self.life.claim(key,"t","child-worker"))
        self.assertTrue(self.life.finish(key,"child-worker",1,"accepted-artifact",True))

    def test_forward_reference(self):
        self.assertIsNone(self.work.proposal(self.parent,"b"))
        a=self.dispatch("a")
        self.complete(a)
        self.assertEqual(a,self.work.proposal(self.parent,"b")["predecessors"]["a"]["command"])
        b=self.dispatch("b")
        self.complete(b)
        self.assertTrue(self.work.finish(self.parent,"t","p","w",1))
        self.assertEqual("succeeded",self.work.project(self.parent,"t","p")["state"])

    def test_pending_predecessor(self):
        self.dispatch("a")
        self.assertIsNone(self.work.proposal(self.parent,"b"))

    def test_cancelled_predecessor(self):
        a=self.dispatch("a")
        self.assertTrue(self.life.cancel(a,"t","p","cancel"))
        self.assertIsNone(self.work.proposal(self.parent,"b"))
        self.assertFalse(self.work.finish(self.parent,"t","p","w",1))

    def test_atomic_dispatch_rollback(self):
        before=self.repo.snapshot()
        self.assertIsNone(self.dispatch("a",fault=True))
        self.assertEqual(before,self.repo.snapshot())

    def test_lost_ack(self):
        grant=self.grant_for("a")
        self.assertIsNone(self.work.dispatch(self.parent,"a","t","p",grant,lost_ack=True))
        key=self.work.dispatch(self.parent,"a","t","p",grant)
        self.assertEqual(key,self.work.dispatch(self.parent,"a","t","p",grant))
        self.assertEqual(2,len(self.repo.snapshot()["commands"]))

    def test_reconstruction(self):
        key=self.dispatch("a")
        restarted=Workforce(self.repo)
        self.assertEqual(key,restarted.project(self.parent,"t","p")["children"]["a"]["command"])

    def test_tenant(self):
        self.assertIsNone(self.work.project(self.parent,"other","p"))
        self.assertIsNone(self.work.dispatch(self.parent,"a","other","p",self.grant_for("a")))

    def test_principal(self):
        self.assertIsNone(self.work.project(self.parent,"t","other"))
        self.assertFalse(self.work.cancellation(self.parent,"t","other","x"))

    def test_invalid_grant(self):
        self.assertIsNone(self.work.dispatch(self.parent,"a","t","p",Grant("t","p","bad",30)))

    def test_parent_grant_bound(self):
        grant=Grant("t","p",fingerprint(self.work.proposal(self.parent,"a")),31)
        self.assertIsNone(self.work.dispatch(self.parent,"a","t","p",grant))

    def test_cancel_propagates(self):
        key=self.dispatch("a")
        self.assertTrue(self.work.cancellation(self.parent,"t","p","stop"))
        self.assertEqual("cancelled",self.repo.snapshot()["commands"][key]["state"])
        self.assertIsNone(self.work.proposal(self.parent,"b"))
        self.assertFalse(self.work.finish(self.parent,"t","p","w",1))

    def test_cancel_running(self):
        key=self.dispatch("a")
        self.life.claim(key,"t","child-worker")
        self.assertTrue(self.work.cancellation(self.parent,"t","p","stop"))
        self.assertEqual("executing",self.repo.snapshot()["commands"][key]["state"])
        self.repo.now=5
        self.assertTrue(self.life.recover(key))
        self.assertEqual("reconciliation_required",self.repo.snapshot()["commands"][key]["state"])

    def test_stale_worker(self):
        key=self.dispatch("a")
        self.life.claim(key,"t","child-worker")
        self.repo.now=5
        self.assertTrue(self.life.recover(key))
        self.assertEqual(2,self.life.claim(key,"t","new-worker"))
        self.assertFalse(self.life.finish(key,"child-worker",1,"bad",True))
        self.assertTrue(self.life.finish(key,"new-worker",2,"good",True))
        self.assertEqual(key,self.work.project(self.parent,"t","p")["children"]["a"]["command"])

    def test_missing_proof(self):
        key=self.dispatch("a")
        self.life.claim(key,"t","child-worker")
        self.assertFalse(self.life.finish(key,"child-worker",1,"artifact",False))
        self.assertIsNone(self.work.proposal(self.parent,"b"))

    def test_cap_propagation(self):
        key=self.dispatch("a")
        self.assertEqual(1,self.repo.snapshot()["commands"][key]["intent"]["cap"])

    def test_no_early_finish(self):
        self.assertFalse(self.work.finish(self.parent,"t","p","w",1))

    def test_expired_parent_lease(self):
        self.repo.now=5
        self.assertIsNone(self.work.proposal(self.parent,"a"))

    def test_namespace_collision(self):
        intent=self.work.proposal(self.parent,"a")
        token=identity("workforce-child",self.parent,"a")
        self.assertIsNotNone(self.admission.submit("t","p",token,intent,self.grant_for("a")))
        self.assertIsNone(self.dispatch("a"))

    def test_scheduled_parent(self):
        s=Scheduling(self.repo,self.admission)
        self.assertTrue(s.configure("t","wf","p",1,self.intent))
        self.assertIsNone(s.submit("t","wf","p","manual","fire",1,self.intent,self.grant,lost_ack=True))
        parent=s.submit("t","wf","p","manual","fire",1,self.intent,self.grant)
        self.assertTrue(self.work.attach(parent,"t","p",self.tasks,2))
        self.assertEqual(parent,s.project("t","wf","p")["command"])

    def test_attach_replay(self):
        self.assertTrue(self.work.attach(self.parent,"t","p",self.tasks,2))
        self.assertFalse(self.work.attach(self.parent,"t","p",[task("different")],2))


class PlanCases(unittest.TestCase):
    def test_cycle(self):
        with self.assertRaises(ValueError):
            validate_plan([task("a",("b",)),task("b",("a",))],2)

    def test_self(self):
        with self.assertRaises(ValueError):
            validate_plan([task("a",("a",))],1)

    def test_unknown(self):
        with self.assertRaises(ValueError):
            validate_plan([task("a",("missing",))],1)

    def test_duplicate(self):
        with self.assertRaises(ValueError):
            validate_plan([task("a"),task("a")],2)

    def test_empty(self):
        with self.assertRaises(ValueError):
            validate_plan([],0)

    def test_role(self):
        with self.assertRaises(ValueError):
            validate_plan([task("a",role="invalid")],1)

    def test_negative_cap(self):
        with self.assertRaises(ValueError):
            validate_plan([task("a",cap=-1)],1)

    def test_over_cap(self):
        with self.assertRaises(ValueError):
            validate_plan([task("a"),task("b")],1)

    def test_zero_cap(self):
        self.assertEqual(0,validate_plan([task("a",cap=0)],0)["a"]["cap"])

    def test_bound(self):
        with self.assertRaises(ValueError):
            validate_plan([task(str(i)) for i in range(257)],257)

    def test_wide_graph(self):
        self.assertEqual(256,len(validate_plan([task(str(i)) for i in range(256)],256)))

    def test_deep_graph(self):
        self.assertEqual(256,len(validate_plan([task(str(i),(str(i-1),) if i else ()) for i in range(256)],256)))


if __name__=="__main__":
    unittest.main()
