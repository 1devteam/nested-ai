"""COMPOSE-03 scoped synthetic model; no application or provider connections."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from dataclasses import dataclass
import json
from typing import Any, Callable

from composition_helper import canonical
import hashlib


def identity(*parts: str) -> str:
    return canonical(parts)


def fingerprint(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


@dataclass(frozen=True)
class Grant:
    tenant: str
    principal: str
    intent_digest: str
    expires: int


class Repository:
    """Single copy/commit store; sequential rollback model, not SQL isolation."""
    def __init__(self) -> None:
        self._state = {name: {} for name in (
            "commands", "keys", "attempts", "effects", "receipts", "events",
            "schedules", "occurrences")}
        self.now = 0

    def snapshot(self) -> dict:
        return deepcopy(self._state)

    def transact(self, operation: Callable[[dict], Any], fault: bool = False, *,
                 scope: tuple[str, ...] | None = None) -> Any:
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
    def compensation_scope(source: str, effect: str, tenant: str, principal: str) -> tuple[str, ...]:
        return ("compensation", tenant, principal, source, effect)

    @staticmethod
    def cancellation_scope(key: str) -> tuple[str, ...]:
        return ("command", key)

    @staticmethod
    def event(db: dict, key: str, kind: str) -> None:
        row = db["commands"][key]
        row["version"] += 1
        db["events"][identity(key, str(row["version"]))] = {
            "command": key, "version": row["version"], "kind": kind}


class Admission:
    def __init__(self, repo: Repository) -> None:
        self.repo = repo

    def stage(self, db: dict, tenant: str, principal: str, token: str,
              intent: dict, grant: Grant, *, compensation: bool = False) -> str | None:
        if not isinstance(intent, dict):
            return None
        try:
            parts = json.loads(token)
        except (ValueError, TypeError):
            parts = None
        reserved = isinstance(parts, list) and bool(parts) and parts[0] == "saga-compensation"
        if reserved != compensation or ("compensation_of" in intent) != compensation:
            return None
        if compensation:
            from compose05 import Saga
            if len(parts) != 3 or not all(isinstance(p, str) for p in parts) or token != identity(*parts):
                return None
            if Saga._proposal(db, parts[1], parts[2], tenant, principal, intent.get("deadline")) != intent:
                return None
        if "effect_dependencies" in intent:
            from compose05 import Saga
            if Saga.dependencies(intent) is None:
                return None
        digest = fingerprint(intent)
        if (not all((tenant, principal, token)) or grant.tenant != tenant
                or grant.principal != principal or grant.intent_digest != digest
                or grant.expires <= self.repo.now or intent.get("paid") is not False
                or intent.get("deadline", 0) <= self.repo.now
                or not isinstance(intent.get("effects"), dict)):
            return None
        binding = identity(tenant, principal, token)
        previous = db["keys"].get(binding)
        if previous:
            return previous if db["commands"][previous]["intent_digest"] == digest else None
        key = identity(tenant, fingerprint(binding))
        db["keys"][binding] = key
        db["commands"][key] = {
            "tenant": tenant, "principal": principal, "intent_digest": digest,
            "intent": deepcopy(intent), "expires": grant.expires, "state": "queued",
            "version": 0, "generation": 0, "worker": None, "lease": 0,
            "cancel": None, "acceptance": None, "terminal_receipt": None}
        self.repo.event(db, key, "admitted")
        return key

    def submit(self, tenant: str, principal: str, token: str, intent: dict,
               grant: Grant, fault: bool = False) -> str | None:
        return self.repo.transact(
            lambda db: self.stage(db, tenant, principal, token, intent, grant), fault,
            scope=self.repo.admission_scope(tenant, principal, token))

    def readback(self, key: str, tenant: str, principal: str, allowed: bool) -> dict | None:
        row = self.repo.snapshot()["commands"].get(key)
        return row if allowed and row and (row["tenant"], row["principal"]) == (tenant, principal) else None


class Lifecycle:
    """All command mutations pass through the canonical repository."""
    def __init__(self, repo: Repository) -> None:
        self.repo = repo

    def active(self, row: dict, worker: str, generation: int) -> bool:
        return (row["state"] == "executing" and row["worker"] == worker
                and row["generation"] == generation and row["lease"] > self.repo.now)

    @staticmethod
    def child_allowed(db: dict, key: str, row: dict) -> bool:
        """Require a canonical binding and an uncancelled parent for new work."""
        parent = row["intent"].get("parent")
        if parent is None:
            return True
        owner = db["commands"].get(parent)
        task = row["intent"].get("task")
        return bool(owner and isinstance(task, str)
                    and db.get("bindings", {}).get(identity(parent, task)) == key
                    and (owner["tenant"], owner["principal"]) == (row["tenant"], row["principal"])
                    and owner["state"] == "executing" and not owner["cancel"])

    def claim(self, key: str, tenant: str, worker: str) -> int | None:
        def apply(db):
            row = db["commands"].get(key)
            if (not row or row["tenant"] != tenant or not worker or row["state"] != "queued"
                    or row["cancel"] or not self.child_allowed(db, key, row)
                    or min(row["expires"], row["intent"]["deadline"]) <= self.repo.now):
                return None
            row.update(state="executing", worker=worker, generation=row["generation"]+1,
                       lease=self.repo.now+5)
            db["attempts"][identity(key, str(row["generation"]))] = {
                "command": key, "worker": worker, "generation": row["generation"], "lease": row["lease"]}
            self.repo.event(db, key, "claimed")
            return row["generation"]
        return self.repo.transact(apply, scope=("command", key))

    def effect(self, key: str, worker: str, generation: int, effect: str, payload: Any) -> bool:
        def apply(db):
            row = db["commands"][key]
            eid = identity(key, effect)
            if (not self.active(row, worker, generation) or row["cancel"] or row["acceptance"]
                    or not self.child_allowed(db, key, row)
                    or min(row["expires"], row["intent"]["deadline"]) <= self.repo.now
                    or effect not in row["intent"]["effects"] or eid in db["effects"]
                    or fingerprint(payload) != fingerprint(row["intent"]["effects"][effect])):
                return None
            if "effect_dependencies" in row["intent"]:
                from compose05 import Saga
                graph = Saga.dependencies(row["intent"])
                if graph is None or any(db["effects"].get(identity(key, dep), {}).get("outcome") != "SUCCESS"
                                        for dep in graph[effect]):
                    return None
            db["effects"][eid] = {"command": key, "effect": effect, "generation": generation,
                                  "digest": fingerprint(payload), "outcome": "intent"}
            self.repo.event(db, key, "effect_intent")
            return True
        return bool(self.repo.transact(apply, scope=("command", key)))

    def receipt(self, key: str, worker: str, generation: int, effect: str,
                rid: str, outcome: str, digest: str, fault: bool = False) -> bool:
        def apply(db):
            row = db["commands"][key]
            eid, receipt_id = identity(key, effect), identity(row["tenant"], rid)
            record = db["effects"].get(eid)
            if (not self.active(row, worker, generation) or not record or not rid or not digest
                    or record["generation"] != generation
                    or outcome not in {"SUCCESS", "NO_EFFECT"}):
                return None
            value = {"command": key, "effect": effect, "outcome": outcome, "digest": digest,
                     "provenance": worker, "generation": generation}
            if receipt_id in db["receipts"]:
                return True if db["receipts"][receipt_id] == value else None
            if record["outcome"] != "intent":
                return None
            db["receipts"][receipt_id] = value
            record["outcome"] = outcome
            self.repo.event(db, key, "effect_receipt")
            return True
        return bool(self.repo.transact(apply, fault, scope=("command", key, rid)))

    def recover(self, key: str) -> bool:
        def apply(db):
            row = db["commands"][key]
            if row["state"] != "executing" or row["lease"] > self.repo.now:
                return None
            unknown = any(e["command"] == key and e["outcome"] == "intent" for e in db["effects"].values())
            row.update(state="reconciliation_required" if unknown or row["cancel"] or row["acceptance"]
                       else "queued", worker=None)
            self.repo.event(db, key, "recovered")
            return True
        return bool(self.repo.transact(apply, scope=("command", key)))

    def _stage_cancel(self, db: dict, key: str, request: str) -> None:
        row = db["commands"][key]
        row["cancel"] = request
        if row["state"] == "queued":
            row["state"] = "cancelled" if row["generation"] == 0 else "reconciliation_required"
        self.repo.event(db, key, "cancel_requested")

    def cancel(self, key: str, tenant: str, principal: str, request: str,
               *, fault: bool = False) -> bool:
        """Commit parent and all admitted child requests together; retain receipts."""
        def apply(db):
            row = db["commands"].get(key)
            if not row or (row["tenant"], row["principal"]) != (tenant, principal) or not request:
                return None
            if row["cancel"] and row["cancel"] != request:
                return None
            if not row["cancel"] and row["state"] in {"succeeded", "failed", "cancelled"}:
                return None
            plan = db.get("plans", {}).get(key)
            children = []
            if plan:
                for task in plan["nodes"]:
                    child_key = db.get("bindings", {}).get(identity(key, task))
                    if child_key is None:
                        continue
                    child = db["commands"].get(child_key)
                    if (not child or (child["tenant"], child["principal"]) != (tenant, principal)
                            or (child["intent"].get("parent"), child["intent"].get("task")) != (key, task)):
                        return None
                    children.append((task, child_key, child))
            if not row["cancel"]:
                self._stage_cancel(db, key, request)
            for task, child_key, child in children:
                if not child["cancel"] and child["state"] not in {"succeeded", "failed", "cancelled"}:
                    self._stage_cancel(db, child_key, identity(request, task))
            return True
        return bool(self.repo.transact(apply, fault, scope=self.repo.cancellation_scope(key)))

    @staticmethod
    def confirmed_effect(db: dict, key: str, effect: str, payload: Any) -> bool:
        """Bind completion to immutable effect, receipt and originating attempt."""
        record = db["effects"].get(identity(key, effect))
        if (not record or record["outcome"] != "SUCCESS"
                or record["digest"] != fingerprint(payload)):
            return False
        attempt = db["attempts"].get(identity(key, str(record["generation"])))
        if not attempt or attempt["command"] != key or attempt["generation"] != record["generation"]:
            return False
        receipts = [r for r in db["receipts"].values()
                    if r["command"] == key and r["effect"] == effect]
        return (len(receipts) == 1 and receipts[0]["outcome"] == "SUCCESS"
                and receipts[0]["generation"] == record["generation"]
                and receipts[0]["provenance"] == attempt["worker"]
                and bool(receipts[0]["digest"]))

    def finish(self, key: str, worker: str, generation: int, artifact: str, verified: bool) -> bool:
        # Narrow synthetic acceptance/finalization in one transaction. Real proof binding open.
        def apply(db):
            row = db["commands"][key]
            if (not self.active(row, worker, generation) or row["cancel"] or not verified
                    or not artifact or not self.child_allowed(db, key, row)):
                return None
            if "workforce_plan" in row["intent"]:
                plan = db.get("plans", {}).get(key)
                if not plan or fingerprint(plan["nodes"]) != row["intent"]["workforce_plan"]:
                    return None
                evidence = {}
                for task in plan["nodes"]:
                    child_key = db.get("bindings", {}).get(identity(key, task))
                    child = db["commands"].get(child_key)
                    if (not child or child["state"] != "succeeded" or not child["acceptance"]
                            or child["terminal_receipt"] != fingerprint([child_key, child["acceptance"]])):
                        return None
                    evidence[task] = child["terminal_receipt"]
                if artifact != fingerprint(evidence):
                    return None
            if any(not self.confirmed_effect(db, key, effect, payload)
                   for effect, payload in row["intent"]["effects"].items()):
                return None
            row.update(state="succeeded", acceptance=artifact, terminal_receipt=fingerprint([key, artifact]))
            self.repo.event(db, key, "terminal_success")
            return True
        return bool(self.repo.transact(apply, scope=("command", key)))


class Scheduling:
    def __init__(self, repo: Repository, admission: Admission) -> None:
        self.repo, self.admission = repo, admission

    def configure(self, tenant: str, schedule: str, principal: str, cap: int, intent: dict) -> bool:
        def apply(db):
            key = identity(tenant, schedule)
            if key in db["schedules"] or cap < 1:
                return None
            db["schedules"][key] = {"principal": principal, "cap": cap, "count": 0,
                                   "active": True, "deleted": False, "revision": 1,
                                   "intent_digest": fingerprint(intent)}
            return True
        return bool(self.repo.transact(apply, scope=("admission", tenant)))

    def pause(self, tenant: str, schedule: str, delete: bool = False) -> None:
        def apply(db):
            db["schedules"][identity(tenant,schedule)].update(active=False, deleted=delete)
            return True
        self.repo.transact(apply, scope=("admission", tenant))

    @staticmethod
    def occurrence(tenant: str, schedule: str, kind: str, slot: str, principal: str) -> str:
        if kind == "scheduled":
            instant = datetime.fromisoformat(slot.replace("Z", "+00:00"))
            if instant.tzinfo is None:
                raise ValueError("Timezone required")
            slot = instant.astimezone(timezone.utc).isoformat()
        elif kind == "manual" and slot:
            slot = identity(principal, slot)
        else:
            raise ValueError("Unsupported occurrence")
        return identity(tenant,schedule,kind,slot)

    def submit(self, tenant: str, schedule: str, principal: str, kind: str, slot: str,
               revision: int, intent: dict, grant: Grant, *, read_allowed: bool = True,
               fault: bool = False, lost_ack: bool = False) -> str | None:
        try:
            oid = self.occurrence(tenant,schedule,kind,slot,principal)
        except (ValueError, TypeError):
            return None
        def apply(db):
            job = db["schedules"].get(identity(tenant,schedule))
            if not job or job["principal"] != principal:
                return None
            old = db["occurrences"].get(oid)
            if old:
                return old["command"] if (read_allowed and old["revision"] == revision
                    and old["digest"] == fingerprint(intent)
                    and old["principal"] == principal) else None
            if (not job["active"] or job["deleted"] or job["count"] >= job["cap"]
                    or job["revision"] != revision or job["intent_digest"] != fingerprint(intent)):
                return None
            key = self.admission.stage(db,tenant,principal,oid,intent,grant)
            if key is None:
                return None
            job["count"] += 1
            db["occurrences"][oid] = {"command": key, "revision": revision,
                "principal": principal, "digest": fingerprint(intent), "sequence": job["count"]}
            return key
        result = self.repo.transact(apply,fault,scope=self.repo.occurrence_scope(tenant,schedule,principal,oid))
        return None if lost_ack else result

    def project(self, tenant: str, schedule: str, principal: str) -> dict | None:
        db = self.repo.snapshot()
        job = db["schedules"].get(identity(tenant,schedule))
        if not job or job["principal"] != principal:
            return None
        rows = [row for oid,row in db["occurrences"].items()
                if json.loads(oid)[:2] == [tenant,schedule]]
        if not rows:
            return None
        row = max(rows,key=lambda r:r["sequence"])
        cmd = db["commands"][row["command"]]
        return {"command": row["command"], "state": cmd["state"], "version": cmd["version"]}
