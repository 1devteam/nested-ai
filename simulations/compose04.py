"""COMPOSE-04 first connected workforce model, synthetic only.

Canonical commands retain lifecycle authority. Plans and bindings are additive
coordination records inside the same copy/commit repository.
"""
from __future__ import annotations

from copy import deepcopy
from collections import deque
from typing import Any

from compose03 import Admission, Grant, Lifecycle, Repository, fingerprint, identity

ROLES = frozenset(("researcher", "analyst", "writer", "poster", "reviewer", "executor", "commander"))
TERMINAL = frozenset(("succeeded", "failed", "cancelled"))


def validate_plan(tasks: list[dict], cap: int, max_tasks: int = 256) -> dict:
    """Validate complete graph before any write; linear topological traversal."""
    if type(cap) is not int or cap < 0 or not isinstance(tasks, list) or not 0 < len(tasks) <= max_tasks:
        raise ValueError("Invalid cap or task count")
    nodes = {}
    for task in tasks:
        if not isinstance(task, dict) or set(task) != {"id", "role", "goal", "deps", "cap"}:
            raise ValueError("Invalid task schema")
        key, role, goal, deps, amount = (task[k] for k in ("id", "role", "goal", "deps", "cap"))
        if (not isinstance(key, str) or not key.strip() or key in nodes
                or not isinstance(role, str) or role not in ROLES
                or not isinstance(goal, str) or not goal.strip()
                or type(amount) is not int or amount < 0
                or not isinstance(deps, list) or any(not isinstance(d, str) for d in deps)
                or len(set(deps)) != len(deps)):
            raise ValueError("Invalid task values")
        nodes[key] = deepcopy(task)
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
    def parent_intent(tasks: list[dict], cap: int, deadline: int) -> dict:
        nodes = validate_plan(tasks, cap)
        return {"paid": False, "deadline": deadline, "effects": {},
                "workforce_plan": fingerprint(nodes), "cap": cap}

    def attach(self, parent: str, tenant: str, principal: str,
               tasks: list[dict], cap: int, *, fault: bool = False) -> bool:
        nodes = validate_plan(tasks, cap)
        def stage(db: dict) -> bool | None:
            row = db["commands"].get(parent)
            if not row or (row["tenant"], row["principal"]) != (tenant, principal):
                return None
            if (row["intent"].get("workforce_plan") != fingerprint(nodes)
                    or row["intent"].get("cap") != cap):
                return None
            plan = {"nodes": nodes, "cap": cap, "tenant": tenant, "principal": principal}
            if parent in db["plans"]:
                return True if db["plans"][parent] == plan else None
            if row["state"] != "queued" or row["cancel"]:
                return None
            db["plans"][parent] = plan
            return True
        return bool(self.repo.transact(stage, fault, scope=("workforce", tenant, parent)))

    @staticmethod
    def accepted(row: dict | None, key: str) -> bool:
        return bool(row and row["state"] == "succeeded" and row["acceptance"]
                    and row["terminal_receipt"] == fingerprint([key, row["acceptance"]]))

    def _intent(self, db: dict, parent: str, task: str) -> dict | None:
        plan = db["plans"].get(parent)
        row = db["commands"].get(parent)
        if not plan or not row or row["cancel"] or row["state"] != "executing":
            return None
        if min(row["expires"], row["intent"]["deadline"], row["lease"]) <= self.repo.now:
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
            evidence[dep] = {"command": child, "receipt": predecessor["terminal_receipt"]}
        return {"paid": False, "deadline": min(row["intent"]["deadline"], row["expires"]),
                "effects": {}, "parent": parent, "task": task, "role": node["role"],
                "goal": node["goal"], "cap": node["cap"], "predecessors": evidence}

    def proposal(self, parent: str, task: str) -> dict | None:
        """Return a proposal for existing governance, not an authorization."""
        return self._intent(self.repo.snapshot(), parent, task)

    def dispatch(self, parent: str, task: str, tenant: str, principal: str,
                 grant: Grant, *, fault: bool = False, lost_ack: bool = False) -> str | None:
        def stage(db: dict) -> str | None:
            plan = db["plans"].get(parent)
            if not plan or (plan["tenant"], plan["principal"]) != (tenant, principal):
                return None
            binding = identity(parent, task)
            old = db["bindings"].get(binding)
            if old:
                row = db["commands"][old]
                return old if (grant.tenant, grant.principal, grant.intent_digest) == (
                    tenant, principal, row["intent_digest"]) and grant.expires > self.repo.now else None
            intent = self._intent(db, parent, task)
            if intent is None or grant.expires > db["commands"][parent]["expires"]:
                return None
            token = identity("workforce-child", parent, task)
            # An existing direct admission in this namespace cannot be adopted.
            if identity(tenant, principal, token) in db["keys"]:
                return None
            child = self.admission.stage(db, tenant, principal, token, intent, grant)
            if child is not None:
                db["bindings"][binding] = child
            return child
        result = self.repo.transact(stage, fault, scope=("workforce", tenant, parent))
        return None if lost_ack else result

    def cancellation(self, parent: str, tenant: str, principal: str, request: str) -> bool:
        """Retryable propagation through canonical lifecycle, not a false stop."""
        db = self.repo.snapshot()
        plan = db["plans"].get(parent)
        if not plan or (plan["tenant"], plan["principal"]) != (tenant, principal):
            return False
        life = Lifecycle(self.repo)
        if not life.cancel(parent, tenant, principal, request):
            return False
        # Read bindings after the parent cancellation commits. Admission and
        # cancellation share the parent lock in the relational adapter.
        db = self.repo.snapshot()
        ok = True
        for task in plan["nodes"]:
            child = db["bindings"].get(identity(parent, task))
            if child and db["commands"][child]["state"] not in TERMINAL:
                ok = life.cancel(child, tenant, principal, identity(request, task)) and ok
        return ok

    def project(self, parent: str, tenant: str, principal: str) -> dict | None:
        db = self.repo.snapshot()
        plan = db["plans"].get(parent)
        if not plan or (plan["tenant"], plan["principal"]) != (tenant, principal):
            return None
        children = {}
        for task in plan["nodes"]:
            key = db["bindings"].get(identity(parent, task))
            row = db["commands"].get(key)
            children[task] = {"command": key, "state": row["state"] if row else "unadmitted",
                              "accepted": self.accepted(row, key)}
        return {"parent": parent, "state": db["commands"][parent]["state"],
                "children": children, "all_accepted": all(c["accepted"] for c in children.values())}

    def finish(self, parent: str, tenant: str, principal: str,
               worker: str, generation: int) -> bool:
        """Derive aggregate artifact from accepted children, then use lifecycle."""
        view = self.project(parent, tenant, principal)
        if not view or not view["all_accepted"]:
            return False
        db = self.repo.snapshot()
        evidence = {task: db["commands"][child["command"]]["terminal_receipt"]
                    for task, child in view["children"].items()}
        return Lifecycle(self.repo).finish(parent, worker, generation,
                                           fingerprint(evidence), True)
