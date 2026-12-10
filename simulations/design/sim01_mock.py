"""SIM-01 adversarial mock persistence model. No application imports or external effects."""
from dataclasses import dataclass, field
from copy import deepcopy
import hashlib
import json
import unittest


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@dataclass
class Store:
    commands: dict = field(default_factory=dict)
    events: dict = field(default_factory=dict)
    effects: dict = field(default_factory=dict)
    receipts: dict = field(default_factory=dict)
    inbox: set = field(default_factory=set)
    now: int = 0

    def transaction(self, action, fail=False):
        """Mock atomicity only; not SQL isolation or concurrent execution."""
        staged = deepcopy(self)
        result = action(staged)
        if fail:
            return None
        self.__dict__.update(staged.__dict__)
        return result


@dataclass(frozen=True)
class Grant:
    tenant: str
    principal: str
    intent_hash: str
    expires: int
    version: int = 1


class Admission:
    """Hypothetical refined Design C; paid effects explicitly excluded."""

    def __init__(self):
        self.db = Store()
        self.revoked = set()
        self.qualified = True

    def accept(self, tenant, principal, key, intent, grant, fail=False):
        identity = (tenant, principal, key)
        fingerprint = digest(intent)
        if not key or grant.tenant != tenant or grant.principal != principal:
            return None
        if grant.intent_hash != fingerprint or grant.expires <= self.db.now:
            return None
        if grant.version in self.revoked or not self.qualified or intent.get("paid"):
            return None
        existing = self.db.commands.get(identity)
        if existing:
            return identity if existing["hash"] == fingerprint else None

        def write(db):
            db.commands[identity] = {"hash": fingerprint, "intent": deepcopy(intent),
                "grant": grant, "state": "queued", "generation": 0, "worker": None,
                "lease": 0, "receipt": None}
            db.events[(identity, "accepted")] = True
            return identity
        return self.db.transaction(write, fail)

    def readback(self, identity, tenant, principal, authorized):
        if not authorized or identity[:2] != (tenant, principal):
            return None
        row = self.db.commands.get(identity)
        return deepcopy(row) if row else None

    def authorized(self, row):
        return (self.qualified and row["grant"].expires > self.db.now
                and row["grant"].version not in self.revoked
                and row["intent"]["deadline"] > self.db.now)

    def claim(self, identity, worker, tenant):
        row = self.db.commands[identity]
        if tenant != identity[0] or not self.authorized(row):
            return None
        if row["state"] not in {"queued", "running"}:
            return None
        if row["state"] == "running" and row["lease"] > self.db.now:
            return None
        if any(k[0] == identity and v["state"] == "intent" for k, v in self.db.effects.items()):
            row["state"] = "reconciliation_required"
            return None
        row.update(state="running", worker=worker, generation=row["generation"] + 1,
                   lease=self.db.now + 5)
        return (identity, worker, row["generation"])

    def active(self, attempt):
        identity, worker, generation = attempt
        row = self.db.commands[identity]
        return (row["state"] == "running" and row["worker"] == worker
                and row["generation"] == generation and row["lease"] > self.db.now)

    def begin_effect(self, attempt, effect_id, payload, fail=False):
        if not self.active(attempt):
            return False
        identity = attempt[0]
        row = self.db.commands[identity]
        if not self.authorized(row) or effect_id not in row["intent"]["effects"]:
            return False
        if digest(payload) != digest(row["intent"]["effects"][effect_id]):
            return False
        key = (identity, effect_id)
        if key in self.db.effects:
            return False  # Existing intent or receipt never authorizes blind repetition.
        return bool(self.db.transaction(lambda db: self._write_effect(db, key, payload), fail))

    @staticmethod
    def _write_effect(db, key, payload):
        db.effects[key] = {"state": "intent", "hash": digest(payload)}
        return True

    def record_effect(self, attempt, effect_id, receipt_id, payload, fail=False):
        if not self.active(attempt):
            return False
        key = (attempt[0], effect_id)
        effect = self.db.effects.get(key)
        if not effect or payload.get("outcome") not in {"SUCCESS", "NO_EFFECT"}:
            return False
        value = (key, digest(payload))
        if receipt_id in self.db.receipts:
            return self.db.receipts[receipt_id] == value
        if effect["state"] != "intent":
            return False

        def write(db):
            db.receipts[receipt_id] = value
            db.effects[key]["state"] = payload["outcome"]
            return True
        return bool(self.db.transaction(write, fail))

    def finish(self, attempt, receipt_id, payload, fail=False):
        identity, worker, generation = attempt
        row = self.db.commands[identity]
        value = digest(payload)
        if row["state"] == "completed":
            return (row["worker"], row["generation"], row["receipt"]) == (worker, generation, (receipt_id, value))
        if not self.active(attempt) or payload.get("outcome") != "SUCCESS":
            return False
        if not all(self.db.effects.get((identity, e), {}).get("state") == "SUCCESS"
                   for e in row["intent"]["effects"]):
            return False

        def write(db):
            db.commands[identity].update(state="completed", receipt=(receipt_id, value))
            db.events[(identity, "terminal")] = True
            return True
        return bool(self.db.transaction(write, fail))

    def consume(self, consumer, event):
        key = (consumer, event)
        if key in self.db.inbox:
            return False
        self.db.inbox.add(key)
        return True


