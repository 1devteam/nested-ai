"""Refined SIM-02 mock transition boundary; no backend imports or provider calls."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any
import unittest


TERMINAL = {"succeeded", "failed", "cancelled"}


@dataclass
class State:
    lifecycle: str = "queued"
    version: int = 0
    generation: int = 0
    worker: str | None = None
    lease: int = 0
    now: int = 0
    cancel: tuple[str, str] | None = None
    disposition: str | None = None
    required: set[str] = field(default_factory=lambda: {"e1", "e2"})
    effects: dict[str, str] = field(default_factory=dict)
    receipts: dict[str, tuple[str, str, str]] = field(default_factory=dict)
    events: list[tuple[int, str]] = field(default_factory=list)
    acceptance_version: int | None = None


class Repository:
    """Atomic copy/commit mock; actor names and verifier inputs are synthetic."""

    def __init__(self):
        self.s = State()

    def commit(self, staged: State, kind: str, fail: bool = False) -> bool:
        if fail:
            return False
        staged.version += 1
        staged.events.append((staged.version, kind))
        self.s = staged
        return True

    def active(self, actor: str, generation: int) -> bool:
        s = self.s
        return (s.lifecycle == "executing" and s.worker == actor
                and s.generation == generation and s.lease > s.now)

    def claim(self, worker: str) -> bool:
        if self.s.lifecycle != "queued" or self.s.cancel:
            return False
        s = deepcopy(self.s)
        s.lifecycle = "executing"
        s.worker = worker
        s.generation += 1
        s.lease = s.now + 5
        return self.commit(s, "claim")

    def request_cancel(self, actor: str, request: str, reason: str, fail=False) -> bool:
        s = deepcopy(self.s)
        if actor != "authorized_requester" or s.lifecycle in TERMINAL:
            return False
        if s.cancel:
            return s.cancel == (request, reason)
        if not request:
            return False
        s.cancel = (request, reason)
        s.disposition = "requested"
        if s.lifecycle == "queued":
            s.lifecycle = "cancelled"
            s.disposition = "stopped_no_active_attempt"
        return self.commit(s, "cancel_requested", fail)

    def begin_effect(self, worker: str, generation: int, effect: str) -> bool:
        if not self.active(worker, generation) or self.s.cancel:
            return False
        if effect not in self.s.required or effect in self.s.effects:
            return False
        s = deepcopy(self.s)
        s.effects[effect] = "intent"
        return self.commit(s, "effect_intent")

    def reconcile_or_record(self, actor: str, effect: str, rid: str, outcome: str,
                            digest: str, generation: int = 0, fail=False) -> bool:
        s = deepcopy(self.s)
        if actor == "verified_reconciler":
            allowed = s.lifecycle == "reconciliation_required"
        else:
            allowed = self.active(actor, generation)
        if not allowed or outcome not in {"SUCCESS", "NO_EFFECT"} or not rid or not digest:
            return False
        value = (effect, outcome, digest)
        if rid in s.receipts:
            return s.receipts[rid] == value
        if s.effects.get(effect) != "intent":
            return False
        s.receipts[rid] = value
        s.effects[effect] = outcome
        # Resolving an effect is not proof of worker stop or command completion.
        return self.commit(s, "effect_receipt", fail)

    def recover(self) -> bool:
        s = deepcopy(self.s)
        if s.lifecycle != "executing" or s.lease > s.now:
            return False
        s.worker = None
        if "intent" in s.effects.values() or s.cancel:
            s.lifecycle = "reconciliation_required"
        else:
            s.lifecycle = "queued"
        return self.commit(s, "recover")

    def accept_artifact(self, actor: str, generation: int, verified: bool) -> bool:
        # Synthetic verifier truth; real artifact/acceptance contract belongs to later proof.
        if not self.active(actor, generation) or not verified or self.s.cancel:
            return False
        if any(self.s.effects.get(e) != "SUCCESS" for e in self.s.required):
            return False
        s = deepcopy(self.s)
        s.acceptance_version = s.version + 1
        return self.commit(s, "artifact_accepted")

    def finish_success(self, actor: str, generation: int, fail=False) -> bool:
        if not self.active(actor, generation) or self.s.acceptance_version is None:
            return False
        if any(self.s.effects.get(e) != "SUCCESS" for e in self.s.required):
            return False
        s = deepcopy(self.s)
        s.lifecycle = "succeeded"
        if s.cancel:
            s.disposition = "too_late_completed"
        return self.commit(s, "terminal_success", fail)

    def confirm_stop(self, actor: str, verified_quiescence: bool, fail=False) -> bool:
        s = deepcopy(self.s)
        if (actor != "verified_stop_authority" or not verified_quiescence or not s.cancel
                or s.lifecycle not in {"executing", "reconciliation_required"}
                or "intent" in s.effects.values() or s.acceptance_version is not None):
            return False
        s.lifecycle = "cancelled"
        s.disposition = "stopped_with_prior_effects" if "SUCCESS" in s.effects.values() else "stopped_no_effects"
        s.worker = None
        return self.commit(s, "terminal_cancel", fail)


class Tests(unittest.TestCase):
    def setUp(self):
        self.r = Repository()
        self.assertTrue(self.r.claim("w1"))

    def cancel(self):
        self.assertTrue(self.r.request_cancel("authorized_requester", "c1", "stop"))

    def effect(self, effect="e1"):
        self.assertTrue(self.r.begin_effect("w1", 1, effect))

    def test_actor_and_request_identity(self):
        self.assertFalse(self.r.request_cancel("observer", "c1", "stop"))
        self.cancel()
        v = self.r.s.version
        self.cancel()
        self.assertEqual(self.r.s.version, v)
        self.assertFalse(self.r.request_cancel("authorized_requester", "c1", "changed"))

    def test_required_effects(self):
        self.assertFalse(self.r.accept_artifact("w1", 1, True))
        self.assertFalse(self.r.finish_success("w1", 1))

    def test_stop_proof(self):
        self.cancel()
        self.assertFalse(self.r.confirm_stop("w1", True))
        self.assertFalse(self.r.confirm_stop("verified_stop_authority", False))
        self.assertTrue(self.r.confirm_stop("verified_stop_authority", True))

    def test_expiry_not_stop(self):
        self.cancel()
        self.r.s.now = 6
        self.assertTrue(self.r.recover())
        self.assertEqual(self.r.s.lifecycle, "reconciliation_required")
        self.assertFalse(self.r.active("w1", 1))

    def test_partial_effects_retained(self):
        self.effect()
        self.assertTrue(self.r.reconcile_or_record("w1","e1","r1","SUCCESS","digest",1))
        self.cancel()
        self.assertTrue(self.r.confirm_stop("verified_stop_authority",True))
        self.assertEqual(self.r.s.disposition,"stopped_with_prior_effects")
        self.assertEqual(self.r.s.effects["e1"],"SUCCESS")

    def test_reconcile_atomic_provenance(self):
        self.effect()
        self.effect("e2")
        self.r.s.now = 6
        self.assertTrue(self.r.recover())
        self.assertFalse(self.r.reconcile_or_record("untrusted","e1","r1","SUCCESS","digest"))
        v = self.r.s.version
        self.assertFalse(self.r.reconcile_or_record("verified_reconciler","e1","r1","SUCCESS","digest",fail=True))
        self.assertEqual(self.r.s.version,v)
        self.assertNotIn("r1",self.r.s.receipts)
        self.assertTrue(self.r.reconcile_or_record("verified_reconciler","e1","r1","SUCCESS","digest"))
        self.assertEqual(self.r.s.version,v+1)
        self.assertEqual(self.r.s.effects["e2"],"intent")
        self.assertFalse(self.r.confirm_stop("verified_stop_authority",True))

    def test_late_completion_order(self):
        for e in ("e1","e2"):
            self.effect(e)
            self.assertTrue(self.r.reconcile_or_record("w1",e,"r"+e,"SUCCESS","digest",1))
        self.assertTrue(self.r.accept_artifact("w1",1,True))
        self.cancel()
        self.assertFalse(self.r.confirm_stop("verified_stop_authority",True))
        self.assertFalse(self.r.finish_success("w1",1,fail=True))
        self.assertTrue(self.r.finish_success("w1",1))
        self.assertEqual(self.r.s.disposition,"too_late_completed")

    def test_cancel_before_acceptance(self):
        self.cancel()
        self.assertFalse(self.r.begin_effect("w1",1,"e1"))
        self.assertFalse(self.r.accept_artifact("w1",1,True))
        self.assertFalse(self.r.finish_success("w1",1))

    def test_unknown_blocks_terminal(self):
        self.effect()
        self.cancel()
        self.assertFalse(self.r.confirm_stop("verified_stop_authority",True))
        self.assertFalse(self.r.finish_success("w1",1))

    def test_rollback_cancellation(self):
        self.assertFalse(self.r.request_cancel("authorized_requester","c1","stop",fail=True))
        self.assertIsNone(self.r.s.cancel)
        self.assertEqual(self.r.s.version,1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
