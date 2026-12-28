"""Bounded evidence-report artifact contract for the existing workforce owner.

No new lifecycle or publication authority. Content is derived from independently
read immutable accepted predecessors; generated insights cannot establish facts.
"""

from .identity import fingerprint, identity

CONTRACT = "verified_report"
KINDS = {"analyst": "analysis", "writer": "draft", "reviewer": "review"}
FIELDS = ("id", "name", "category", "city", "evidence")


def proof_binding(db, key, reader, tenant, principal, *, depth=0):
    from backend.core.execution.readback import readback

    reader = readback(reader)
    if depth > 8:
        return None
    row = db["commands"].get(key)
    if (
        not row
        or (row["tenant"], row["principal"]) != (tenant, principal)
        or row["state"] != "succeeded"
        or not row["acceptance"]
        or row["terminal_receipt"] != fingerprint([key, row["acceptance"]])
    ):
        return None
    matches = [
        (rid, r)
        for rid, r in db["receipts"].items()
        if r["command"] == key and r["effect"] == "work" and r["outcome"] == "SUCCESS"
    ]
    if len(matches) != 1:
        return None
    rid, r = matches[0]
    proof = db["proofs"].get(rid)
    if not proof:
        return None
    p = reader.read(tenant, proof["provider_id"])
    artifact = reader.artifact(tenant, proof["provider_id"])
    if (
        not p
        or p.command != key
        or p.principal != principal
        or p.effect != "work"
        or p.digest != r["digest"]
        or p.payload_digest != fingerprint(row["intent"]["effects"]["work"])
        or fingerprint(artifact) != p.artifact
        or row["acceptance"] != fingerprint({"work": p.artifact})
    ):
        return None
    from .acceptance import evaluate_work

    if not evaluate_work(
        row["intent"], "work", artifact, reader, tenant, db=db, principal=principal, depth=depth + 1
    ):
        return None
    return {
        "command": key,
        "receipt": row["terminal_receipt"],
        "provider_id": p.provider_id,
        "artifact_digest": p.artifact,
    }, artifact


def load_inputs(db, intent, reader, tenant, principal, *, depth=0):
    from backend.core.execution.readback import readback

    reader = readback(reader)
    parent = intent.get("parent")
    payload = intent["effects"]["work"]
    links = payload.get("predecessors", {})
    if not parent or not links or links != intent.get("predecessors"):
        return None
    plan = db.get("plans", {}).get(parent)
    node = plan["nodes"].get(intent.get("task")) if plan else None
    if (
        not node
        or (plan["tenant"], plan["principal"]) != (tenant, principal)
        or set(links) != set(node["deps"])
        or node.get("artifact_contract") != payload.get("artifact_contract")
    ):
        return None
    items = []
    for task, link in sorted(links.items()):
        key = db.get("bindings", {}).get(identity(parent, task))
        child = db["commands"].get(key)
        if (
            not child
            or child["intent"].get("parent") != parent
            or child["intent"].get("task") != task
        ):
            return None
        result = proof_binding(db, key, reader, tenant, principal, depth=depth)
        if not result or link != result[0]:
            return None
        items.append(
            {
                "task": task,
                "binding": link,
                "artifact": result[1],
                "goal": child["intent"]["goal"],
                "role": child["intent"]["role"],
            }
        )
    return items


def analysis_groups(items, reader, tenant):
    groups = []
    seen = set()
    if not items or any(x["role"] != "researcher" for x in items):
        return None
    for item in items:
        a = item["artifact"]
        rows = []
        for rid in a["ids"]:
            r = reader.record(tenant, rid)
            if not r or rid in seen or not all(isinstance(r.get(k), str) for k in FIELDS):
                return None
            seen.add(rid)
            rows.append({k: r[k] for k in FIELDS})
        if not rows:
            return None
        group = {
            "task": item["task"],
            "goal": item["goal"],
            "source": item["binding"],
            "records": rows,
        }
        if a.get("source_mode"):
            group.update(
                source_mode=a["source_mode"],
                source_assertions=a["source_assertions"],
                source_observed_at=a["source_observed_at"],
            )
        groups.append(group)
    return groups


def report_text(groups):
    public = any(g.get("source_mode") for g in groups)
    lines = [
        (
            "Verified public-source research report (paper execution)"
            if public
            else "Verified fixture research report"
        ),
        "No contact or publication authorized.",
    ]
    if public:
        lines.append(
            "City of Austin issued permit listings; company/locality and work attribution "
            "only, not license status or quality."
        )
    for group in groups:
        rows = group["records"]
        lines.append(f"{len(rows)} records: {rows[0]['category']} in {rows[0]['city']}")
        lines.extend(f"{r['name']} | {r['id']} | reference: {r['evidence']}" for r in rows)
        if group.get("source_mode"):
            lines.append("Source observed at " + group["source_observed_at"] + ".")
            lines.extend(
                f"Permit {a['permit_number']} issued {a['issue_date']}; {a['basis']}."
                for a in group["source_assertions"]
            )
    return "\n".join(lines)


