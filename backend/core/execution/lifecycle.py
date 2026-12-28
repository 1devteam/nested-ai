"""COMPOSE-03 scoped synthetic model; no application or provider connections."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass
import json
from typing import Any, Callable

from .contracts import read_only_effect
from .identity import canonical as _canonical, identity, fingerprint
from backend.economy.treasury.paper import PaperTreasury

# Historical simulator consumers import this canonical representation here.
canonical = _canonical


@dataclass(frozen=True)
class Grant:
    tenant: str
    principal: str
    intent_digest: str
    expires: int
    authorization: dict | None = None


class Repository:
    """Single copy/commit store; sequential rollback model, not SQL isolation."""

    def __init__(self) -> None:
        self._state = {
            name: {}
            for name in (
                "commands",
                "keys",
                "attempts",
                "effects",
                "receipts",
                "events",
                "schedules",
                "occurrences",
            )
        }
        self.now = 0

    @property
    def lease_now(self):
        clock = getattr(self, "_lease_clock", None)
        return clock() if clock is not None else self.now

    @property
    def lease_seconds(self):
        return getattr(self, "_lease_seconds", 5)

    def snapshot(self) -> dict:
        return deepcopy(self._state)

    def transact(
        self,
        operation: Callable[[dict], Any],
        fault: bool = False,
        *,
        scope: tuple[str, ...] | None = None,
    ) -> Any:
        staged = self.snapshot()
        result = operation(staged)
        if fault or result is None:
            return None
        self._state = staged
        return result

    @staticmethod
    def admission_scope(tenant: str, principal: str, token: str) -> tuple[str, ...]:
        return ("admission", tenant)

    @staticmethod
    def occurrence_scope(tenant: str, schedule: str, principal: str, oid: str) -> tuple[str, ...]:
        return ("admission", tenant)

    def coordination_snapshot(self, parent: str) -> dict:
        return self.snapshot()

    def compensation_snapshot(self, source: str, effect: str, tenant: str, principal: str) -> dict:
        return self.snapshot()

    @staticmethod
    def compensation_scope(
        source: str, effect: str, tenant: str, principal: str
    ) -> tuple[str, ...]:
        return ("compensation", tenant, principal, source, effect)

    @staticmethod
    def cancellation_scope(key: str) -> tuple[str, ...]:
        return ("command", key)

    def verify_authorization(self, tenant, principal, intent, decision):
        checker = getattr(self, "governance_check", None)
        return checker is None or checker(tenant, principal, intent, decision)

    def verify_grant(self, tenant, principal, intent, grant, binding):
        if getattr(self, "governance_check", None) is None:
            return True
        return (
            isinstance(grant.authorization, dict)
            and grant.authorization.get("scope", {}).get("binding") == binding
            and self.verify_authorization(tenant, principal, intent, grant.authorization)
        )

    @staticmethod
    def reconciliation_only(db, key, row):
        """A previously observed effect may finish reconciliation even after
        revocation. Empty parent plans are not permission to dispatch new work."""
        effects = row["intent"].get("effects", {})
        if not effects:
            return False
        return all(
            db["effects"].get(identity(key, e), {}).get("outcome") in ("SUCCESS", "NO_EFFECT")
            and any(r["command"] == key and r["effect"] == e for r in db["receipts"].values())
            for e in effects
        )

    def verify_actor(self, db, row):
        if not self.verify_authorization(
            row["tenant"], row["principal"], row["intent"], row.get("authorization")
        ):
            return False
        parent = row["intent"].get("parent")
        if parent and getattr(self, "governance_check", None) is not None:
            source = db["commands"].get(parent)
            return bool(
                source
                and source["principal"] == row["principal"]
                and self.verify_authorization(
                    source["tenant"],
                    source["principal"],
                    source["intent"],
                    source.get("authorization"),
                )
            )
        return True

    @staticmethod
    def event(db: dict, key: str, kind: str) -> None:
        row = db["commands"][key]
        row["version"] += 1
        db["events"][identity(key, str(row["version"]))] = {
            "command": key,
            "version": row["version"],
            "kind": kind,
        }


class Admission:
    def __init__(self, repo: Repository) -> None:
        self.repo = repo

    def stage(
        self,
        db: dict,
        tenant: str,
        principal: str,
        token: str,
        intent: dict,
        grant: Grant,
        *,
        compensation: bool = False,
        coordination: bool = False,
    ) -> str | None:
        if not isinstance(intent, dict):
            return None
        try:
            parts = json.loads(token)
        except (ValueError, TypeError):
            parts = None
        child_token = isinstance(parts, list) and bool(parts) and parts[0] == "workforce-child"
        if child_token != coordination or ("parent" in intent) != coordination:
            return None
        if coordination and (
            len(parts) != 3 or parts[1:] != [intent.get("parent"), intent.get("task")]
        ):
            return None
        reserved = isinstance(parts, list) and bool(parts) and parts[0] == "saga-compensation"
        if reserved != compensation or ("compensation_of" in intent) != compensation:
            return None
        if compensation:
            from .saga import Saga

            if (
                len(parts) != 3
                or not all(isinstance(p, str) for p in parts)
                or token != identity(*parts)
            ):
                return None
            if (
                Saga._proposal(db, parts[1], parts[2], tenant, principal, intent.get("deadline"))
                != intent
            ):
                return None
        if "effect_dependencies" in intent:
            from .saga import Saga

            if Saga.dependencies(intent) is None:
                return None
        digest = fingerprint(intent)
        if (
            not all((tenant, principal, token))
            or grant.tenant != tenant
            or grant.principal != principal
            or grant.intent_digest != digest
            or grant.expires <= self.repo.now
            or not self.repo.verify_grant(tenant, principal, intent, grant, token)
            or intent.get("paid") is not False
            or intent.get("deadline", 0) <= self.repo.now
            or not isinstance(intent.get("effects"), dict)
        ):
            return None
        binding = identity(tenant, principal, token)
        previous = db["keys"].get(binding)
        if previous:
            return previous if db["commands"][previous]["intent_digest"] == digest else None
        meta = intent.get("metadata", {})
        q = meta.get("qualification")
        payload = intent.get("effects", {}).get("work", {})
        if payload.get("specialized_contract") == "financial_summary":
            from .artifacts import finance_payload

            candidate = {k: v for k, v in payload.items() if k != "execution"}
            if candidate != finance_payload(db, tenant):
                return None
        if meta.get("derived_trial"):
            from .economic_cycle import derived_trial_current

            if (
                not meta.get("internal_offer")
                or not derived_trial_current(
                    db,
                    self.repo.proof_reader,
                    tenant,
                    principal,
                    meta["derived_trial"],
                    meta["internal_offer"],
                )
                or not hasattr(self.repo, "verify_cold")
                or not self.repo.verify_cold(tenant, "reviewer", "artifact:review")
            ):
                return None
        if meta.get("strategy_acquisition"):
            from .economic_cycle import acquisition_current, acquisition_budget

            if not acquisition_current(
                db, self.repo.proof_reader, tenant, principal, intent, repo=self.repo
            ) or not acquisition_budget(db, tenant, principal, intent):
                return None
        term = meta.get("internal_offer") or meta.get("commercial_offer")
        from backend.observation.verified_outcome import requirement_matches

        if not requirement_matches(q, term):
            return None
        if q:
            if (
                not term
                or q.get("capability") != term.get("capability")
                or q.get("category") != term.get("category")
                or q.get("mode")
                != (
                    "trial"
                    if meta.get("internal_offer") and term.get("kind") == "learning"
                    else "qualified"
                )
                or not hasattr(self.repo, "verify_qualification")
                or not self.repo.verify_qualification(tenant, q)
            ):
                return None
        from .workforce import Workforce

        role = Workforce.direct_role(intent)
        if role:
            capacity = Workforce.capacity_view(self.repo, db, tenant, principal)
            if capacity is not None and not Workforce.fits_roles({role: 1}, capacity["free"]):
                return None
        workforce_id = (
            intent.get("metadata", {}).get("workforce_id") if "workforce_plan" in intent else None
        )
        if workforce_id:
            from .workforce import Workforce

            if workforce_id in Workforce.busy_workforces(db, tenant):
                return None
        key = identity(tenant, fingerprint(binding))
        db["keys"][binding] = key
        db["commands"][key] = {
            "tenant": tenant,
            "principal": principal,
            "intent_digest": digest,
            "intent": deepcopy(intent),
            "expires": grant.expires,
            "state": "queued",
            "version": 0,
            "generation": 0,
            "worker": None,
            "lease": 0,
            "cancel": None,
            "acceptance": None,
            "terminal_receipt": None,
        }
        if grant.authorization is not None:
            db["commands"][key]["authorization"] = deepcopy(grant.authorization)
        if not PaperTreasury.reserve(db, key, tenant, intent):
            return None
        self.repo.event(db, key, "admitted")
        return key

    def submit(
        self,
        tenant: str,
        principal: str,
        token: str,
        intent: dict,
        grant: Grant,
        fault: bool = False,
    ) -> str | None:
        return self.repo.transact(
            lambda db: self.stage(db, tenant, principal, token, intent, grant),
            fault,
            scope=self.repo.admission_scope(tenant, principal, token),
        )

    def readback(self, key: str, tenant: str, principal: str, allowed: bool) -> dict | None:
        row = self.repo.tenant_snapshot(tenant)["commands"].get(key)
        return (
            row
            if allowed and row and (row["tenant"], row["principal"]) == (tenant, principal)
            else None
        )


class Lifecycle:
    """All command mutations pass through the canonical repository."""

    def __init__(self, repo: Repository) -> None:
        self.repo = repo

    def active(self, row: dict, worker: str, generation: int) -> bool:
        return (
            row["state"] == "executing"
            and row["worker"] == worker
            and row["generation"] == generation
            and row["lease"] > self.repo.lease_now
        )

    def child_allowed(self, db: dict, key: str, row: dict) -> bool:
        """Require a canonical binding and an uncancelled parent for new work."""
        parent = row["intent"].get("parent")
        if parent is None:
            return True
        owner = db["commands"].get(parent)
        task = row["intent"].get("task")
        return bool(
            owner
            and isinstance(task, str)
            and db.get("bindings", {}).get(identity(parent, task)) == key
            and (owner["tenant"], owner["principal"]) == (row["tenant"], row["principal"])
            and owner["state"] == "executing"
            and owner["lease"] > self.repo.lease_now
            and not owner["cancel"]
        )

    def claim(self, key: str, tenant: str, worker: str) -> int | None:
        def apply(db):
            row = db["commands"].get(key)
            if (
                not row
                or row["tenant"] != tenant
                or not worker
                or row["state"] != "queued"
                or row["cancel"]
                or not self.child_allowed(db, key, row)
                or (
                    not self.repo.reconciliation_only(db, key, row)
                    and not self.repo.verify_actor(db, row)
                )
                or min(row["expires"], row["intent"]["deadline"]) <= self.repo.now
            ):
                return None
            row.update(
                state="executing",
                worker=worker,
                generation=row["generation"] + 1,
                lease=self.repo.lease_now + self.repo.lease_seconds,
            )
            db["attempts"][identity(key, str(row["generation"]))] = {
                "command": key,
                "worker": worker,
                "generation": row["generation"],
                "lease": row["lease"],
            }
            self.repo.event(db, key, "claimed")
            return row["generation"]

        return self.repo.transact(apply, scope=("command", key))

    def renew(self, key, worker, generation):
        """Renew only the same actively fenced attempt, never resurrect it."""

        def apply(db):
            row = db["commands"].get(key)
            if (
                not row
                or not self.active(row, worker, generation)
                or row["cancel"]
                or not self.child_allowed(db, key, row)
                or not self.repo.verify_actor(db, row)
                or min(row["expires"], row["intent"]["deadline"]) <= self.repo.now
            ):
                return None
            limit = self.repo.lease_now + self.repo.lease_seconds
            if limit > row["lease"]:
                row["lease"] = limit
                self.repo.event(db, key, "lease_renewed")
            return True

        return bool(self.repo.transact(apply, scope=("command", key)))

    def effect(self, key: str, worker: str, generation: int, effect: str, payload: Any) -> bool:
        def apply(db):
            row = db["commands"][key]
            eid = identity(key, effect)
            if (
                not self.active(row, worker, generation)
                or row["cancel"]
                or row["acceptance"]
                or not self.child_allowed(db, key, row)
                or not self.repo.verify_actor(db, row)
                or min(row["expires"], row["intent"]["deadline"]) <= self.repo.now
                or effect not in row["intent"]["effects"]
                or eid in db["effects"]
                or fingerprint(payload) != fingerprint(row["intent"]["effects"][effect])
            ):
                return None
            if "effect_dependencies" in row["intent"]:
                from .saga import Saga

                graph = Saga.dependencies(row["intent"])
                if graph is None or any(
                    db["effects"].get(identity(key, dep), {}).get("outcome") != "SUCCESS"
                    for dep in graph[effect]
                ):
                    return None
            db["effects"][eid] = {
                "command": key,
                "effect": effect,
                "generation": generation,
                "digest": fingerprint(payload),
                "outcome": "intent",
            }
            self.repo.event(db, key, "effect_intent")
            return True

        return bool(self.repo.transact(apply, scope=("command", key)))

    def _verified_receipt(self, db, key, worker, generation, effect, rid, outcome, digest):
        row = db["commands"][key]
        receipt = self.repo.proof_reader.read(row["tenant"], rid)
        record = db["effects"].get(identity(key, effect))
        if receipt is None or record is None:
            return None
        receipt.validate_shape()
        if (
            receipt.tenant,
            receipt.principal,
            receipt.command,
            receipt.generation,
            receipt.effect,
            receipt.payload_digest,
            receipt.outcome,
            receipt.digest,
        ) != (
            row["tenant"],
            row["principal"],
            key,
            generation,
            effect,
            record["digest"],
            outcome,
            digest,
        ):
            return None
        attempt = db["attempts"].get(identity(key, str(generation)))
        if not attempt or attempt["worker"] != worker:
            return None
        return receipt

    def _record_receipt(self, db, key, worker, generation, effect, rid, outcome, digest):
        row = db["commands"][key]
        eid = identity(key, effect)
        receipt_id = identity(row["tenant"], rid)
        record = db["effects"].get(eid)
        receipt = self._verified_receipt(db, key, worker, generation, effect, rid, outcome, digest)
        if receipt is None or record["generation"] != generation:
            return None
        value = {
            "command": key,
            "effect": effect,
            "outcome": outcome,
            "digest": digest,
            "provenance": worker,
            "generation": generation,
        }
        if receipt_id in db["receipts"]:
            return (
                True if db["receipts"][receipt_id] == value and receipt_id in db["proofs"] else None
            )
        if record["outcome"] != "intent" or not PaperTreasury.charge(db, key, receipt):
            return None
        db["receipts"][receipt_id] = value
        db["proofs"][receipt_id] = vars(receipt)
        record["outcome"] = outcome
        self.repo.event(db, key, "effect_receipt")
        return True

    def receipt(self, key, worker, generation, effect, rid, outcome, digest, fault=False):
        def apply(db):
            row = db["commands"].get(key)
            if not row or not self.active(row, worker, generation):
                return None
            return self._record_receipt(db, key, worker, generation, effect, rid, outcome, digest)

        return bool(self.repo.transact(apply, fault, scope=("command", key, rid)))

    def reconcile(self, key, tenant, principal, effect, rid):
        """Resolve only a definitive independent receipt for an old attempt; never reissue it."""

        def apply(db):
            row = db["commands"].get(key)
            record = db["effects"].get(identity(key, effect))
            if (
                not row
                or (row["tenant"], row["principal"]) != (tenant, principal)
                or row["state"] != "reconciliation_required"
                or not record
            ):
                return None
            p = self.repo.proof_reader.read(tenant, rid)
            attempt = db["attempts"].get(identity(key, str(record["generation"])))
            if (
                not p
                or not attempt
                or not self._record_receipt(
                    db,
                    key,
                    attempt["worker"],
                    record["generation"],
                    effect,
                    rid,
                    p.outcome,
                    p.digest,
                )
            ):
                return None
            records = [db["effects"].get(identity(key, e)) for e in row["intent"]["effects"]]
            if all(r and r["outcome"] in ("SUCCESS", "NO_EFFECT") for r in records):
                if not row["cancel"]:
                    row["state"] = (
                        "queued" if all(r["outcome"] == "SUCCESS" for r in records) else "failed"
                    )
                    if row["state"] == "failed":
                        PaperTreasury.release(db, key)
                self.repo.event(db, key, "reconciled")
            return True

        return bool(self.repo.transact(apply, scope=("command", key, rid)))

    def recover(self, key: str) -> bool:
        def apply(db):
            row = db["commands"][key]
            if row["state"] != "executing" or row["lease"] > self.repo.lease_now:
                return None
            unknown = any(
                e["command"] == key and e["outcome"] == "intent" for e in db["effects"].values()
            )
            row.update(
                state=(
                    "reconciliation_required"
                    if unknown or row["cancel"] or row["acceptance"]
                    else "queued"
                ),
                worker=None,
            )
            self.repo.event(db, key, "recovered")
            return True

        return bool(self.repo.transact(apply, scope=("command", key)))

    def expire_unstarted(self, key):
        def apply(db):
            row = db["commands"].get(key)
            if (
                not row
                or row["state"] != "queued"
                or row["generation"] != 0
                or min(row["expires"], row["intent"]["deadline"]) > self.repo.now
            ):
                return None
            row["state"] = "failed"
            PaperTreasury.release(db, key)
            self.repo.event(db, key, "expired_unstarted")
            return True

        return bool(self.repo.transact(apply, scope=("command", key)))

    def _stage_cancel(self, db: dict, key: str, request: str) -> None:
        row = db["commands"][key]
        row["cancel"] = request
        if row["state"] == "queued":
            row["state"] = "cancelled" if row["generation"] == 0 else "reconciliation_required"
        if row["state"] == "cancelled":
            PaperTreasury.release(db, key)
        self.repo.event(db, key, "cancel_requested")

    def cancel(
        self,
        key: str,
        tenant: str,
        principal: str,
        request: str,
        *,
        fault: bool = False,
    ) -> bool:
        """Commit parent and all admitted child requests together; retain receipts."""

        def apply(db):
            row = db["commands"].get(key)
            if not row or (row["tenant"], row["principal"]) != (tenant, principal) or not request:
                return None
            if row["cancel"] and row["cancel"] != request:
                return None
            if not row["cancel"] and row["state"] in {
                "succeeded",
                "failed",
                "cancelled",
            }:
                return None
            plan = db.get("plans", {}).get(key)
            children = []
            if plan:
                for task in plan["nodes"]:
                    child_key = db.get("bindings", {}).get(identity(key, task))
                    if child_key is None:
                        continue
                    child = db["commands"].get(child_key)
                    if (
                        not child
                        or (child["tenant"], child["principal"]) != (tenant, principal)
                        or (child["intent"].get("parent"), child["intent"].get("task"))
                        != (key, task)
                    ):
                        return None
                    children.append((task, child_key, child))
            if not row["cancel"]:
                self._stage_cancel(db, key, request)
            for task, child_key, child in children:
                if not child["cancel"] and child["state"] not in {
                    "succeeded",
                    "failed",
                    "cancelled",
                }:
                    self._stage_cancel(db, child_key, identity(request, task))
            return True

        return bool(self.repo.transact(apply, fault, scope=self.repo.cancellation_scope(key)))

    @staticmethod
    def confirmed_effect(db: dict, key: str, effect: str, payload: Any) -> bool:
        """Bind completion to immutable effect, receipt and originating attempt."""
        record = db["effects"].get(identity(key, effect))
        if not record or record["outcome"] != "SUCCESS" or record["digest"] != fingerprint(payload):
            return False
        attempt = db["attempts"].get(identity(key, str(record["generation"])))
        if (
            not attempt
            or attempt["command"] != key
            or attempt["generation"] != record["generation"]
        ):
            return False
        receipts = [
            r for r in db["receipts"].values() if r["command"] == key and r["effect"] == effect
        ]
        return (
            len(receipts) == 1
            and receipts[0]["outcome"] == "SUCCESS"
            and receipts[0]["generation"] == record["generation"]
            and receipts[0]["provenance"] == attempt["worker"]
            and bool(receipts[0]["digest"])
        )

    def finish(self, key: str, worker: str, generation: int, artifact: str, verified: bool) -> bool:
        # Narrow synthetic acceptance/finalization in one transaction. Real proof binding open.
        def apply(db):
            row = db["commands"][key]
            if (
                not self.active(row, worker, generation)
                or row["cancel"]
                or not verified
                or not artifact
                or not self.child_allowed(db, key, row)
            ):
                return None
            if "workforce_plan" in row["intent"]:
                plan = db.get("plans", {}).get(key)
                if not plan or fingerprint(plan["nodes"]) != row["intent"]["workforce_plan"]:
                    return None
                evidence = {}
                for task in plan["nodes"]:
                    child_key = db.get("bindings", {}).get(identity(key, task))
                    child = db["commands"].get(child_key)
                    if (
                        not child
                        or child["state"] != "succeeded"
                        or not child["acceptance"]
                        or child["terminal_receipt"]
                        != fingerprint([child_key, child["acceptance"]])
                    ):
                        return None
                    if row["intent"].get("metadata", {}).get("deliverable") == "verified_report":
                        from .artifacts import proof_binding

                        if (
                            proof_binding(
                                db,
                                child_key,
                                self.repo.proof_reader,
                                row["tenant"],
                                row["principal"],
                            )
                            is None
                        ):
                            return None
                    evidence[task] = child["terminal_receipt"]
                if artifact != fingerprint(evidence):
                    return None
            if any(
                not self.confirmed_effect(db, key, effect, payload)
                for effect, payload in row["intent"]["effects"].items()
            ):
                return None
            # Existing workforce aggregate is a deterministic child-receipt fingerprint.
            # Every other terminal result needs actual independently read provider artifacts.
            if "workforce_plan" not in row["intent"]:
                proofs = {
                    r["effect"]: db["proofs"][rid]["artifact"]
                    for rid, r in db["receipts"].items()
                    if r["command"] == key and r["outcome"] == "SUCCESS" and rid in db["proofs"]
                }
                if (
                    set(proofs) != set(row["intent"]["effects"])
                    or not proofs
                    or artifact != fingerprint(proofs)
                ):
                    return None
                from .acceptance import evaluate_command

                if not evaluate_command(db, key, self.repo.proof_reader):
                    return None
            PaperTreasury.release(db, key)
            row.update(
                state="succeeded",
                acceptance=artifact,
                terminal_receipt=fingerprint([key, artifact]),
            )
            self.repo.event(db, key, "terminal_success")
            return True

        return bool(self.repo.transact(apply, scope=("command", key)))

    def finalize_cancel(self, key, tenant, principal):
        """Release only when the existing Saga resolution proves every effect settled."""
        from .saga import Saga

        def apply(db):
            row = db["commands"].get(key)
            if (
                not row
                or (row["tenant"], row["principal"]) != (tenant, principal)
                or not row["cancel"]
            ):
                return None
            if row["state"] == "cancelled":
                return True
            if (
                row["state"] != "reconciliation_required"
                or Saga._aggregate(db, key, row)["status"] != "resolved"
            ):
                return None
            plan = db.get("plans", {}).get(key)
            if plan:
                for task in plan["nodes"]:
                    child_key = db["bindings"].get(identity(key, task))
                    if child_key is None:
                        continue
                    child = db["commands"].get(child_key)
                    if not child or Saga._aggregate(db, child_key, child)["status"] != "resolved":
                        return None
            row["state"] = "cancelled"
            PaperTreasury.release(db, key)
            self.repo.event(db, key, "cancel_confirmed")
            return True

        return bool(self.repo.transact(apply, scope=("command", key)))

    def finish_no_effect(self, key, worker, generation):
        def apply(db):
            row = db["commands"].get(key)
            if (
                not row
                or not self.active(row, worker, generation)
                or len(row["intent"]["effects"]) != 1
            ):
                return None
            effect = next(iter(row["intent"]["effects"]))
            record = db["effects"].get(identity(key, effect))
            if not record or record["outcome"] != "NO_EFFECT":
                return None
            if row["cancel"]:
                return None
            PaperTreasury.release(db, key)
            row["state"] = "failed"
            self.repo.event(db, key, "definitive_no_effect")
            return True

        return bool(self.repo.transact(apply, scope=("command", key)))

    def fail_workforce(self, key, worker, generation):
        """Known failed bounded child stops aggregate; unknown child keeps liability."""

        def apply(db):
            row = db["commands"].get(key)
            plan = db["plans"].get(key)
            if not row or not plan or row["cancel"] or not self.active(row, worker, generation):
                return None
            children = {}
            for task in plan["nodes"]:
                ck = db["bindings"].get(identity(key, task))
                if ck:
                    child = db["commands"][ck]
                    if child["state"] not in (
                        "succeeded",
                        "failed",
                        "cancelled",
                    ) or not read_only_effect(child["intent"]["effects"]["work"]):
                        return None
                    children[task] = child
            if not any(c["state"] in ("failed", "cancelled") for c in children.values()):
                return None
            # Any unadmitted independent/runnable child is not evidence of failure.
            for task, node in plan["nodes"].items():
                if task not in children and all(
                    d in children and children[d]["state"] == "succeeded" for d in node["deps"]
                ):
                    return None
            row["state"] = "failed"
            PaperTreasury.release(db, key)
            self.repo.event(db, key, "workforce_insufficient")
            return True

        return bool(self.repo.transact(apply, scope=("command", key)))

    def reject_result(self, key, worker, generation):
        """A definitive but insufficient delivery is failure, not a learned success."""

        def apply(db):
            row = db["commands"].get(key)
            if (
                not row
                or row["cancel"]
                or not self.active(row, worker, generation)
                or not row["intent"]["effects"]
            ):
                return None
            if not all(
                self.confirmed_effect(db, key, e, p) for e, p in row["intent"]["effects"].items()
            ):
                return None
            from .acceptance import evaluate_command

            if evaluate_command(db, key, self.repo.proof_reader):
                return None
            row["state"] = "failed"
            PaperTreasury.release(db, key)
            self.repo.event(db, key, "acceptance_rejected")
            return True

        return bool(self.repo.transact(apply, scope=("command", key)))


class Scheduling:
    def __init__(self, repo: Repository, admission: Admission) -> None:
        self.repo, self.admission = repo, admission

    def configure(
        self,
        tenant: str,
        schedule: str,
        principal: str,
        cap: int,
        intent: dict,
        *,
        metadata=None,
    ) -> bool:
        def apply(db):
            key = identity(tenant, schedule)
            if key in db["schedules"]:
                old = db["schedules"][key]
                return (
                    True
                    if metadata is not None
                    and old.get("metadata") == metadata
                    and old["intent_digest"] == fingerprint(intent)
                    and old["principal"] == principal
                    and old["cap"] == cap
                    else None
                )
            if cap < 1:
                return None
            db["schedules"][key] = {
                "principal": principal,
                "cap": cap,
                "count": 0,
                "active": True,
                "deleted": False,
                "revision": 1,
                "intent_digest": fingerprint(intent),
            }
            if metadata is not None:
                db["schedules"][key].update(metadata=deepcopy(metadata), intent=deepcopy(intent))
                if metadata.get("nominal_start") is not None:
                    try:
                        anchor = self.utc_slot(metadata["nominal_start"])
                        interval = metadata["interval_seconds"]
                        if (
                            type(interval) is not int
                            or interval < 1
                            or metadata["trigger_type"] != "interval"
                            or cap > 10000
                        ):
                            return None
                        datetime.fromisoformat(anchor) + timedelta(seconds=interval * (cap - 1))
                    except (ValueError, TypeError, KeyError, OverflowError):
                        return None
                    db["schedules"][key]["nominal"] = {
                        "anchor": anchor,
                        "interval_seconds": interval,
                        "next_index": 0,
                    }
            return True

        return bool(self.repo.transact(apply, scope=("admission", tenant)))

    def revise_strategy(
        self, tenant, schedule, principal, expected_revision, intent, grant, binding
    ):
        """Objective evolution belongs to the existing schedule and CAS. Old
        nominal occurrences, costs and accepted work are never rewritten."""

        def apply(db):
            row = db["schedules"].get(identity(tenant, schedule))
            if (
                not row
                or row["principal"] != principal
                or row["deleted"]
                or row["revision"] != expected_revision
            ):
                return None
            old = row["intent"]
            policy = old.get("economic_cycle", {})
            new = intent.get("economic_cycle", {})
            before = policy.get("strategy")
            after = new.get("strategy")
            if (
                not before
                or not after
                or after["revision"] != before["revision"] + 1
                or after["objective"] != before["objective"]
                or {k: v for k, v in old.items() if k != "economic_cycle"}
                != {k: v for k, v in intent.items() if k != "economic_cycle"}
                or {k: v for k, v in policy.items() if k != "strategy"}
                != {k: v for k, v in new.items() if k != "strategy"}
            ):
                return None
            # Never supersede a command whose provider outcome may still be unknown.
            related = [
                r
                for r in db["commands"].values()
                if r["tenant"] == tenant
                and r["principal"] == principal
                and r["intent"].get("metadata", {}).get("strategy_acquisition", {}).get("schedule")
                == schedule
            ]
            if any(r["state"] not in ("succeeded", "failed", "cancelled") for r in related):
                return None
            committed = sum(r["intent"]["paper_quote"]["max_cost_cents"] for r in related)
            if committed > after.get("acquisition_cap_cents", 0):
                return None
            if (
                grant.tenant != tenant
                or grant.principal != principal
                or grant.intent_digest != fingerprint(intent)
                or grant.expires <= self.repo.now
                or not self.repo.verify_grant(tenant, principal, intent, grant, binding)
            ):
                return None
            version = {
                "revision": row["revision"],
                "strategy": deepcopy(before),
                "intent_digest": row["intent_digest"],
                "effective_through_sequence": row["count"],
                "replacement_authorization": deepcopy(grant.authorization),
            }
            row.setdefault("strategy_history", []).append(version)
            row["revision"] += 1
            row["intent"] = deepcopy(intent)
            row["intent_digest"] = fingerprint(intent)
            row["metadata"]["mission_payload"] = {"economic_cycle": deepcopy(new)}
            return True

        return bool(self.repo.transact(apply, scope=("admission", tenant)))

    def set_active(self, tenant, schedule, principal, active, deleted=False):
        def apply(db):
            row = db["schedules"].get(identity(tenant, schedule))
            if not row or row["principal"] != principal or row["deleted"]:
                return None
            row.update(active=active and not deleted, deleted=deleted)
            return True

        return bool(self.repo.transact(apply, scope=("admission", tenant)))

    def pause(self, tenant: str, schedule: str, delete: bool = False) -> None:
        def apply(db):
            db["schedules"][identity(tenant, schedule)].update(active=False, deleted=delete)
            return True

        self.repo.transact(apply, scope=("admission", tenant))

    @staticmethod
    def utc_slot(slot):
        if not isinstance(slot, str):
            raise ValueError("slot must be text")
        instant = datetime.fromisoformat(slot.replace("Z", "+00:00"))
        if instant.tzinfo is None:
            raise ValueError("Timezone required")
        return instant.astimezone(timezone.utc).isoformat()

    @staticmethod
    def next_nominal(job):
        nominal = job.get("nominal")
        if not nominal or not job["active"] or job["deleted"] or job["count"] >= job["cap"]:
            return None
        anchor = datetime.fromisoformat(nominal["anchor"])
        return (
            anchor + timedelta(seconds=nominal["interval_seconds"] * nominal["next_index"])
        ).isoformat()

    @staticmethod
    def occurrence(tenant: str, schedule: str, kind: str, slot: str, principal: str) -> str:
        if kind == "scheduled":
            slot = Scheduling.utc_slot(slot)
        elif kind == "manual" and slot:
            slot = identity(principal, slot)
        else:
            raise ValueError("Unsupported occurrence")
        return identity(tenant, schedule, kind, slot)

    def submit(
        self,
        tenant: str,
        schedule: str,
        principal: str,
        kind: str,
        slot: str,
        revision: int,
        intent: dict,
        grant: Grant,
        *,
        read_allowed: bool = True,
        fault: bool = False,
        lost_ack: bool = False,
        nominal_now: str | None = None,
        economic=None,
    ) -> str | None:
        try:
            oid = self.occurrence(tenant, schedule, kind, slot, principal)
        except (ValueError, TypeError):
            return None

        def apply(db):
            job = db["schedules"].get(identity(tenant, schedule))
            if not job or job["principal"] != principal:
                return None
            old = db["occurrences"].get(oid)
            if old:
                return (
                    (oid if "economic" in old else old["command"])
                    if (
                        read_allowed
                        and old["revision"] == revision
                        and old["digest"] == fingerprint(intent)
                        and old["principal"] == principal
                    )
                    else None
                )
            if (
                not job["active"]
                or job["deleted"]
                or job["count"] >= job["cap"]
                or job["revision"] != revision
                or job["intent_digest"] != fingerprint(intent)
            ):
                return None
            if job.get("nominal") and kind == "scheduled":
                try:
                    actual = self.utc_slot(slot)
                    if actual != self.next_nominal(job) or datetime.fromisoformat(
                        actual
                    ) > datetime.fromisoformat(self.utc_slot(nominal_now)):
                        return None
                except (ValueError, TypeError, OverflowError):
                    return None
            policy = job.get("intent", {}).get("economic_cycle")
            if bool(policy) != bool(economic):
                return None
            if policy:
                if (
                    grant.tenant != tenant
                    or grant.principal != principal
                    or grant.intent_digest != fingerprint(intent)
                    or grant.expires <= self.repo.now
                    or not self.repo.verify_grant(tenant, principal, intent, grant, oid)
                ):
                    return None
                from .economic_cycle import stage_choice

                selected = stage_choice(
                    self, db, tenant, principal, schedule, kind, slot, job, economic
                )
                if selected is None:
                    return None
                key, decision = selected
            else:
                key = self.admission.stage(db, tenant, principal, oid, intent, grant)
                if key is None:
                    return None
            job["count"] += 1
            if job.get("nominal") and kind == "scheduled":
                job["nominal"]["next_index"] += 1
            db["occurrences"][oid] = {
                "command": key,
                "revision": revision,
                "principal": principal,
                "digest": fingerprint(intent),
                "sequence": job["count"],
            }
            if policy:
                db["occurrences"][oid]["economic"] = decision
            if grant.authorization is not None:
                db["occurrences"][oid]["authorization"] = deepcopy(grant.authorization)
            return oid if policy else key

        result = self.repo.transact(
            apply,
            fault,
            scope=self.repo.occurrence_scope(tenant, schedule, principal, oid),
        )
        return None if lost_ack else result

    def project(self, tenant: str, schedule: str, principal: str) -> dict | None:
        db = (
            self.repo.tenant_snapshot(tenant)
            if hasattr(self.repo, "tenant_snapshot")
            else self.repo.snapshot()
        )
        job = db["schedules"].get(identity(tenant, schedule))
        if not job or job["principal"] != principal:
            return None
        rows = [
            row
            for oid, row in db["occurrences"].items()
            if json.loads(oid)[:2] == [tenant, schedule]
        ]
        if not rows:
            return None
        row = max(rows, key=lambda r: r["sequence"])
        if row.get("economic", {}).get("portfolio_version") in (2, 3):
            from .economic_cycle import members

            keys = [m["command"] for m in members(row)]
            commands = [db["commands"][key] for key in keys]
            state = (
                "no_action"
                if not commands
                else (
                    "portfolio_terminal"
                    if all(c["state"] in ("succeeded", "failed", "cancelled") for c in commands)
                    else "portfolio_pending"
                )
            )
            return {
                "command": None,
                "state": state,
                "version": max((c["version"] for c in commands), default=0),
            }
        if row["command"] is None and "economic" in row:
            return {"command": None, "state": "no_action", "version": 0}
        cmd = db["commands"][row["command"]]
        return {
            "command": row["command"],
            "state": cmd["state"],
            "version": cmd["version"],
        }
