"""Independent TGSE readback: no ILE, application or provider code imports."""

import argparse
import json
import sqlite3
from pathlib import Path
from collections import Counter

from simulations.scale04.intelligence_evidence import (
    checked_run,
    read,
    write,
    digest,
    require,
    validate_checkpoint,
    validate_ledger,
    verify_intervention,
    compare_terms,
    compare_authority,
    actual_decision,
    lineage,
)

PREMIUM = "new-scope-classified-proof"
STANDARD = "new-scope-ordinary"
CLASS = "class:field-brief"


def sqlite_rows(path, table, tenant):
    with sqlite3.connect(f"file:{path/'provider.sqlite'}?mode=ro", uri=True) as con:
        if table == "receipts":
            return {
                r[0]: (json.loads(r[1]), json.loads(r[2]))
                for r in con.execute(
                    "SELECT rid,body,artifact FROM receipts WHERE tenant=?", (tenant,)
                )
            }
        return [
            json.loads(r[0])
            for r in con.execute(f"SELECT body FROM {table} WHERE tenant=?", (tenant,))
        ]


def state_from(cp):
    state = {}
    for x in cp["state"]:
        state.setdefault(x["bucket"], {})[x["id"]] = x["body"]
    return state


def scope_of_plan(state, key):
    return "category:service:" + digest(
        sorted(
            [n["criteria"][f] for f in ("category", "city", "quantity")]
            for n in state["plans"][key]["nodes"].values()
            if "criteria" in n
        )
    )


def verify_review_pair(path_obs, label, state, external, scope=None):
    a, b = path_obs
    require(
        a["relationship"] == "reviewed_artifact"
        and b["relationship"] == "covers_service_scope"
        and a["subject"] == "capability:reviewer"
        and a["object"] == b["subject"]
        and a["evidence_group"] == b["evidence_group"]
        and a["context"] == b["context"]
        and len(a["context"]) == 3,
        "invalid verified path",
    )
    k, h, target = a["context"]
    require(
        a["object"] == "review:" + h
        and b["object"] == target
        and (scope is None or target == scope),
        "scope identity mismatch",
    )
    require(
        a["origin"] == "independent-fixture-review-receipt"
        and b["origin"] == "independent-fixture-report-inventory"
        and a["polarity"] == b["polarity"] == "supports",
        "unverified path provenance",
    )
    row = state["commands"].get(k)
    require(
        row
        and row["state"] == "succeeded"
        and row["intent"]["effects"]["work"]["artifact_contract"] == "review",
        "review missing from canonical state",
    )
    receipt, artifact = next(((r, x) for r, x in external.values() if r["command"] == k), ({}, {}))
    require(
        receipt
        and receipt["artifact"] == digest(artifact) == h
        and receipt["payload_digest"] == digest(row["intent"]["effects"]["work"])
        and row["acceptance"] == digest({"work": h})
        and receipt["tenant"] == row["tenant"],
        "independent review receipt differs",
    )
    group = "verified:" + digest([row["tenant"], receipt["provider_id"]])
    require(
        a["evidence_group"] == group
        and a["identity"] == group + ":scope-review"
        and b["identity"] == group + ":scope-definition",
        "fresh review identity not bound",
    )
    parent = row["intent"]["parent"]
    scope = scope_of_plan(state, parent)
    actual = sorted(
        [g["records"][0]["category"], g["records"][0]["city"], len(g["records"])]
        for g in artifact["groups"]
    )
    require(
        scope == target == "category:service:" + digest(actual), "review scope not corroborated"
    )
    if label:
        require(
            label["evidence_group"] == group
            and label["dependencies"] == [a["identity"], b["identity"]]
            and label["context"][0] == k
            and label["object"] == target,
            "classification cannot bind review",
        )
    return {
        "scope": target,
        "parent": parent,
        "artifact": h,
        "review": k,
        "group": group,
        "concrete_ids": [a["identity"], b["identity"]],
    }