def expected(payload, items, reader, tenant):
    kind = payload.get("artifact_contract")
    links = payload["predecessors"]
    if kind == "analysis":
        groups = analysis_groups(items, reader, tenant)
        if not groups:
            return None
        return {
            "ok": True,
            "kind": "analysis",
            "predecessors": links,
            "groups": groups,
            "no_contact": True,
        }
    if len(items) != 1:
        return None
    prior = items[0]["artifact"]
    if kind == "draft" and items[0]["role"] == "analyst" and prior.get("kind") == "analysis":
        return {
            "ok": True,
            "kind": "draft",
            "predecessors": links,
            "groups": prior["groups"],
            "text": report_text(prior["groups"]),
            "no_contact": True,
            "published": False,
        }
    if kind == "review" and items[0]["role"] == "writer" and prior.get("kind") == "draft":
        if prior["text"] != report_text(prior["groups"]) or prior.get("published") is not False:
            return None
        return {
            "ok": True,
            "kind": "review",
            "predecessors": links,
            "report_digest": fingerprint(prior),
            "text": prior["text"],
            "groups": prior["groups"],
            "no_contact": True,
            "published": False,
        }
    return None


def reviewed_report(db, parent, reader, tenant, principal):
    """One readback for the completed report and its entire canonical family."""
    from backend.core.execution.readback import readback

    reader = readback(reader)
    row = db["commands"].get(parent)
    plan = db.get("plans", {}).get(parent)
    if (
        not row
        or not plan
        or (row["tenant"], row["principal"]) != (tenant, principal)
        or (plan["tenant"], plan["principal"]) != (tenant, principal)
        or row["state"] != "succeeded"
        or row["intent"].get("metadata", {}).get("deliverable") != CONTRACT
        or row["intent"].get("workforce_plan") != fingerprint(plan["nodes"])
        or row["terminal_receipt"] != fingerprint([parent, row["acceptance"]])
    ):
        return None
    receipts = {}
    review = None
    for task, node in plan["nodes"].items():
        key = db["bindings"].get(identity(parent, task))
        child = db["commands"].get(key)
        if (
            not child
            or child["intent"].get("parent") != parent
            or child["intent"].get("task") != task
        ):
            return None
        result = proof_binding(db, key, reader, tenant, principal)
        if not result:
            return None
        receipts[task] = result[0]["receipt"]
        if node.get("artifact_contract") == "review":
            if review is not None:
                return None
            review = result
    return review if review and row["acceptance"] == fingerprint(receipts) else None


# Specialized direct work extends the same artifact/receipt semantics, never an
# independent executor. These intentionally narrow contracts are fixture-safe.
def direct_contract(role, task):
    import re

    if not isinstance(task, dict):
        return None
    if role == "analyst":
        data = task.get("data")
        if (
            set(task) - {"data", "analysis_type"}
            or task.get("analysis_type", "descriptive") != "descriptive"
            or not isinstance(data, dict)
            or not 0 < len(data) <= 50
            or any(
                not isinstance(k, str)
                or not 0 < len(k) <= 80
                or type(v) is not int
                or abs(v) > 10**9
                for k, v in data.items()
            )
        ):
            return None
        return {
            "role": role,
            "operation": "fixture_analysis",
            "specialized_contract": "numeric_summary",
            "data": data,
            "goal": "Compute descriptive statistics on supplied bounded numeric data.",
        }
    if role == "developer":
        spec = task.get("specification")
        if (
            set(task) - {"task_type", "specification"}
            or task.get("task_type", "generate") != "generate"
            or not isinstance(spec, str)
            or len(spec) > 100
        ):
            return None
        m = re.fullmatch(r"function ([a-z][a-z0-9_]{0,29})\(a,b\) = a ([+*\-]) b", spec)
        import keyword

        if not m or keyword.iskeyword(m[1]):
            return None
        return {
            "role": role,
            "operation": "fixture_code_candidate",
            "specialized_contract": "arithmetic_candidate",
            "function": m[1],
            "operator": m[2],
            "goal": spec,
        }
    return None


def model_free_contract(payload, *, parent=None):
    if payload.get("execution") != "native_contract":
        return False
    kind = payload.get("specialized_contract")
    if kind:
        if parent:
            return False
        candidate = {k: v for k, v in payload.items() if k != "execution"}
        if kind == "numeric_summary":
            return candidate == direct_contract(
                "analyst", {"data": payload.get("data"), "analysis_type": "descriptive"}
            )
        if kind == "arithmetic_candidate":
            return candidate == direct_contract("developer", {"specification": payload.get("goal")})
        if kind == "financial_summary":
            return (
                set(candidate)
                == {
                    "role",
                    "operation",
                    "specialized_contract",
                    "book",
                    "goal",
                    "journal_refs",
                    "data",
                }
                and (payload["role"], payload["operation"], payload["book"], payload["goal"])
                == (
                    "analyst",
                    "fixture_financial_analysis",
                    "paper:USD",
                    "Summarize independently bound simulated enterprise financial facts.",
                )
                and isinstance(payload["journal_refs"], list)
                and 0 < len(payload["journal_refs"]) <= 2048
                and all(
                    isinstance(ref, dict)
                    and set(ref) == {"id", "digest"}
                    and all(isinstance(v, str) for v in ref.values())
                    for ref in payload["journal_refs"]
                )
                and isinstance(payload["data"], dict)
                and set(payload["data"])
                == {
                    "earned_cents",
                    "expense_cents",
                    "net_contribution_cents",
                    "unearned_cents",
                    "cash_cents",
                }
                and all(type(v) is int for v in payload["data"].values())
            )
        return False
    from .contracts import read_only_effect

    return (
        bool(parent)
        and read_only_effect(payload)
        and KINDS.get(payload.get("role")) == payload.get("artifact_contract")
        and payload.get("artifact_contract") in KINDS.values()
        and bool(payload.get("predecessors"))
        and not any(x in payload for x in ("criteria", "operation", "campaign_contract"))
    )


