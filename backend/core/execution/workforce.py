"""COMPOSE-04 first connected workforce model, synthetic only.

Canonical commands retain lifecycle authority. Plans and bindings are additive
coordination records inside the same copy/commit repository.
"""

from __future__ import annotations

from copy import deepcopy
from collections import deque
from typing import Any

from .lifecycle import Admission, Grant, Lifecycle, Repository, fingerprint, identity

ROLES = frozenset(
    ("researcher", "analyst", "writer", "poster", "reviewer", "executor", "commander")
)
CAPACITY_ROLES = ROLES | {"developer"}
TERMINAL = frozenset(("succeeded", "failed", "cancelled"))


def validate_plan(tasks: list[dict], cap: int, max_tasks: int = 256) -> dict:
    """Validate complete graph before any write; linear topological traversal."""
    if (
        type(cap) is not int
        or cap < 0
        or not isinstance(tasks, list)
        or not 0 < len(tasks) <= max_tasks
    ):
        raise ValueError("Invalid cap or task count")
    nodes = {}
    for task in tasks:
        if not isinstance(task, dict) or set(task) not in (
            {"id", "role", "goal", "deps", "cap"},
            {"id", "role", "goal", "deps", "cap", "criteria"},
            {"id", "role", "goal", "deps", "cap", "artifact_contract"},
        ):
            raise ValueError("Invalid task schema")
        key, role, goal, deps, amount = (task[k] for k in ("id", "role", "goal", "deps", "cap"))
        if (
            not isinstance(key, str)
            or not key.strip()
            or key in nodes
            or not isinstance(role, str)
            or role not in ROLES
            or not isinstance(goal, str)
            or not goal.strip()
            or type(amount) is not int
            or amount < 0
            or not isinstance(deps, list)
            or any(not isinstance(d, str) for d in deps)
            or len(set(deps)) != len(deps)
        ):
            raise ValueError("Invalid task values")
        if "criteria" in task:
            c = task["criteria"]
            if (
                not isinstance(c, dict)
                or set(c) != {"category", "city", "quantity", "capability"}
                or not isinstance(c["category"], str)
                or not isinstance(c["city"], str)
                or type(c["quantity"]) is not int
                or c["quantity"] < 1
                or c["capability"] != "researcher"
                or role != "researcher"
            ):
                raise ValueError("invalid bounded task criteria")
        if "artifact_contract" in task:
            from .artifacts import KINDS

            if KINDS.get(role) != task["artifact_contract"] or not deps:
                raise ValueError("invalid downstream artifact contract")
        nodes[key] = deepcopy(task)
    typed = [n for n in nodes.values() if "artifact_contract" in n]
    if typed:
        research = {
            k
            for k, n in nodes.items()
            if n["role"] == "researcher" and "criteria" in n and not n["deps"]
        }
        roles = {n["role"]: n["id"] for n in typed}
        if (
            not research
            or len(typed) != 3
            or set(roles) != {"analyst", "writer", "reviewer"}
            or len(nodes) != len(research) + 3
            or set(nodes[roles["analyst"]]["deps"]) != research
            or nodes[roles["writer"]]["deps"] != [roles["analyst"]]
            or nodes[roles["reviewer"]]["deps"] != [roles["writer"]]
        ):
            raise ValueError("invalid verified report graph")
    if sum(t["cap"] for t in nodes.values()) > cap:
        raise ValueError("Child caps exceed parent")
    successors = {k: [] for k in nodes}
    degree = {}
    for key, task in nodes.items():
        degree[key] = len(task["deps"])
        for dep in task["deps"]:
            if dep not in nodes or dep == key:
                raise ValueError("Unknown or self dependency")
            successors[dep].append(key)
    queue = deque(k for k in nodes if degree[k] == 0)
    visited = 0
    while queue:
        key = queue.popleft()
        visited += 1
        for child in successors[key]:
            degree[child] -= 1
            if degree[child] == 0:
                queue.append(child)
    if visited != len(nodes):
        raise ValueError("Cycle")
    return nodes