def proof_readback(path, cp, m, receipt):
    cp = validate_checkpoint(cp)
    state = state_from(cp)
    known = validate_ledger(cp["ledger"])
    t = cp["tenant"]
    external = sqlite_rows(path, "receipts", t)
    offers = {o["identity"]: o for o in sqlite_rows(path, "opportunities", t)}
    accept = sqlite_rows(path, "customer_acceptance", t)
    payments = sqlite_rows(path, "payments", t)
    learned = read(path / "learned-rule.json")
    proof = learned["proof"]
    label_rows = [
        r for r in known.values() if r["origin"] == "independent-fixture-customer-classification"
    ]
    require(
        len(label_rows) == 2
        and len({r["object"] for r in label_rows}) == 2
        and len({r["evidence_group"] for r in label_rows}) == 2,
        "nonindependent or missing training labels",
    )
    require(
        {r["identity"]: r for r in label_rows}
        == {r["identity"]: r for r in learned["training_labels"]},
        "training report does not equal actual SQL evidence",
    )
    require(
        proof["depth"] > 0
        and proof["path"] == [CLASS]
        and not any(
            r["relationship"] == CLASS and r["object"] == proof["object"] for r in known.values()
        ),
        "direct label leakage onto holdout",
    )
    result = []
    rule_ids = set()
    for label in label_rows:
        require(
            label["relationship"] == CLASS and label["polarity"] == "supports",
            "unexpected training label",
        )
        a, b = [known[i] for i in label["dependencies"]]
        verify = verify_review_pair((a, b), label, state, external)
        matches = [a for a in accept if digest(a) == label["context"][1]]
        require(
            len(matches) == 1
            and matches[0]["status"] == "ACCEPTED"
            and matches[0]["artifact"] == verify["artifact"]
            and matches[0]["command"] == verify["parent"],
            "training label not independently accepted",
        )
        accepted = matches[0]
        offer = offers[accepted["contract"]]
        require(
            "class:" + offer["service_classification"] == label["relationship"]
            and state["commands"][verify["parent"]]["intent"]["metadata"]["commercial_offer"]
            == offer,
            "training label not independently declared",
        )
        money = [p for p in payments if digest(p) == label["context"][2]]
        require(
            len(money) == 1
            and money[0]["contract"] == accepted["contract"]
            and money[0]["acceptance"] == digest(accepted)
            and money[0]["status"] == "SETTLED"
            and money[0]["amount_cents"] == offer["collectible_cents"],
            "training classification lacks actual independently paid acceptance",
        )
        require(
            any(p == money[0] for p in state["payment_receipts"].values())
            and any(
                j["reference"] == "payment:" + money[0]["provider_id"]
                and j["postings"].get("cash") == money[0]["amount_cents"]
                for j in state["journals"].values()
            ),
            "training payment missing in canonical book",
        )
        rule_ids.update([label["identity"], *verify["concrete_ids"]])
        result.append(
            {
                "contract": accepted["contract"],
                "scope": verify["scope"],
                "label": label["relationship"],
                "paid_cents": money[0]["amount_cents"],
                "review": verify["review"],
                "artifact": verify["artifact"],
                "terms": offer,
                "label_id": label["identity"],
            }
        )
    require(
        set(learned["rule"]["dependencies"]) == rule_ids
        and learned["rule"]["path"] == ["reviewed_artifact", "covers_service_scope"]
        and learned["rule"]["result"] == CLASS,
        "learned-rule lineage differs",
    )
    ids = learned["holdout_path"]
    require(len(ids) == 2, "unexpected concrete held-out path")
    a, b = sorted((known[i] for i in ids), key=lambda x: x["relationship"], reverse=True)
    held = verify_review_pair((a, b), None, state, external, proof["object"])
    require(
        not state["commands"][held["parent"]]["intent"]["metadata"].get("commercial_offer"),
        "held-out proof already commercial",
    )
    require(
        set(proof["dependencies"]) == rule_ids | set(ids)
        and set(m["prior_binding"]["required_proof"]["dependencies"]) == set(proof["dependencies"]),
        "heldout proof/matched qualification change",
    )
    # Exact initial target, label, scope, training terms; isolated fresh review
    # identities are validated by each actual scoped receipt instead of stripped.
    return {
        "training": sorted(result, key=lambda x: x["contract"]),
        "heldout": held,
        "rule_size": len(rule_ids),
        "proof_size": len(proof["dependencies"]),
        "offers": offers,
    }


