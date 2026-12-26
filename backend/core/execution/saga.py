"""Read-only saga coordination over canonical command/effect receipts.

Synthetic proposal model: no provider calls, ledger mutations, or competing
command state. Compensation is a new authorized command, not an undo of truth.
"""

from __future__ import annotations

from collections import deque

from .contracts import read_only_effect
from .lifecycle import Admission, Grant, Repository, fingerprint, identity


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
    def dependencies(intent: dict) -> dict | None:
        """Validate an immutable forward effect DAG; legacy single effects are independent."""
        effects = intent.get("effects")
        if not isinstance(effects, dict) or any(not isinstance(k, str) or not k for k in effects):
            return None
        graph = intent.get("effect_dependencies")
        if graph is None:
            return {key: [] for key in effects} if len(effects) <= 1 else None
        if not isinstance(graph, dict) or set(graph) != set(effects) or len(graph) > 256:
            return None
        children = {key: [] for key in graph}
        degree = {}
        for key, deps in graph.items():
            if (
                not isinstance(deps, list)
                or any(not isinstance(d, str) for d in deps)
                or len(set(deps)) != len(deps)
                or any(d not in graph or d == key for d in deps)
            ):
                return None
            degree[key] = len(deps)
            for dep in deps:
                children[dep].append(key)
        queue = deque(key for key in graph if degree[key] == 0)
        visited = 0
        while queue:
            key = queue.popleft()
            visited += 1
            for child in children[key]:
                degree[child] -= 1
                if degree[child] == 0:
                    queue.append(child)
        return graph if visited == len(graph) else None

    @staticmethod
    def _receipt(db, source, effect, outcome):
        record = db["effects"].get(identity(source, effect))
        if not record or record["outcome"] != outcome:
            return None
        matches = [
            (key, value)
            for key, value in db["receipts"].items()
            if value["command"] == source
            and value["effect"] == effect
            and value["outcome"] == outcome
            and value["generation"] == record["generation"]
        ]
        return matches[0] if len(matches) == 1 else None

    @staticmethod
    def _base_payload(db, source, effect, row):
        proof = Saga._receipt(db, source, effect, "SUCCESS")
        inventory = row["intent"].get("compensations", {})
        if not proof or not isinstance(inventory, dict) or effect not in inventory:
            return None
        rid, receipt = proof
        return {
            "source": source,
            "effect": effect,
            "receipt": rid,
            "receipt_digest": fingerprint(receipt),
            "operation": inventory[effect],
        }

    @staticmethod
    def _resolved(db, source, effect, row):
        """Terminal evidence is monotonic; no reliance on a mutable saga status."""
        record = db["effects"].get(identity(source, effect))
        if not record:
            return "not_started"
        if Saga._receipt(db, source, effect, "NO_EFFECT"):
            return "no_effect"
        # Explicit bounded fixture read-only effect never needs compensation.
        # The original definite independently recorded receipt and actual charge remain.
        observed = Saga._receipt(db, source, effect, "SUCCESS")
        if (
            observed
            and read_only_effect(row["intent"]["effects"].get(effect, {}))
        ):
            proof = db.get("proofs", {}).get(observed[0])
            if (
                proof
                and proof.get("payload_digest") == record["digest"]
                and proof.get("outcome") == "SUCCESS"
            ):
                return "read_only_settled"
        base = Saga._base_payload(db, source, effect, row)
        if base is None:
            return "reconciliation_required"
        key = db["keys"].get(
            identity(
                row["tenant"],
                row["principal"],
                identity("saga-compensation", source, effect),
            )
        )
        child = db["commands"].get(key)
        if child is None:
            return "compensation_required"
        intent = child["intent"]
        payload = intent.get("compensation_of")
        if (
            not isinstance(payload, dict)
            or any(payload.get(k) != v for k, v in base.items())
            or intent.get("effects") != {"compensate": payload}
            or fingerprint(intent) != child["intent_digest"]
            or (child["tenant"], child["principal"]) != (row["tenant"], row["principal"])
        ):
            return "reconciliation_required"
        if (
            child["state"] == "succeeded"
            and child["acceptance"]
            and child["terminal_receipt"] == fingerprint([key, child["acceptance"]])
            and Saga._receipt(db, key, "compensate", "SUCCESS")
        ):
            return "compensated"
        return (
            "compensation_pending"
            if child["state"] in {"queued", "executing"}
            else "reconciliation_required"
        )

    @staticmethod
    def _descendants(graph, effect):
        children = {key: [] for key in graph}
        for key, deps in graph.items():
            for dep in deps:
                children[dep].append(key)
        seen, stack = set(), list(children[effect])
        while stack:
            node = stack.pop()
            if node not in seen:
                seen.add(node)
                stack.extend(children[node])
        return sorted(seen)

    @staticmethod
    def _stopped(row):
        return row["state"] in {"failed", "cancelled", "reconciliation_required"}

    @staticmethod
    def _parent_context(db, source, row):
        """Validate ownership and binding independently of compensation readiness."""
        parent = row["intent"].get("parent")
        task = row["intent"].get("task")
        owner = db["commands"].get(parent)
        plan = db.get("plans", {}).get(parent)
        if (
            not owner
            or not plan
            or (owner["tenant"], owner["principal"]) != (row["tenant"], row["principal"])
            or (plan["tenant"], plan["principal"]) != (row["tenant"], row["principal"])
            or owner["intent"].get("workforce_plan") != fingerprint(plan["nodes"])
            or task not in plan["nodes"]
            or db.get("bindings", {}).get(identity(parent, task)) != source
        ):
            return None
        return owner, plan

    @staticmethod
    def _forward_stopped(db, source, row):
        """Shared eligibility predicate, not a grant or a lifecycle transition."""
        if row["intent"].get("parent") is None:
            return Saga._stopped(row)
        context = Saga._parent_context(db, source, row)
        if context is None:
            return False
        owner, _ = context
        return (
            Saga._stopped(owner)
            and (owner["state"] != "reconciliation_required" or bool(owner["cancel"]))
            and (Saga._stopped(row) or row["state"] == "succeeded")
        )

    @staticmethod
    def _workforce_witness(db, source, row):
        """Reuse the immutable parent plan; absent binding is not inferred success."""
        parent = row["intent"].get("parent")
        if parent is None:
            return {}
        context = Saga._parent_context(db, source, row)
        if context is None or not Saga._forward_stopped(db, source, row):
            return None
        _, plan = context
        task = row["intent"]["task"]
        graph = {key: node["deps"] for key, node in plan["nodes"].items()}
        witness = {
            "parent": parent,
            "plan": fingerprint(plan["nodes"]),
            "dependents": {},
        }
        for dependent in Saga._descendants(graph, task):
            key = db["bindings"].get(identity(parent, dependent))
            if key is None:
                witness["dependents"][dependent] = {"state": "unadmitted"}
                continue
            child = db["commands"].get(key)
            if (
                not child
                or (child["tenant"], child["principal"]) != (row["tenant"], row["principal"])
                or (child["intent"].get("parent"), child["intent"].get("task"))
                != (parent, dependent)
                or child["state"]
                not in {"succeeded", "failed", "cancelled", "reconciliation_required"}
                or child["state"] == "reconciliation_required"
                and not child["cancel"]
            ):
                return None
            effects = Saga.dependencies(child["intent"])
            if effects is None:
                return None
            proofs = {}
            for name in sorted(effects):
                status = Saga._resolved(db, key, name, child)
                if status == "compensated":
                    undo = db["keys"][
                        identity(
                            row["tenant"],
                            row["principal"],
                            identity("saga-compensation", key, name),
                        )
                    ]
                    proofs[name] = {
                        "command": undo,
                        "receipt": db["commands"][undo]["terminal_receipt"],
                    }
                elif status == "no_effect":
                    rid, receipt = Saga._receipt(db, key, name, "NO_EFFECT")
                    proofs[name] = {"receipt": rid, "digest": fingerprint(receipt)}
                elif status == "not_started":
                    proofs[name] = {"state": "not_started"}
                else:
                    return None
            witness["dependents"][dependent] = {"command": key, "effects": proofs}
        return witness

    @staticmethod
    def _proposal(
        db: dict, source: str, effect: str, tenant: str, principal: str, deadline: int
    ) -> dict | None:
        row = db["commands"].get(source)
        if (
            not row
            or (row["tenant"], row["principal"]) != (tenant, principal)
            or type(deadline) is not int
            or deadline <= 0
            or "compensation_of" in row["intent"]
        ):
            return None
        # Only after the forward operation has stopped. No speculative undo
        # of an executing command or of an unknown provider outcome.
        if not Saga._forward_stopped(db, source, row):
            return None
        workforce = Saga._workforce_witness(db, source, row)
        if workforce is None:
            return None
        graph = Saga.dependencies(row["intent"])
        if graph is None or effect not in graph:
            return None
        payload = Saga._base_payload(db, source, effect, row)
        if payload is None:
            return None
        # Every transitive dependent must be definitively absent, no-effect,
        # or compensated. Bind the witness into the new grant.
        resolved = {}
        for dependent in Saga._descendants(graph, effect):
            status = Saga._resolved(db, source, dependent, row)
            if status not in {
                "not_started",
                "no_effect",
                "compensated",
                "read_only_settled",
            }:
                return None
            if status == "compensated":
                key = db["keys"][
                    identity(
                        tenant,
                        principal,
                        identity("saga-compensation", source, dependent),
                    )
                ]
                resolved[dependent] = {
                    "command": key,
                    "receipt": db["commands"][key]["terminal_receipt"],
                }
            elif status == "no_effect":
                rid, receipt = Saga._receipt(db, source, dependent, "NO_EFFECT")
                resolved[dependent] = {"receipt": rid, "digest": fingerprint(receipt)}
            else:
                resolved[dependent] = {"state": "not_started"}
        if "effect_dependencies" in row["intent"]:
            payload["resolved_dependents"] = resolved
        if workforce:
            payload["workforce_resolution"] = workforce
        return {
            "paid": False,
            "deadline": deadline,
            "effects": {"compensate": payload},
            "compensation_of": payload,
        }

    def proposal(
        self, source: str, effect: str, tenant: str, principal: str, deadline: int
    ) -> dict | None:
        """Read-only proposal; never creates or extends a grant."""
        return self._proposal(
            self.repo.compensation_snapshot(source, effect, tenant, principal),
            source,
            effect,
            tenant,
            principal,
            deadline,
        )

    def dispatch(
        self,
        source: str,
        effect: str,
        tenant: str,
        principal: str,
        deadline: int,
        grant: Grant,
        *,
        fault: bool = False,
    ) -> str | None:
        """Revalidate original evidence under the canonical scoped transaction."""

        def stage(db):
            intent = self._proposal(db, source, effect, tenant, principal, deadline)
            if intent is None:
                return None
            token = identity("saga-compensation", source, effect)
            return self.admission.stage(
                db, tenant, principal, token, intent, grant, compensation=True
            )

        return self.repo.transact(
            stage,
            fault,
            scope=self.repo.compensation_scope(source, effect, tenant, principal),
        )

    @staticmethod
    def _observe(db, source, effect, row):
        """One proof interpretation for individual and aggregate readback."""
        graph = Saga.dependencies(row["intent"])
        if graph is None or effect not in graph:
            return "reconciliation_required"
        status = Saga._resolved(db, source, effect, row)
        if status in {"compensated", "compensation_pending"}:
            key = db["keys"].get(
                identity(
                    row["tenant"],
                    row["principal"],
                    identity("saga-compensation", source, effect),
                )
            )
            child = db["commands"][key]
            expected = Saga._proposal(
                db,
                source,
                effect,
                row["tenant"],
                row["principal"],
                child["intent"]["deadline"],
            )
            if expected is None or fingerprint(expected) != child["intent_digest"]:
                return "reconciliation_required"
        return status

    @staticmethod
    def _aggregate(db, source, row):
        graph = Saga.dependencies(row["intent"])
        if graph is None:
            return {"status": "reconciliation_required", "effects": {}}
        effects = {key: Saga._observe(db, source, key, row) for key in sorted(graph)}
        if (
            row["intent"].get("parent") is not None
            and Saga._parent_context(db, source, row) is None
        ):
            status = "reconciliation_required"
        elif not Saga._forward_stopped(db, source, row):
            status = "forward_not_stopped"
        elif any(v == "reconciliation_required" for v in effects.values()):
            status = "reconciliation_required"
        elif all(
            v in {"not_started", "no_effect", "compensated", "read_only_settled"}
            for v in effects.values()
        ):
            status = "resolved"
        else:
            status = "compensation_pending"
        return {"status": status, "effects": effects}

    def aggregate(self, source: str, tenant: str, principal: str) -> dict | None:
        """One consistent source-scoped projection; never a lifecycle transition."""
        db = self.repo.compensation_snapshot(source, "", tenant, principal)
        row = db["commands"].get(source)
        if not row or (row["tenant"], row["principal"]) != (tenant, principal):
            return None
        return self._aggregate(db, source, row)

    def workforce_aggregate(self, parent: str, tenant: str, principal: str) -> dict | None:
        """Derive parent and child resolution from one consistent family snapshot."""
        db = self.repo.compensation_snapshot(parent, "", tenant, principal)
        row = db["commands"].get(parent)
        plan = db.get("plans", {}).get(parent)
        if (
            not row
            or not plan
            or (row["tenant"], row["principal"]) != (tenant, principal)
            or (plan["tenant"], plan["principal"]) != (tenant, principal)
            or row["intent"].get("workforce_plan") != fingerprint(plan["nodes"])
        ):
            return None
        own = self._aggregate(db, parent, row)
        stopped = self._stopped(row) and (
            row["state"] != "reconciliation_required" or bool(row["cancel"])
        )
        children = {}
        for task in sorted(plan["nodes"]):
            key = db["bindings"].get(identity(parent, task))
            child = db["commands"].get(key)
            if key is None:
                children[task] = {
                    "command": None,
                    "status": "unadmitted",
                    "effects": {},
                }
            elif (
                not child
                or (child["tenant"], child["principal"]) != (tenant, principal)
                or (child["intent"].get("parent"), child["intent"].get("task")) != (parent, task)
            ):
                children[task] = {
                    "command": key,
                    "status": "reconciliation_required",
                    "effects": {},
                }
            else:
                children[task] = {"command": key, **self._aggregate(db, key, child)}
        statuses = {own["status"], *(c["status"] for c in children.values())}
        if not stopped:
            status = "forward_not_stopped"
        elif "reconciliation_required" in statuses:
            status = "reconciliation_required"
        elif statuses <= {"resolved", "unadmitted"}:
            status = "resolved"
        else:
            status = "compensation_pending"
        return {"status": status, "parent": own, "children": children}

    def observe(self, source: str, effect: str, tenant: str, principal: str) -> str:
        """Derive outcome from canonical evidence, never alter source history."""
        db = self.repo.compensation_snapshot(source, effect, tenant, principal)
        row = db["commands"].get(source)
        if not row or (row["tenant"], row["principal"]) != (tenant, principal):
            return "unavailable"
        return self._observe(db, source, effect, row)
