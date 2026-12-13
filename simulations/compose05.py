"""Read-only saga coordination over canonical command/effect receipts.

Synthetic proposal model: no provider calls, ledger mutations, or competing
command state. Compensation is a new authorized command, not an undo of truth.
"""
from __future__ import annotations

from compose03 import Admission, Grant, Repository, fingerprint, identity


class Saga:
    """Derive compensation proposals from definitive original effect evidence."""

    def __init__(self, repo: Repository) -> None:
        self.repo = repo
        self.admission = Admission(repo)

    @staticmethod
    def disposition(result: dict) -> str:
        """Explicit executor result vocabulary; unknown is never success."""
        if not isinstance(result, dict):
            return "reconciliation_required"
        status = result.get("status")
        if status in ("REJECTED", "ERROR", "FAILED"):
            return "stop"
        if status in ("SUCCESS", "COMPLETED") and result.get("receipt"):
            return "verify_receipt"
        return "reconciliation_required"

    @staticmethod
    def _proposal(db: dict, source: str, effect: str, tenant: str,
                  principal: str, deadline: int) -> dict | None:
        row = db["commands"].get(source)
        if not row or (row["tenant"], row["principal"]) != (tenant, principal):
            return None
        # Only after the forward operation has stopped. No speculative undo
        # of an executing command or of an unknown provider outcome.
        if row["state"] not in {"failed", "cancelled", "reconciliation_required"}:
            return None
        record = db["effects"].get(identity(source, effect))
        if not record or record["outcome"] != "SUCCESS":
            return None
        receipts = [(key, value) for key, value in db["receipts"].items()
                    if value["command"] == source and value["effect"] == effect
                    and value["outcome"] == "SUCCESS"
                    and value["generation"] == record["generation"]]
        if len(receipts) != 1:
            return None
        rid, receipt = receipts[0]
        # Explicit immutable compensation inventory authorized in original intent.
        inventory = row["intent"].get("compensations", {})
        if effect not in inventory:
            return None
        payload = {"source": source, "effect": effect, "receipt": rid,
                   "receipt_digest": fingerprint(receipt), "operation": inventory[effect]}
        return {"paid": False, "deadline": deadline, "effects": {"compensate": payload},
                "compensation_of": payload}

    def proposal(self, source: str, effect: str, tenant: str, principal: str,
                 deadline: int) -> dict | None:
        """Read-only proposal; never creates or extends a grant."""
        return self._proposal(self.repo.snapshot(), source, effect, tenant, principal, deadline)

    def dispatch(self, source: str, effect: str, tenant: str, principal: str,
                 deadline: int, grant: Grant, *, fault: bool = False) -> str | None:
        """Sequential mock transaction; relational scope extension is not yet supported."""
        if self.repo.__class__.transact is not Repository.transact:
            raise NotImplementedError("Saga transaction scope requires relational qualification")
        def stage(db):
            intent = self._proposal(db, source, effect, tenant, principal, deadline)
            if intent is None:
                return None
            token = identity("saga-compensation", source, effect)
            return self.admission.stage(db, tenant, principal, token, intent, grant)
        return self.repo.transact(stage, fault, scope=("admission", tenant))

    def observe(self, source: str, effect: str, tenant: str, principal: str) -> str:
        """Derive outcome from canonical evidence, never alter source history."""
        db = self.repo.snapshot()
        row = db["commands"].get(source)
        if not row or (row["tenant"], row["principal"]) != (tenant, principal):
            return "unavailable"
        original = db["effects"].get(identity(source, effect))
        if not original:
            return "not_started"
        if original["outcome"] == "intent":
            return "reconciliation_required"
        if original["outcome"] == "NO_EFFECT":
            return "no_effect"
        key = db["keys"].get(identity(tenant, principal, identity("saga-compensation", source, effect)))
        child = db["commands"].get(key)
        if not child:
            return "compensation_required"
        expected = self._proposal(db, source, effect, tenant, principal, child["intent"]["deadline"])
        if expected is None or fingerprint(expected) != child["intent_digest"]:
            return "reconciliation_required"
        if child["state"] == "succeeded" and child["acceptance"] and (
                child["terminal_receipt"] == fingerprint([key, child["acceptance"]])):
            proof = db["effects"].get(identity(key, "compensate"))
            receipts = [r for r in db["receipts"].values()
                        if r["command"] == key and r["effect"] == "compensate"
                        and r["outcome"] == "SUCCESS" and proof
                        and r["generation"] == proof["generation"]]
            if proof and proof["outcome"] == "SUCCESS" and len(receipts) == 1:
                return "compensated"
        return "reconciliation_required" if child["state"] in {
            "failed", "cancelled", "reconciliation_required", "succeeded"} else "compensation_pending"
