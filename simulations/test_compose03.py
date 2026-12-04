"""Connected synthetic history controls; not full COMPOSE-03 qualification."""
import unittest
from compose03 import Admission, Grant, Lifecycle, Repository, Scheduling, fingerprint
from composition_helper import Probe, Step, run_case


class CombinedTests(unittest.TestCase):
    def setUp(self):
        self.r=Repository()
        self.a=Admission(self.r)
        self.l=Lifecycle(self.r)
        self.s=Scheduling(self.r,self.a)
        self.intent={"paid":False,"deadline":40,"effects":{"e":{"target":"synthetic"}}}
        self.g=Grant("t","p",fingerprint(self.intent),30)
        self.assertTrue(self.s.configure("t","j","p",1,self.intent))

    def submit(self,slot="2026-12-04T12:00:00Z",**kw):
        return self.s.submit("t","j","p","scheduled",slot,1,self.intent,self.g,**kw)

    def test_connected_history(self):
        ctx={}
        def admit():
            ctx["key"]=self.submit()
            return ctx["key"]
        def claim():
            return self.l.claim(ctx["key"],"t","w")
        def effect():
            return self.l.effect(ctx["key"],"w",1,"e",{"target":"synthetic"})
        def receipt():
            return self.l.receipt(ctx["key"],"w",1,"e","r","SUCCESS","digest")
        def finish():
            return self.l.finish(ctx["key"],"w",1,"artifact",True)
        def state():
            return self.s.project("t","j","p")["state"]
        steps=(Step("schedule","SIM-03",admit,(Probe("queued",state,"queued"),)),
               Step("claim","SIM-01",claim,(Probe("running",state,"executing"),)),
               Step("effect","SIM-02",effect,(Probe("intent",lambda:len(self.r.snapshot()["effects"]),1),)),
               Step("receipt","SIM-02",receipt,(Probe("receipt",lambda:len(self.r.snapshot()["receipts"]),1),)),
               Step("finish","SIM-02",finish,(Probe("success",state,"succeeded"),)))
        result=run_case(case_id="connected",seed=0,adapter_revision="compose03-v0",
            inputs=self.intent,snapshot=self.r.snapshot,steps=steps,
            required_probes=("queued","running","intent","receipt","success"),
            limitations=("Sequential synthetic model; proof inputs synthetic.",))
        self.assertEqual(result["status"],"CASE_PASS")
        self.assertEqual(len(self.r.snapshot()["commands"]),1)
        self.assertEqual(len(self.r.snapshot()["events"]),5)

    def test_replay_at_cap_pause_delete_and_utc_alias(self):
        self.assertIsNone(self.submit(lost_ack=True))
        original=self.submit()
        self.assertIsNotNone(original)
        self.s.pause("t","j",delete=True)
        self.assertEqual(self.submit("2026-12-04T06:00:00-06:00"),original)
        self.assertIsNone(self.submit(read_allowed=False))
        self.assertEqual(len(self.r.snapshot()["commands"]),1)

    def test_atomic_admission(self):
        before=self.r.snapshot()
        self.assertIsNone(self.submit(fault=True))
        self.assertEqual(before,self.r.snapshot())

    def test_unknown_effect_and_cancel(self):
        key=self.submit()
        self.assertEqual(self.l.claim(key,"t","w"),1)
        self.assertTrue(self.l.effect(key,"w",1,"e",{"target":"synthetic"}))
        self.assertTrue(self.l.cancel(key,"t","p","cancel"))
        self.r.now=6
        self.assertTrue(self.l.recover(key))
        self.assertFalse(self.l.finish(key,"w",1,"artifact",True))
        self.assertEqual(self.s.project("t","j","p")["state"],"reconciliation_required")

    def test_stale_attempt_and_receipt_rollback(self):
        key=self.submit()
        self.l.claim(key,"t","w")
        self.l.effect(key,"w",1,"e",{"target":"synthetic"})
        before=self.r.snapshot()
        self.assertFalse(self.l.receipt(key,"w",1,"e","r","SUCCESS","digest",fault=True))
        self.assertEqual(before,self.r.snapshot())
        self.r.now=6
        self.assertTrue(self.l.recover(key))
        self.assertFalse(self.l.receipt(key,"w",1,"e","r","SUCCESS","digest"))

    def test_invalid_trigger_and_unsupported_success(self):
        self.assertIsNone(self.s.submit("t","j","p","other","x",1,self.intent,self.g))
        key=self.submit()
        self.assertFalse(self.l.finish(key,"w",1,"artifact",True))
        self.assertEqual(self.s.project("t","j","p")["state"],"queued")


if __name__=="__main__":
    unittest.main()
