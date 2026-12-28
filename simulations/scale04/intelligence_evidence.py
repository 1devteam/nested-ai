"""Read-only TGSE causal/evidence adapter. Never a runtime authority.

The adapter validates recorded artifacts; it does not infer semantic truth or
grant execution. PostgreSQL writes occur only in the existing fixture scenario.
"""

from __future__ import annotations

import argparse
import ast
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess


class EvidenceError(ValueError):
    pass


def require(condition, detail):
    if not condition:
        raise EvidenceError(detail)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def write(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def cash(records):
    return sum(r["body"]["postings"].get("cash", 0) for r in records if r["bucket"] == "journals")


def checkpoint(world, label, tenant):
    """Observe exact fixture SQL state and evidence in one read-only snapshot."""
    import psycopg2

    con = psycopg2.connect(world.services.postgres(world.database))
    con.set_session(isolation_level="REPEATABLE READ", readonly=True)
    try:
        with con, con.cursor() as cur:
            cur.execute(
                "SELECT bucket,id,body FROM execution_records WHERE tenant=%s ORDER BY bucket,id",
                (tenant,),
            )
            state = [{"bucket": b, "id": i, "body": v} for b, i, v in cur.fetchall()]
            cur.execute(
                "SELECT payload FROM ile_observation_records WHERE tenant_id=%s ORDER BY id",
                (tenant,),
            )
            obs = [row[0] for row in cur.fetchall()]
            cur.execute(
                "SELECT identity FROM ile_observation_withdrawals WHERE tenant_id=%s ORDER BY id",
                (tenant,),
            )
            withdrawn = [row[0] for row in cur.fetchall()]
            cur.execute("SELECT settings->'fixture_governance' FROM tenants WHERE id=%s", (tenant,))
            config = cur.fetchone()[0]
            authority = {}
            # In the explicitly disposable fixture only. No users/credentials.
            for t in ("governance_assets", "governance_policies", "governance_approvals"):
                cur.execute(
                    f"SELECT to_jsonb(x) FROM {t} x WHERE tenant_id=%s ORDER BY id", (tenant,)
                )
                authority[t] = [r[0] for r in cur.fetchall()]
    finally:
        con.close()
    out = {
        "tenant": tenant,
        "state": state,
        "ledger": {"observations": obs, "withdrawn": withdrawn},
        "authority": {"fixture_governance": config, **authority},
        "cash_cents": cash(state),
    }
    out["digests"] = {k: digest(out[k]) for k in ("state", "ledger", "authority")}
    write(world.path / ("checkpoint-" + label + ".json"), out)
    return out


def validate_checkpoint(cp):
    for k in ("state", "ledger", "authority"):
        require(cp["digests"][k] == digest(cp[k]), "checkpoint digest mismatch: " + k)
    require(cash(cp["state"]) == cp["cash_cents"], "checkpoint cash mismatch")
    validate_ledger(cp["ledger"])
    return cp


def validate_ledger(ledger):
    known = {}
    for row in ledger["observations"]:
        i = row["identity"]
        require(i not in known, "duplicate observation " + i)
        require(
            all(x in known for x in row["dependencies"] + row["contradictions"]),
            "unknown or forward observation reference " + i,
        )
        known[i] = row
    wd = ledger["withdrawn"]
    require(len(set(wd)) == len(wd) and set(wd) <= set(known), "invalid withdrawal inventory")
    return known


def verify_intervention(before, after, expected_withdrawals):
    before, after = validate_checkpoint(before), validate_checkpoint(after)
    require(before["tenant"] == after["tenant"], "intervention crossed tenant")
    require(before["state"] == after["state"], "canonical state changed during intervention")
    require(before["authority"] == after["authority"], "authority changed during intervention")
    require(
        before["ledger"]["observations"] == after["ledger"]["observations"],
        "observations rewritten or added during intervention",
    )
    require(
        after["ledger"]["withdrawn"] == before["ledger"]["withdrawn"] + expected_withdrawals,
        "unexpected withdrawal delta",
    )
    return {
        "only_declared_intervention": True,
        "before": before["digests"],
        "after": after["digests"],
        "withdrawals": expected_withdrawals,
    }


def creation(receipt, url, ident, tenant, principal):
    matches = [
        h
        for h in receipt["http"]
        if h.get("url") == url
        and h.get("method") == "POST"
        and h.get("status") == 201
        and isinstance(h.get("response"), dict)
        and h["response"].get("id") == ident
    ]
    require(len(matches) == 1, "unverified created identity " + ident)
    h = matches[0]
    require(
        h["principal"] == principal and h["response"].get("tenant_id") == tenant,
        "created identity scope mismatch",
    )
    return h


def compare_terms(warm, cold, wr, cr):
    """Only lead/workforce identifiers may differ and both must resolve."""
    left = {x["identity"]: x for x in warm}
    right = {x["identity"]: x for x in cold}
    require(
        len(left) == len(warm) and len(right) == len(cold) and set(left) == set(right),
        "offer inventory differs",
    )
    mapping = []
    for i, a in sorted(left.items()):
        b = right[i]
        require(
            {k: v for k, v in a.items() if k not in ("lead_id", "workforce_id")}
            == {k: v for k, v in b.items() if k not in ("lead_id", "workforce_id")},
            "business term mismatch " + i,
        )
        for k, url, fields in (
            ("lead_id", "/api/v1/revenue/leads", ("company_name", "source", "status")),
            ("workforce_id", "/api/v1/workforces", ("roles", "pipeline_type", "is_active")),
        ):
            x = creation(wr, url, a[k], a["tenant"], a["principal"])
            y = creation(cr, url, b[k], b["tenant"], b["principal"])
            require(
                x.get("body") == y.get("body")
                and all(x["response"].get(f) == y["response"].get(f) for f in fields),
                "different created resource " + i + ":" + k,
            )
            mapping.append(
                {
                    "offer": i,
                    "field": k,
                    "warm": a[k],
                    "ablated": b[k],
                    "verified_by": "scoped actual creation response",
                }
            )
    require(
        len({(r["field"], r["warm"]) for r in mapping}) == len(mapping), "nonunique warm identities"
    )
    require(
        len({(r["field"], r["ablated"]) for r in mapping}) == len(mapping),
        "nonunique ablated identities",
    )
    return mapping


def proof_signature(binding, checkpoint):
    known = validate_ledger(checkpoint["ledger"])
    output = {}
    for name, proof in (("base", binding), ("required", binding["required_proof"])):
        ids = proof["dependencies"]
        require(
            bool(ids)
            and all(i in known and i not in checkpoint["ledger"]["withdrawn"] for i in ids),
            "prior proof missing or withdrawn",
        )
        # Exact semantic dimensions; raw event IDs and contexts remain archived.
        fields = ("subject", "relationship", "object", "kind", "polarity", "outcome", "origin")
        output[name] = {
            "category": proof["category"],
            "path": proof.get("path", ["produces", "matches"]),
            "mode": proof["mode"],
            "facts": sorted(tuple(known[i][k] for k in fields) for i in ids),
            "groups": len({known[i]["evidence_group"] for i in ids}),
            "contexts": len({c for i in ids for c in known[i]["context"]}),
        }
    return output


def checked_run(path):
    r = read(path / "receipt.json")
    s = read(path / "state.json")
    require(
        r["status"] == "PASS" and all(c["pass_"] for c in r["checks"]), "runtime witness failed"
    )
    require(digest(s) == r["state_digest"], "canonical state digest mismatch")
    return r, s


def actual_decision(state, m, receipt, checkpoint):
    selected = m["selected"]
    tenant = checkpoint["tenant"]
    matches = [
        (k, v)
        for k, v in state["commands"].items()
        if v["intent"].get("metadata", {}).get("commercial_offer", {}).get("identity") == selected
        and v["tenant"] == tenant
    ]
    require(len(matches) == 1, "missing actual selected command")
    k, row = matches[0]
    term = row["intent"]["metadata"]["commercial_offer"]
    require(
        row["state"] == "succeeded"
        and row["intent"]["metadata"]["qualification"] == m["committed_qualification"],
        "selected command not fulfilled or proof differs",
    )
    require(
        m["decision"]["selected"] == [selected] and m["proposal"]["selected"] == selected,
        "proposal/actual decision divergence",
    )
    require(
        any(
            o["economic"].get("selected") == [selected]
            and any(x.get("command") == k for x in o["economic"].get("members", []))
            for o in state["occurrences"].values()
            if "economic" in o
        ),
        "selected occurrence not independently committed",
    )
    payment = [
        p
        for p in state["payment_receipts"].values()
        if p["tenant"] == tenant and p["contract"] == selected
    ]
    require(
        len(payment) == 1 and payment[0]["amount_cents"] == term["collectible_cents"],
        "missing independent paid settlement",
    )
    require(
        any(
            h.get("url", "").endswith("/contracts/" + selected)
            and isinstance(h.get("response"), dict)
            and h["response"].get("recognized_revenue_cents") == term["collectible_cents"]
            for h in receipt["http"]
        ),
        "no actual settlement readback",
    )
    require(checkpoint["cash_cents"] == m["cash"], "cash at matched comparison point differs")
    return {
        "command": k,
        "selected": selected,
        "paid_cents": payment[0]["amount_cents"],
        "cash_cents": m["cash"],
        "qualification": row["intent"]["metadata"]["qualification"],
    }


def compare_authority(warm, cold):
    """Only separately recorded creation/update timestamps can differ."""
    from datetime import datetime
    from copy import deepcopy

    def view(authority):
        current = deepcopy(authority)
        for table in ("governance_assets", "governance_policies"):
            for row in current[table]:
                for k in ("created_at", "updated_at"):
                    if row.get(k):
                        datetime.fromisoformat(row[k])
                        row.pop(k)
                if table == "governance_policies" and isinstance(row.get("rules"), dict):
                    for k in ("created_at", "updated_at"):
                        if row["rules"].get(k):
                            datetime.fromisoformat(row["rules"][k])
                            row["rules"].pop(k)
        return current

    require(
        view(warm) == view(cold), "cross-world authority differs beyond fresh creation/update times"
    )
    return [
        "governance_assets.created_at/updated_at",
        "governance_policies.created_at/updated_at",
        "governance_policies.rules.created_at/updated_at",
    ]


def compare_pair(warm, cold, plan):
    wr, ws = checked_run(warm)
    cr, cs = checked_run(cold)
    w = read(warm / "milestone.json")
    c = read(cold / "milestone.json")
    require(not w["ablation"] and c["ablation"], "world intervention labels inconsistent")
    w0 = read(warm / "checkpoint-before.json")
    w1 = read(warm / "checkpoint-after.json")
    c0 = read(cold / "checkpoint-before.json")
    c1 = read(cold / "checkpoint-after.json")
    wi = verify_intervention(w0, w1, [])
    ci = verify_intervention(c0, c1, [c["initial_use"]["identity"]])
    require(
        w0["cash_cents"] == c0["cash_cents"]
        and w0["authority"]["fixture_governance"] == c0["authority"]["fixture_governance"],
        "initial resource or fixture strategy mismatch",
    )
    allowed_authority_time_fields = compare_authority(w0["authority"], c0["authority"])
    require(
        proof_signature(w["prior_binding"], w0) == proof_signature(c["prior_binding"], c0),
        "initial qualification semantics differ",
    )
    wa = read(warm / "source-terms.json")
    ca = read(cold / "source-terms.json")
    require(wa == w["terms"] and ca == c["terms"], "independent source readback differs")
    identities = compare_terms(wa, ca, wr, cr)
    wo = read(warm / "nominal-heldout-warm.json")
    co = read(cold / "nominal-heldout-ablated.json")
    require(
        wo["policy"] == co["policy"]
        and wo["source"]["offers"] == co["source"]["offers"]
        and wo["source"]["market"] == co["source"]["market"]
        and wo["source"]["principal"] == co["source"]["principal"]
        and wo["source"]["tenant"] == co["source"]["tenant"],
        "decision scope mismatch",
    )
    wmatch = validate_checkpoint(read(warm / "checkpoint-matched-outcome.json"))
    cmatch = validate_checkpoint(read(cold / "checkpoint-matched-outcome.json"))
    wd = actual_decision(ws, w, wr, wmatch)
    cd = actual_decision(cs, c, cr, cmatch)
    require(
        (wd["selected"], cd["selected"]) == (plan["warm_selected"], plan["ablated_selected"]),
        "forecast actual choices failed",
    )
    require(c["initial_use"]["identity"] in c1["ledger"]["withdrawn"], "causal marker absent")
    require(
        w["initial_use"]["identity"] in wd["qualification"]["required_proof"]["dependencies"],
        "warm actual command did not bind tested premise",
    )
    require(
        "required_proof" not in cd["qualification"],
        "ablated fallback wrongly consumes removed premise",
    )
    recovery = read(cold / "relearned-actual.json")
    rec = validate_checkpoint(read(cold / "checkpoint-relearned-outcome.json"))
    require(
        recovery["decision"]["selected"] == [plan["warm_selected"]]
        and recovery["cash"] == rec["cash_cents"],
        "recovered actual decision differs",
    )
    require(
        c["initial_use"]["identity"] not in recovery["binding"]["required_proof"]["dependencies"]
        and c["initial_use"]["identity"] in rec["ledger"]["withdrawn"],
        "obsolete premise resurrected",
    )
    return {
        "status": "qualified",
        "scope": "matched_native_fixture_decisions",
        "warm_intervention": wi,
        "ablated_intervention": ci,
        "verified_identity_pairs": identities,
        "allowed_cross_world_authority_time_fields": allowed_authority_time_fields,
        "warm": wd,
        "ablated": cd,
        "cash_delta_cents": wd["cash_cents"] - cd["cash_cents"],
        "recovery": {"selected": recovery["decision"]["selected"], "cash_cents": recovery["cash"]},
        "raw_state_digests": [wr["state_digest"], cr["state_digest"]],
        "cross_world_comparison": "business terms, verified scoped resource bindings, pre-intervention evidence semantics, fixture authority configuration and actual policy; not raw state equality",
    }


def copy_rows(sql, table):
    found = re.search(
        r"COPY public\." + table + r" \((.*?)\) FROM stdin;\n(.*?)^\\\.$", sql, re.S | re.M
    )
    require(found is not None, "missing SQL COPY " + table)
    columns = found.group(1).split(", ")
    result = []
    for line in found.group(2).splitlines():
        if not line:
            continue
        values = line.split("\t")
        require(len(values) == len(columns), "COPY field count " + table)
        result.append(dict(zip(columns, [v.replace("\\\\", "\\") for v in values])))
    return result


def ordered_tenant_rows(sql, table, tenant):
    """pg_dump COPY is heap order, not the ledger's authoritative sequence.

    SQLAlchemyObservationStore snapshots read ascending immutable numerical id.
    Restore that exact order before validating causal references; reject
    duplicate/malformed sequence IDs rather than discarding any observation.
    """
    rows = [r for r in copy_rows(sql, table) if r["tenant_id"] == tenant]
    try:
        ids = [int(r["id"]) for r in rows]
    except (KeyError, ValueError, TypeError) as exc:
        raise EvidenceError("invalid observation sequence") from exc
    require(
        all(i > 0 for i in ids) and len(ids) == len(set(ids)),
        "invalid or duplicate observation sequence",
    )
    return sorted(rows, key=lambda r: int(r["id"]))


def lineage(path, tenant):
    """Correlate historical use, committed qualification, acceptance and payment."""
    receipt, state = checked_run(path)
    sql = (path / "database-readback.sql").read_text()
    raw = ordered_tenant_rows(sql, "ile_observation_records", tenant)
    rows = [json.loads(r["payload"]) for r in raw]
    require(
        all(r["identity"] == p["identity"] for r, p in zip(raw, rows)),
        "SQL identity/payload mismatch",
    )
    ledger = {
        "observations": rows,
        "withdrawn": [
            r["identity"] for r in ordered_tenant_rows(sql, "ile_observation_withdrawals", tenant)
        ],
    }
    known = validate_ledger(ledger)
    withdrawn = set(ledger["withdrawn"])
    observations = []
    entities = {}
    edges = []
    uses = []
    gaps = []
    for i, row in known.items():
        observations.append(
            {
                "id": i,
                "kind": row["kind"],
                "subject": row["subject"],
                "relationship": row["relationship"],
                "object": row["object"],
                "group": row["evidence_group"],
                "origin": row["origin"],
                "withdrawn": i in withdrawn,
            }
        )
        for d in row["dependencies"]:
            edges.append({"from": i, "to": d, "kind": "declared_dependency"})
        for d in row["contradictions"]:
            edges.append({"from": i, "to": d, "kind": "declared_contradiction"})
        if row["kind"] != "utilization":
            continue
        if row["origin"] != "independent-fixture-qualified-fulfillment":
            gaps.append(
                {"use": i, "reason": "unrecognized producer; no inferred consumer attribution"}
            )
            continue
        require(len(row["context"]) == 3, "missing actual use context")
        k, accept_digest, q_digest = row["context"]
        command = state["commands"].get(k)
        require(
            command and command["tenant"] == tenant and command["state"] == "succeeded",
            "unbound successful use command",
        )
        q = command["intent"]["metadata"]["qualification"]
        require(digest(q) == q_digest, "utilization qualification digest differs")
        subject = "capability:" + q["capability"]
        if i.endswith(":required-use"):
            proof = q["required_proof"]
            pred = proof["path"]
        else:
            proof = q
            pred = ["produces", "matches"]
        require(
            (row["subject"], json.loads(row["relationship"]), row["object"])
            == (subject, pred, "category:" + proof["category"]),
            "utilization relation differs",
        )
        require(
            sorted(row["dependencies"]) == sorted(proof["dependencies"]),
            "utilization dependency differs",
        )
        acceptance = [
            a
            for a in state["acceptances"].values()
            if a["tenant"] == tenant
            and a["command"] == k
            and a["digest"] == accept_digest
            and a["status"] == "ACCEPTED"
        ]
        require(len(acceptance) == 1, "utilization missing verified accepted report")
        contract = acceptance[0]["contract"]
        payment = [
            p
            for p in state["payment_receipts"].values()
            if p["tenant"] == tenant and p["contract"] == contract and p["status"] == "SETTLED"
        ]
        require(len(payment) == 1, "unsupported or absent payment inventory for selected use")
        require(
            any(
                j["tenant"] == tenant
                and j["reference"] == "payment:" + payment[0]["provider_id"]
                and j["postings"].get("cash") == payment[0]["amount_cents"]
                for j in state["journals"].values()
            ),
            "payment journal missing",
        )
        entities[k] = {"id": k, "kind": "canonical_command", "tenant": tenant, "contract": contract}
        entities[accept_digest] = {
            "id": accept_digest,
            "kind": "independent_acceptance",
            "contract": contract,
        }
        entities[payment[0]["provider_id"]] = {
            "id": payment[0]["provider_id"],
            "kind": "settlement",
            "contract": contract,
        }
        edges.append({"from": i, "to": k, "kind": "verified_use_of_command"})
        for d in proof["dependencies"]:
            edges.append({"from": k, "to": d, "kind": "committed_proof_dependency"})
        edges.append({"from": i, "to": accept_digest, "kind": "verified_acceptance"})
        edges.append(
            {"from": accept_digest, "to": payment[0]["provider_id"], "kind": "settled_payment"}
        )
        uses.append(
            {
                "id": i,
                "command": k,
                "contract": contract,
                "group": row["evidence_group"],
                "withdrawn": i in withdrawn,
                "historical_dependency_withdrawals": sorted(set(row["dependencies"]) & withdrawn),
            }
        )
    # Detect absence, not just inconsistency, for current selected settled
    # qualification lanes. Retain withdrawn historical uses in this inventory.
    coverage = []
    for k, command in state["commands"].items():
        meta = command["intent"].get("metadata", {})
        q = meta.get("qualification")
        term = meta.get("commercial_offer")
        if (
            command["tenant"] != tenant
            or command["state"] != "succeeded"
            or not term
            or not q
            or q["mode"] != "qualified"
        ):
            continue
        accepts = [
            a
            for a in state["acceptances"].values()
            if a["tenant"] == tenant and a["command"] == k and a["status"] == "ACCEPTED"
        ]
        paid = [
            p
            for p in state["payment_receipts"].values()
            if p["tenant"] == tenant
            and p["contract"] == term["identity"]
            and p.get("status") == "SETTLED"
        ]
        if len(accepts) != 1 or len(paid) != 1:
            continue
        # Current selected fixture lane is a single exact settled payment.
        if paid[0].get("version") == 2 or paid[0]["amount_cents"] != term["collectible_cents"]:
            gaps.append(
                {"command": k, "reason": "settlement type outside selected coverage adapter"}
            )
            continue
        group = "verified-commercial-use:" + digest([tenant, k, accepts[0]["digest"]])
        expect = {group + ":use"}
        if q.get("required_proof"):
            expect.add(group + ":required-use")
        observed = {u["id"] for u in uses if u["command"] == k}
        require(expect == observed, "missing or duplicate expected actual utilization: " + k)
        coverage.append({"command": k, "expected": sorted(expect), "observed": sorted(observed)})
    # Read actual recalled proof (not just command path) when present.
    proof_path = path / "further-proof.json"
    recall = read(proof_path)["proof"] if proof_path.exists() else None
    if recall:
        require(
            set(recall["dependencies"]) <= set(known),
            "recalled proof dependency missing in archive",
        )
        entities["recalled-proof"] = {
            "id": "recalled-proof",
            "kind": "authenticated_inference_readback",
        }
        for d in recall["dependencies"]:
            edges.append({"from": "recalled-proof", "to": d, "kind": "actual_recalled_dependency"})
    return {
        "status": "verified_artifact_correlations",
        "tenant": tenant,
        "observations": observations,
        "entities": list(entities.values()),
        "edges": edges,
        "uses": uses,
        "settled_qualification_coverage": coverage,
        "independent_use_groups": len({r["group"] for r in uses}),
        "withdrawals": sorted(withdrawn),
        "recall": recall,
        "unresolved_producer_attributions": gaps,
        "source_state_digest": receipt["state_digest"],
        "boundary": "historical evidence correlations, not an independent computation of present semantic validity",
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--warm", type=Path, required=True)
    p.add_argument("--cold", type=Path, required=True)
    p.add_argument("--plan", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    try:
        result = compare_pair(a.warm, a.cold, read(a.plan))
        write(a.out / "causal-comparison.json", result)
        for name, path in (("warm", a.warm), ("ablated", a.cold)):
            write(a.out / ("lineage-" + name + ".json"), lineage(path, read(a.plan)["tenant"]))
    except (EvidenceError, KeyError, ValueError, TypeError) as exc:
        write(a.out / "instrument-failure.json", {"status": "failed", "detail": str(exc)})
        raise


if __name__ == "__main__":
    main()