def main():
    parser = argparse.ArgumentParser()
    for name in ("warm", "cold", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    a = parser.parse_args()
    worlds = []
    for path, ablation in ((a.warm, False), (a.cold, True)):
        receipt, state = checked_run(path)
        m = read(path / "milestone.json")
        require(m["ablation"] is ablation, "world identity")
        before = read(path / "checkpoint-before.json")
        after = read(path / "checkpoint-after.json")
        intervention = verify_intervention(
            before, after, [m["initial_use"]["identity"]] if ablation else []
        )
        proof = proof_readback(path, before, m, receipt)
        match = validate_checkpoint(read(path / "checkpoint-matched-outcome.json"))
        actual = actual_decision(state, m, receipt, match)
        require(
            actual["selected"] == (STANDARD if ablation else PREMIUM),
            "changed actual choice not observed",
        )
        for term in m["terms"]:
            require(proof["offers"][term["identity"]] == term, "independent offer terms differ")
        lin = lineage(path, before["tenant"])
        worlds.append(
            {
                "receipt": receipt,
                "m": m,
                "before": before,
                "proof": proof,
                "actual": actual,
                "intervention": intervention,
                "lineage": lin,
            }
        )
    w, c = worlds
    require(w["before"]["cash_cents"] == c["before"]["cash_cents"] == 52100, "initial book differs")
    authority = compare_authority(w["before"]["authority"], c["before"]["authority"])
    mapping = compare_terms(
        w["m"]["terms"] + [t["terms"] for t in w["proof"]["training"]],
        c["m"]["terms"] + [t["terms"] for t in c["proof"]["training"]],
        w["receipt"],
        c["receipt"],
    )
    for x, y in zip(w["proof"]["training"], c["proof"]["training"]):
        require(
            {k: x[k] for k in ("contract", "scope", "label", "paid_cents")}
            == {k: y[k] for k in ("contract", "scope", "label", "paid_cents")},
            "matched training semantics differ",
        )
    require(
        w["proof"]["heldout"]["scope"] == c["proof"]["heldout"]["scope"], "heldout scope differs"
    )
    require(
        w["m"]["initial_use"]["object"] == c["m"]["initial_use"]["object"],
        "different training label ablated",
    )
    wn, cn = [read(p / "nominal-heldout-actual.json") for p in (a.warm, a.cold)]
    require(
        wn["policy"] == cn["policy"] and wn["source"]["offers"] == cn["source"]["offers"],
        "market or policy mismatch",
    )
    require(
        w["actual"]["cash_cents"] - c["actual"]["cash_cents"] == 800, "causal cash delta differs"
    )
    require(
        w["m"]["initial_use"]["identity"]
        in w["actual"]["qualification"]["required_proof"]["dependencies"]
        and "required_proof" not in c["actual"]["qualification"],
        "actual consumed proof differs",
    )
    recovery = read(a.cold / "relearned-actual.json")
    recovered = validate_checkpoint(read(a.cold / "checkpoint-relearned-outcome.json"))
    require(
        recovery["decision"]["selected"] == [PREMIUM]
        and recovered["cash_cents"] == recovery["cash"]
        and c["m"]["initial_use"]["identity"] in recovered["ledger"]["withdrawn"]
        and c["m"]["initial_use"]["identity"]
        not in recovery["binding"]["required_proof"]["dependencies"],
        "recovery failed or reused obsolete proof",
    )
    actual_use = read(a.warm / "actual-abstract-use.json")
    require(
        set(actual_use["dependencies"])
        == set(w["actual"]["qualification"]["required_proof"]["dependencies"]),
        "abstract use absent or wrong lineage",
    )
    write(
        a.out,
        {
            "status": "qualified",
            "matched_initial_cash_cents": 52100,
            "cash_delta_cents": 800,
            "authority_time_fields": authority,
            "verified_identity_pairs": mapping,
            "warm": {k: w[k] for k in ("actual", "intervention", "proof")},
            "cold": {k: c[k] for k in ("actual", "intervention", "proof")},
            "recovered": recovery,
            "actual_use": actual_use,
            "lineage": {key: world["lineage"] for key, world in (("warm", w), ("cold", c))},
        },
    )
    print("Independent abstraction evidence qualified")


if __name__ == "__main__":
    main()