class ChallengeTests(unittest.TestCase):
    def setUp(self):
        self.a = Admission()
        self.intent = {"goal": "synthetic", "agent": "a", "deadline": 40,
                       "paid": False, "effects": {"e1": {"target": "fake"}, "e2": {"target": "fake2"}}}
        self.grant = Grant("t", "p", digest(self.intent), 30)

    def admit(self):
        key = self.a.accept("t", "p", "k", self.intent, self.grant)
        self.assertIsNotNone(key)
        return key

    def attempt(self):
        key = self.admit()
        attempt = self.a.claim(key, "w1", "t")
        self.assertIsNotNone(attempt)
        return key, attempt

    def test_CH01_full_intent_binding(self):
        for field, value in [("agent", "other"), ("goal", "changed"), ("deadline", 90)]:
            changed = dict(self.intent, **{field: value})
            self.assertIsNone(self.a.accept("t", "p", "k", changed, self.grant))
        self.assertFalse(self.a.db.commands)

    def test_CH02_expired_and_revoked(self):
        key = self.admit()
        self.a.revoked.add(1)
        self.assertIsNone(self.a.claim(key, "w", "t"))
        self.a.revoked.clear()
        self.a.db.now = 30
        self.assertIsNone(self.a.claim(key, "w", "t"))

    def test_CH03_readback_independent(self):
        key = self.admit()
        self.a.qualified = False
        self.a.db.now = 31
        self.assertIsNotNone(self.a.readback(key, "t", "p", True))
        self.assertIsNone(self.a.readback(key, "other", "p", True))
        self.assertIsNone(self.a.readback(key, "t", "p", False))

    def test_CH04_crash_after_effect_intent(self):
        key, attempt = self.attempt()
        self.assertTrue(self.a.begin_effect(attempt, "e1", {"target": "fake"}))
        self.a.db.now = 6
        self.assertIsNone(self.a.claim(key, "w2", "t"))
        self.assertEqual(self.a.db.commands[key]["state"], "reconciliation_required")

    def test_CH05_wrong_worker_and_tenant(self):
        key, attempt = self.attempt()
        self.assertIsNone(self.a.claim(key, "w2", "other"))
        self.assertFalse(self.a.begin_effect((key, "wrong", attempt[2]), "e1", {"target": "fake"}))

    def test_CH06_expired_worker(self):
        key, attempt = self.attempt()
        self.a.db.now = 5
        self.assertFalse(self.a.begin_effect(attempt, "e1", {"target": "fake"}))
        self.assertFalse(self.a.record_effect(attempt, "e1", "r", {"outcome": "SUCCESS"}))

    def test_CH07_outcome_and_receipt_identity(self):
        key, attempt = self.attempt()
        self.assertTrue(self.a.begin_effect(attempt, "e1", {"target": "fake"}))
        self.assertFalse(self.a.record_effect(attempt, "e1", "r", {"outcome": "UNKNOWN"}))
        self.assertTrue(self.a.record_effect(attempt, "e1", "r", {"outcome": "SUCCESS"}))
        self.assertFalse(self.a.record_effect(attempt, "e1", "r", {"outcome": "SUCCESS", "changed": True}))

    def test_CH08_mock_rollback_only(self):
        self.assertIsNone(self.a.accept("t", "p", "k", self.intent, self.grant, fail=True))
        self.assertFalse(self.a.db.commands)
        self.assertFalse(self.a.db.events)

    def test_CH09_paid_scope_denied(self):
        intent = dict(self.intent, paid=True)
        self.assertIsNone(self.a.accept("t", "p", "k", intent, Grant("t", "p", digest(intent), 30)))

    def test_CH10_capability_and_deadline(self):
        key = self.admit()
        self.a.qualified = False
        self.assertIsNone(self.a.claim(key, "w", "t"))
        self.a.qualified = True
        self.a.db.now = 40
        self.assertIsNone(self.a.claim(key, "w", "t"))

    def test_CH11_consumer_dedup_model(self):
        key = self.admit()
        event = (key, "accepted")
        self.assertTrue(self.a.consume("observer", event))
        self.assertFalse(self.a.consume("observer", event))
        self.assertTrue(self.a.consume("projection", event))

    def test_CH12_effect_identity_and_terminal_failure(self):
        key, attempt = self.attempt()
        self.assertTrue(self.a.begin_effect(attempt, "e1", {"target": "fake"}))
        self.assertFalse(self.a.begin_effect(attempt, "e1", {"target": "fake"}))
        self.assertTrue(self.a.record_effect(attempt, "e1", "r1", {"outcome": "SUCCESS"}))
        self.assertFalse(self.a.finish(attempt, "terminal", {"outcome": "SUCCESS"}))
        self.assertTrue(self.a.begin_effect(attempt, "e2", {"target": "fake2"}))
        self.assertFalse(self.a.record_effect(attempt, "e2", "r1", {"outcome": "SUCCESS"}))
        self.assertTrue(self.a.record_effect(attempt, "e2", "r2", {"outcome": "SUCCESS"}))
        self.assertFalse(self.a.finish(attempt, "terminal", {"outcome": "SUCCESS"}, fail=True))
        self.assertNotIn((key, "terminal"), self.a.db.events)
        self.a.db.now = 6
        recovered = self.a.claim(key, "w2", "t")
        self.assertIsNotNone(recovered)
        self.assertFalse(self.a.begin_effect(recovered, "e1", {"target": "fake"}))
        self.assertTrue(self.a.finish(recovered, "terminal", {"outcome": "SUCCESS"}))
        self.assertTrue(self.a.finish(recovered, "terminal", {"outcome": "SUCCESS"}))
        self.assertFalse(self.a.finish(recovered, "terminal", {"outcome": "SUCCESS", "changed": True}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
