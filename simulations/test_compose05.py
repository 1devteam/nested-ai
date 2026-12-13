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

    def test_unknown_compensation(self):
        self.stop()
        child = self.dispatch()
        self.life.claim(child, "t", "undo")
        payload = self.repo.snapshot()["commands"][child]["intent"]["effects"]["compensate"]
        self.life.effect(child, "undo", 1, "compensate", payload)
        self.repo.now = 10
        self.assertTrue(self.life.recover(child))
        self.assertEqual("reconciliation_required", self.saga.observe(self.source, "create", "t", "p"))


if __name__ == "__main__":
    unittest.main()
