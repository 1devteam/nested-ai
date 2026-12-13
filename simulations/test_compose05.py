"""Connected saga probes using the existing workforce repository and lifecycle."""
import unittest
from compose03 import Admission, Grant, Lifecycle, fingerprint
from compose04 import WorkforceRepository
from compose05 import Saga


class SagaCases(unittest.TestCase):
    def setUp(self):
        self.repo = WorkforceRepository()
        self.life = Lifecycle(self.repo)
        self.saga = Saga(self.repo)
        intent = {"paid": False, "deadline": 40, "effects": {"create": {"id": "synthetic"}},
                  "compensations": {"create": {"operation": "remove-synthetic"}}}
        self.source = Admission(self.repo).submit("t", "p", "forward", intent,
            Grant("t", "p", fingerprint(intent), 30))
        self.assertEqual(1, self.life.claim(self.source, "t", "w"))
        self.assertTrue(self.life.effect(self.source, "w", 1, "create", {"id": "synthetic"}))

    def stop(self, outcome="SUCCESS"):
        self.assertTrue(self.life.receipt(self.source, "w", 1, "create", "original", outcome, "digest"))
        self.assertTrue(self.life.cancel(self.source, "t", "p", "stop"))
        self.repo.now = 5
        self.assertTrue(self.life.recover(self.source))

    def dispatch(self, **kwargs):
        proposal = self.saga.proposal(self.source, "create", "t", "p", 40)
        self.assertIsNotNone(proposal)
        return self.saga.dispatch(self.source, "create", "t", "p", 40,
            Grant("t", "p", fingerprint(proposal), 30), **kwargs)

    def test_explicit_failure_and_unknown(self):
        for status in ("REJECTED", "ERROR", "FAILED"):
            self.assertEqual("stop", self.saga.disposition({"status": status}))
        for status in ("PENDING", "SUCCESS", "COMPLETED", "unknown"):
            self.assertEqual("reconciliation_required", self.saga.disposition({"status": status}))
        self.assertEqual("verify_receipt", self.saga.disposition({"status": "SUCCESS", "receipt": "r"}))

    def test_unknown_original_not_compensated(self):
        self.assertIsNone(self.saga.proposal(self.source, "create", "t", "p", 40))
        self.assertEqual("reconciliation_required", self.saga.observe(self.source, "create", "t", "p"))

    def test_no_effect(self):
        self.stop("NO_EFFECT")
        self.assertIsNone(self.saga.proposal(self.source, "create", "t", "p", 40))
        self.assertEqual("no_effect", self.saga.observe(self.source, "create", "t", "p"))

    def test_compensation_and_replay(self):
        self.stop()
        original = self.repo.snapshot()["commands"][self.source]
        child = self.dispatch()
        self.assertIsNotNone(child)
        self.assertEqual(child, self.dispatch())
        self.assertEqual("compensation_pending", self.saga.observe(self.source, "create", "t", "p"))
        self.assertEqual(1, self.life.claim(child, "t", "undo"))
        payload = self.repo.snapshot()["commands"][child]["intent"]["effects"]["compensate"]
        self.assertFalse(self.life.finish(child, "undo", 1, "fake", True))
        self.assertTrue(self.life.effect(child, "undo", 1, "compensate", payload))
        self.assertTrue(self.life.receipt(child, "undo", 1, "compensate", "undo-r", "SUCCESS", "proof"))
        self.assertTrue(self.life.finish(child, "undo", 1, "artifact", True))
        self.assertEqual("compensated", Saga(self.repo).observe(self.source, "create", "t", "p"))
        self.assertEqual(original, self.repo.snapshot()["commands"][self.source])
        self.assertEqual(2, len(self.repo.snapshot()["receipts"]))

    def test_fault_rollback(self):
        self.stop()
        before = self.repo.snapshot()
        self.assertIsNone(self.dispatch(fault=True))
        self.assertEqual(before, self.repo.snapshot())

    def test_wrong_owner(self):
        self.stop()
        self.assertIsNone(self.saga.proposal(self.source, "create", "other", "p", 40))
        self.assertIsNone(self.saga.proposal(self.source, "create", "t", "other", 40))

    def test_bad_grant(self):
        self.stop()
        self.assertIsNone(self.saga.dispatch(self.source, "create", "t", "p", 40,
            Grant("t", "p", "bad", 30)))

    def test_recovered_receipt_completion(self):
        self.stop()
        child = self.dispatch()
        self.assertEqual(1, self.life.claim(child, "t", "undo"))
        payload = self.repo.snapshot()["commands"][child]["intent"]["effects"]["compensate"]
        self.assertTrue(self.life.effect(child, "undo", 1, "compensate", payload))
        self.assertTrue(self.life.receipt(child, "undo", 1, "compensate", "undo-r", "SUCCESS", "proof"))
        before = self.repo.snapshot()
        self.repo.now = 10
        self.assertTrue(self.life.recover(child))
        self.assertEqual(2, self.life.claim(child, "t", "replacement"))
        self.assertFalse(self.life.effect(child, "replacement", 2, "compensate", payload))
        self.assertFalse(self.life.receipt(child, "replacement", 2, "compensate", "undo-r", "SUCCESS", "proof"))
        self.assertFalse(self.life.receipt(child, "undo", 1, "compensate", "undo-r", "SUCCESS", "proof"))
        self.assertFalse(self.life.finish(child, "undo", 1, "artifact", True))
        self.assertFalse(self.life.finish(child, "replacement", 2, "artifact", False))
        self.assertTrue(self.life.finish(child, "replacement", 2, "artifact", True))
        after = self.repo.snapshot()
        self.assertEqual(before["receipts"], after["receipts"])
        self.assertEqual(before["effects"], after["effects"])
        self.assertEqual("compensated", self.saga.observe(self.source, "create", "t", "p"))

    def test_completion_requires_receipt_provenance(self):
        self.stop()
        child = self.dispatch()
        self.life.claim(child, "t", "undo")
        payload = self.repo.snapshot()["commands"][child]["intent"]["effects"]["compensate"]
        self.assertTrue(self.life.effect(child, "undo", 1, "compensate", payload))
        self.assertTrue(self.life.receipt(child, "undo", 1, "compensate", "undo-r", "SUCCESS", "proof"))
        db = self.repo.snapshot()
        self.assertTrue(Lifecycle.confirmed_effect(db, child, "compensate", payload))
        rid = next(k for k,v in db["receipts"].items() if v["command"] == child)
        original = db["receipts"].pop(rid)
        self.assertFalse(Lifecycle.confirmed_effect(db, child, "compensate", payload))
        for field, value in (("generation", 2), ("provenance", "wrong"), ("digest", ""), ("outcome", "NO_EFFECT")):
            db["receipts"][rid] = {**original, field: value}
            self.assertFalse(Lifecycle.confirmed_effect(db, child, "compensate", payload))

    def test_unknown_compensation(self):
        self.stop()
        child = self.dispatch()
        self.life.claim(child, "t", "undo")
        payload = self.repo.snapshot()["commands"][child]["intent"]["effects"]["compensate"]
        self.life.effect(child, "undo", 1, "compensate", payload)
        self.repo.now = 10
        self.assertTrue(self.life.recover(child))
        self.assertEqual("reconciliation_required", self.saga.observe(self.source, "create", "t", "p"))