def numeric_artifact(payload, calcs=None):
    data = payload["data"]
    v = list(data.values())
    expected = {"mean": sum(v) / len(v), "min": min(v), "max": max(v), "count": len(v)}
    return {
        "ok": True,
        "kind": "numeric_summary",
        "input_digest": fingerprint(data),
        "calculations": expected if calcs is None else calcs,
    }


def code_artifact(payload, code):
    # No eval, compile, exec, subprocess or imports from generated code. Inspect
    # one function, evaluate only the declared arithmetic using trusted Python.
    import ast
    import operator

    if not isinstance(code, str) or not 0 < len(code) <= 1024:
        return None
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return None
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
        return None
    f = tree.body[0]
    a = f.args
    if (
        f.name != payload["function"]
        or f.decorator_list
        or f.returns
        or f.type_comment
        or getattr(f, "type_params", [])
        or a.posonlyargs
        or a.vararg
        or a.kwonlyargs
        or a.kwarg
        or a.defaults
        or any(x.annotation for x in a.args)
        or [x.arg for x in a.args] != ["a", "b"]
        or len(f.body) != 1
        or not isinstance(f.body[0], ast.Return)
    ):
        return None
    value = f.body[0].value
    operators = {
        "+": (ast.Add, operator.add),
        "-": (ast.Sub, operator.sub),
        "*": (ast.Mult, operator.mul),
    }
    kind, op = operators[payload["operator"]]
    if (
        not isinstance(value, ast.BinOp)
        or not isinstance(value.op, kind)
        or not all(
            isinstance(x, ast.Name) and x.id == name
            for x, name in ((value.left, "a"), (value.right, "b"))
        )
    ):
        return None
    cases = [{"args": [a, b], "result": op(a, b)} for a, b in ((-3, 2), (0, 0), (7, -4), (12, 5))]
    return {
        "ok": True,
        "kind": "arithmetic_candidate",
        "code": code,
        "cases": cases,
        "execution": "static-restricted-arithmetic-validation",
        "host_code_executed": False,
    }


def finance_payload(db, tenant):
    """Build an immutable as-of statement from the single canonical paper book.
    Admission checks complete current inventory; acceptance rechecks each bound
    immutable journal, so later entries do not rewrite an earlier statement.
    """
    refs = [
        {"id": k, "digest": fingerprint(v)}
        for k, v in sorted(db["journals"].items())
        if v["tenant"] == tenant
    ]
    if not refs or len(refs) > 2048:
        return None
    data = finance_values(db, tenant, refs)
    if data is None:
        return None
    return {
        "role": "analyst",
        "operation": "fixture_financial_analysis",
        "specialized_contract": "financial_summary",
        "book": "paper:USD",
        "goal": "Summarize independently bound simulated enterprise financial facts.",
        "journal_refs": refs,
        "data": data,
    }


def finance_values(db, tenant, refs):
    if (
        not isinstance(refs, list)
        or not 0 < len(refs) <= 2048
        or len({r["id"] for r in refs}) != len(refs)
    ):
        return None
    rows = []
    for r in refs:
        journal = db["journals"].get(r["id"])
        if (
            not journal
            or journal["tenant"] != tenant
            or journal["book"] != "paper:USD"
            or fingerprint(journal) != r["digest"]
        ):
            return None
        rows.append(journal["postings"])
    earned = -sum(x.get("revenue", 0) for x in rows)
    expense = sum(x.get("expense", 0) for x in rows)
    return {
        "earned_cents": earned,
        "expense_cents": expense,
        "net_contribution_cents": earned - expense,
        "unearned_cents": -sum(x.get("unearned", 0) for x in rows),
        "cash_cents": sum(x.get("cash", 0) for x in rows),
    }


def finance_artifact(payload, calcs=None):
    base = numeric_artifact(payload, calcs)
    return {
        **base,
        "kind": "financial_summary",
        "book": "paper:USD",
        "real_income_verified": False,
        "as_of_journal_count": len(payload["journal_refs"]),
        "journal_digest": fingerprint(payload["journal_refs"]),
        "metrics": payload["data"],
    }