class WorkforceRepository(Repository):
    """Additive mock state, not a separate execution repository."""

    def __init__(self) -> None:
        super().__init__()
        self._state.update(plans={}, bindings={})


class Workforce:
    """Coordinate admission; never write child terminal state."""

    def __init__(self, repo: WorkforceRepository) -> None:
        self.repo = repo
        self.admission = Admission(repo)

    @staticmethod
    def busy_workforces(db, tenant):
        return {
            r["intent"]["metadata"]["workforce_id"]
            for r in db["commands"].values()
            if r["tenant"] == tenant
            and r["state"] not in TERMINAL
            and "workforce_plan" in r["intent"]
            and r["intent"].get("metadata", {}).get("workforce_id")
        }

    @staticmethod
    def direct_role(intent):
        """Standalone typed work consumes one role. A child consumes the
        parent's existing reservation, never a second resource unit."""
        if "parent" in intent or "workforce_plan" in intent:
            return None
        payload = intent.get("effects", {}).get("work", {})
        if "criteria" in payload and payload["criteria"].get("capability") == "researcher":
            return "researcher"
        if (
            payload.get("specialized_contract") in ("numeric_summary", "financial_summary")
            and payload.get("role") == "analyst"
        ):
            return "analyst"
        if (
            payload.get("specialized_contract") == "arithmetic_candidate"
            and payload.get("role") == "developer"
        ):
            return "developer"
        return None

    @staticmethod
    def capacity_view(repo, db, tenant, principal, ids=()):
        """Count reserved role units on active authoritative plans, not agents
        listed in the catalog or financial reserves. Terminal parents release."""
        from collections import Counter

        read = getattr(repo, "workforce_capacity", None)
        inventory = read(tenant, principal, ids) if read else None
        if inventory is None:
            return None
        occupied = Counter()
        for parent, plan in db["plans"].items():
            row = db["commands"].get(parent)
            if row and row["tenant"] == tenant and row["state"] not in TERMINAL:
                occupied.update(n["role"] for n in plan["nodes"].values())
        for row in db["commands"].values():
            if row["tenant"] == tenant and row["state"] not in TERMINAL:
                role = Workforce.direct_role(row["intent"])
                if role:
                    occupied[role] += 1
        caps = inventory["caps"]
        return {
            "caps": caps,
            "roles": inventory["roles"],
            "free": {
                r: max(0, caps.get(r, 0) - occupied.get(r, 0)) for r in sorted(CAPACITY_ROLES)
            },
        }

    @staticmethod
    def fits_roles(roles, free):
        return bool(roles) and all(
            type(v) is int and 0 < v <= free.get(r, 0) for r, v in roles.items()
        )

    def allows_plan(self, db, tenant, principal, intent, nodes):
        from collections import Counter

        wf = intent.get("metadata", {}).get("workforce_id")
        view = self.capacity_view(self.repo, db, tenant, principal, [wf] if wf else [])
        if view is None:
            return True
        roles = dict(Counter(n["role"] for n in nodes.values()))
        return (not wf or view["roles"].get(wf) == roles) and self.fits_roles(roles, view["free"])

    @staticmethod
    def parent_intent(tasks: list[dict], cap: int, deadline: int, *, paper=False) -> dict:
        nodes = validate_plan(tasks, cap)
        intent = {
            "paid": False,
            "deadline": deadline,
            "effects": {},
            "workforce_plan": fingerprint(nodes),
            "cap": cap,
        }
        if paper:
            intent["paper_quote"] = {"book": "paper:USD", "max_cost_cents": cap}
        return intent

    @staticmethod
    def valid_native_plan(intent, nodes):
        if intent.get("execution") != "ile_verified_plan":
            return True
        return (
            not intent.get("effects")
            and intent.get("metadata", {}).get("entry") == "workforce"
            and 1 <= len(nodes) <= 11
            and all(
                ("criteria" in node and 1 <= node["criteria"]["quantity"] <= 10)
                or "artifact_contract" in node
                for node in nodes.values()
            )
        )

    def attach(
        self,
        parent: str,
        tenant: str,
        principal: str,
        tasks: list[dict],
        cap: int,
        *,
        fault: bool = False,
    ) -> bool:
        nodes = validate_plan(tasks, cap)

        def stage(db: dict) -> bool | None:
            row = db["commands"].get(parent)
            if not row or (row["tenant"], row["principal"]) != (tenant, principal):
                return None
            if (
                row["intent"].get("workforce_plan") != fingerprint(nodes)
                or row["intent"].get("cap") != cap
                or not self.valid_native_plan(row["intent"], nodes)
            ):
                return None
            plan = {
                "nodes": nodes,
                "cap": cap,
                "tenant": tenant,
                "principal": principal,
            }
            if parent in db["plans"]:
                return True if db["plans"][parent] == plan else None
            if not self.allows_plan(db, tenant, principal, row["intent"], nodes):
                return None
            if row["state"] != "queued" or row["cancel"]:
                return None
            db["plans"][parent] = plan
            return True

        return bool(self.repo.transact(stage, fault, scope=("workforce", tenant, parent)))

    def stage_plan(self, db, tenant, principal, token, intent, grant, tasks, cap):
        """Same admission and plan transaction, usable by the canonical scheduler."""
        nodes = validate_plan(tasks, cap)
        if (
            intent.get("workforce_plan") != fingerprint(nodes)
            or intent.get("cap") != cap
            or not self.valid_native_plan(intent, nodes)
        ):
            return None
        key = self.admission.stage(db, tenant, principal, token, intent, grant)
        if key is None:
            return None
        plan = {"nodes": nodes, "cap": cap, "tenant": tenant, "principal": principal}
        if key in db["plans"]:
            return key if db["plans"][key] == plan else None
        if not self.allows_plan(db, tenant, principal, intent, nodes):
            return None
        db["plans"][key] = plan
        return key

    def admit_plan(self, tenant, principal, token, intent, grant, tasks, cap):
        """Commit parent command, liability and immutable plan together."""
        return self.repo.transact(
            lambda db: self.stage_plan(db, tenant, principal, token, intent, grant, tasks, cap),
            scope=("workforce", tenant),
        )

    @staticmethod
    def accepted(row: dict | None, key: str) -> bool:
        return bool(
            row
            and row["state"] == "succeeded"
            and row["acceptance"]
            and row["terminal_receipt"] == fingerprint([key, row["acceptance"]])
        )

    def _intent(self, db: dict, parent: str, task: str) -> dict | None:
        plan = db["plans"].get(parent)
        row = db["commands"].get(parent)
        if not plan or not row or row["cancel"] or row["state"] != "executing":
            return None
        if (
            min(row["expires"], row["intent"]["deadline"]) <= self.repo.now
            or row["lease"] <= self.repo.lease_now
        ):
            return None
        node = plan["nodes"].get(task)
        if not node:
            return None
        evidence = {}
        for dep in node["deps"]:
            child = db["bindings"].get(identity(parent, dep))
            predecessor = db["commands"].get(child)
            if not child or not self.accepted(predecessor, child):
                return None
            if "artifact_contract" in node:
                from .artifacts import proof_binding

                verified = proof_binding(
                    db, child, self.repo.proof_reader, row["tenant"], row["principal"]
                )
                if verified is None:
                    return None
                evidence[dep] = verified[0]
            else:
                evidence[dep] = {
                    "command": child,
                    "receipt": predecessor["terminal_receipt"],
                }
        intent = {
            "paid": False,
            "deadline": min(row["intent"]["deadline"], row["expires"]),
            "effects": {
                "work": {
                    "goal": node["goal"],
                    "role": node["role"],
                    "predecessors": evidence,
                }
            },
            "parent": parent,
            "task": task,
            "role": node["role"],
            "goal": node["goal"],
            "cap": node["cap"],
            "predecessors": evidence,
        }
        if "criteria" in node:
            intent["effects"]["work"]["criteria"] = deepcopy(node["criteria"])
            intent["effects"]["work"]["effect_kind"] = "fixture_read_only"
        if "artifact_contract" in node:
            intent["effects"]["work"]["artifact_contract"] = node["artifact_contract"]
            intent["effects"]["work"]["effect_kind"] = "fixture_read_only"
        if row["intent"].get("execution") == "ile_verified_plan":
            if "criteria" in node:
                intent["effects"]["work"]["execution"] = "ile_read_only"
            elif "artifact_contract" in node:
                intent["effects"]["work"]["execution"] = "native_contract"
            else:
                return None
        if row["intent"].get("source_mode"):
            intent["effects"]["work"]["source_mode"] = row["intent"]["source_mode"]
            intent["effects"]["work"]["effect_kind"] = "public_source_read"
        if "paper_quote" in row["intent"]:
            intent["paper_parent"] = parent
        return intent

    def proposal(self, parent: str, task: str) -> dict | None:
        """Return a proposal for existing governance, not an authorization."""
        return self._intent(self.repo.coordination_snapshot(parent), parent, task)

    def dispatch(
        self,
        parent: str,
        task: str,
        tenant: str,
        principal: str,
        grant: Grant,
        *,
        fault: bool = False,
        lost_ack: bool = False,
    ) -> str | None:
        def stage(db: dict) -> str | None:
            plan = db["plans"].get(parent)
            if not plan or (plan["tenant"], plan["principal"]) != (tenant, principal):
                return None
            binding = identity(parent, task)
            old = db["bindings"].get(binding)
            if old:
                row = db["commands"][old]
                return (
                    old
                    if (grant.tenant, grant.principal, grant.intent_digest)
                    == (tenant, principal, row["intent_digest"])
                    and grant.expires > self.repo.now
                    else None
                )
            intent = self._intent(db, parent, task)
            if intent is None or grant.expires > db["commands"][parent]["expires"]:
                return None
            token = identity("workforce-child", parent, task)
            # An existing direct admission in this namespace cannot be adopted.
            if identity(tenant, principal, token) in db["keys"]:
                return None
            child = self.admission.stage(
                db, tenant, principal, token, intent, grant, coordination=True
            )
            if child is not None:
                db["bindings"][binding] = child
            return child

        result = self.repo.transact(
            stage, fault, scope=("workforce", tenant, parent, principal, task)
        )
        return None if lost_ack else result

    def cancellation(
        self,
        parent: str,
        tenant: str,
        principal: str,
        request: str,
        *,
        fault: bool = False,
    ) -> bool:
        """Delegate all mutations to the canonical lifecycle transaction."""
        plan = self.repo.coordination_snapshot(parent)["plans"].get(parent)
        if not plan or (plan["tenant"], plan["principal"]) != (tenant, principal):
            return False
        return Lifecycle(self.repo).cancel(parent, tenant, principal, request, fault=fault)

    def project(self, parent: str, tenant: str, principal: str) -> dict | None:
        db = self.repo.coordination_snapshot(parent)
        plan = db["plans"].get(parent)
        if not plan or (plan["tenant"], plan["principal"]) != (tenant, principal):
            return None
        children = {}
        for task in plan["nodes"]:
            key = db["bindings"].get(identity(parent, task))
            row = db["commands"].get(key)
            children[task] = {
                "command": key,
                "state": row["state"] if row else "unadmitted",
                "accepted": self.accepted(row, key),
            }
        return {
            "parent": parent,
            "state": db["commands"][parent]["state"],
            "children": children,
            "all_accepted": all(c["accepted"] for c in children.values()),
        }

    def finish(
        self, parent: str, tenant: str, principal: str, worker: str, generation: int
    ) -> bool:
        """Derive aggregate artifact from accepted children, then use lifecycle."""
        view = self.project(parent, tenant, principal)
        if not view or not view["all_accepted"]:
            return False
        db = self.repo.coordination_snapshot(parent)
        evidence = {
            task: db["commands"][child["command"]]["terminal_receipt"]
            for task, child in view["children"].items()
        }
        return Lifecycle(self.repo).finish(parent, worker, generation, fingerprint(evidence), True)