class OrderedSagaCases(unittest.TestCase):
    def setUp(self):
        self.repo = WorkforceRepository()
        self.life = Lifecycle(self.repo)
        self.saga = Saga(self.repo)
        self.intent = {"paid":False,"deadline":40,
            "effects":{k:{"id":k} for k in ("a","b","c","d")},
            "compensations":{k:{"undo":k} for k in ("a","b","c","d")},
            "effect_dependencies":{"a":[],"b":["a"],"c":["a"],"d":["b","c"]}}
        self.source = self.admit(self.intent,"forward")
        self.assertEqual(1,self.life.claim(self.source,"t","w"))

    def admit(self,intent,token):
        return Admission(self.repo).submit("t","p",token,intent,
            Grant("t","p",fingerprint(intent),30))

    def forward(self,key,outcome="SUCCESS"):
        self.assertTrue(self.life.effect(self.source,"w",1,key,{"id":key}))
        if outcome:
            self.assertTrue(self.life.receipt(self.source,"w",1,key,"forward-"+key,outcome,"proof"))

    def stop(self):
        self.assertTrue(self.life.cancel(self.source,"t","p","stop"))
        self.repo.now=5
        self.assertTrue(self.life.recover(self.source))

    def propose(self,key):
        return self.saga.proposal(self.source,key,"t","p",40)

    def undo(self,key,unknown=False):
        intent=self.propose(key)
        self.assertIsNotNone(intent)
        child=self.saga.dispatch(self.source,key,"t","p",40,Grant("t","p",fingerprint(intent),30))
        self.assertIsNotNone(child)
        self.assertEqual(1,self.life.claim(child,"t","undo"))
        self.assertTrue(self.life.effect(child,"undo",1,"compensate",intent["effects"]["compensate"]))
        if unknown:
            self.repo.now=10
            self.assertTrue(self.life.recover(child))
        else:
            self.assertTrue(self.life.receipt(child,"undo",1,"compensate","undo-"+key,"SUCCESS","proof"))
            self.assertTrue(self.life.finish(child,"undo",1,"artifact",True))
        return child

    def test_reverse_diamond(self):
        self.assertFalse(self.life.effect(self.source,"w",1,"d",{"id":"d"}))
        for key in ("a","b","c","d"):
            self.forward(key)
        self.stop()
        original=self.repo.snapshot()["commands"][self.source]
        for key in ("a","b","c"):
            self.assertIsNone(self.propose(key))
        self.undo("d")
        self.assertIsNone(self.propose("a"))
        self.undo("b")
        self.assertIsNone(self.propose("a"))
        self.undo("c")
        self.assertEqual({"b","c","d"},set(self.propose("a")["compensation_of"]["resolved_dependents"]))
        self.undo("a")
        self.assertEqual("resolved",self.saga.aggregate(self.source,"t","p")["status"])
        self.assertEqual(original,self.repo.snapshot()["commands"][self.source])

    def test_unknown_transitive_blocks(self):
        for key in ("a","b","c"):
            self.forward(key)
        self.forward("d",None)
        self.stop()
        for key in ("a","b","c","d"):
            self.assertIsNone(self.propose(key))
        self.assertEqual("reconciliation_required",self.saga.aggregate(self.source,"t","p")["status"])

    def test_not_started_and_no_effect(self):
        self.forward("a")
        self.forward("b","NO_EFFECT")
        self.stop()
        self.undo("a")
        self.assertEqual("resolved",self.saga.aggregate(self.source,"t","p")["status"])

    def test_unknown_undo_blocks_ancestors(self):
        self.forward("a")
        self.forward("b")
        self.stop()
        self.undo("b",unknown=True)
        self.assertIsNone(self.propose("a"))
        self.assertEqual("reconciliation_required",self.saga.aggregate(self.source,"t","p")["status"])

    def test_invalid_graphs(self):
        for graph in ({"a":[]},{"a":["a"],"b":[],"c":[],"d":[]},
                      {"a":["b"],"b":["a"],"c":[],"d":[]},
                      {"a":["missing"],"b":[],"c":[],"d":[]},
                      {"a":[],"b":["a","a"],"c":[],"d":[]},None):
            intent={**self.intent,"effect_dependencies":graph}
            self.assertIsNone(self.admit(intent,"invalid"))


if __name__ == "__main__":
    unittest.main()
