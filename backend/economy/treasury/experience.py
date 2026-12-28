"""Read-only economic evidence projection from the canonical book and provider.

No second ledger, credit creation, or lifecycle authority. Exact goal cohorts
avoid transferring a customer outcome to unrelated work.
"""

from backend.core.execution.artifacts import reviewed_report, proof_binding
from backend.core.execution.identity import fingerprint, identity


def service_signature(state, parent):
    """Reuse canonical interpreted research task criteria, never parse prose twice."""
    plan = state["plans"].get(parent, {})
    return tuple(
        sorted(
            (node["criteria"]["category"], node["criteria"]["city"], node["criteria"]["quantity"])
            for node in plan.get("nodes", {}).values()
            if "criteria" in node
        )
    )


def service_scope_category(signature):
    """One semantic scope identity, independent of wording/command identity."""
    return "service:" + fingerprint(sorted(tuple(x) for x in signature))


def acquisition_cost(db, reader, t, p, contract):
    # An independently accepted negotiated offer is tied to its originating
    # canonical proposal and submission. Attribute those actual costs exactly.
    from backend.core.execution.readback import readback

    reader = readback(reader)
    if not contract.startswith("offer:"):
        return 0
    found = []
    for key, row in db["commands"].items():
        if (row["tenant"], row["principal"]) != (t, p) or row["intent"].get("metadata", {}).get(
            "entry"
        ) != "commercial_submission":
            continue
        result = proof_binding(db, key, reader, t, p)
        if result and result[1].get("offer") == contract:
            found.append((key, row, result))
    if len(found) != 1:
        return None
    k, row, response = found[0]
    parent = row["intent"]["effects"]["work"]["quote"]
    draft = proof_binding(db, parent, reader, t, p)
    if not draft:
        return None
    total = 0
    for binding in (draft[0], response[0]):
        receipt = reader.read(t, binding["provider_id"])
        j = db["journals"].get(identity(t, "usage:" + binding["provider_id"]))
        if (
            not receipt
            or not j
            or j["postings"] != {"cash": -receipt.cost_cents, "expense": receipt.cost_cents}
        ):
            return None
        total += receipt.cost_cents
    return total


def commercial_evidence(db, reader, tenant, contract):
    from backend.core.execution.readback import readback

    reader = readback(reader)
    decision = db["acceptances"].get(identity(tenant, contract))
    if not decision:
        return None
    row = db["commands"].get(decision["command"])
    terms = row["intent"].get("metadata", {}).get("commercial_offer") if row else None
    if not terms or row["tenant"] != tenant or terms["identity"] != contract:
        return None
    principal = row["principal"]
    raw = {k: v for k, v in decision.items() if k != "digest"}
    if (
        reader.opportunity(tenant, contract) != terms
        or raw != reader.acceptance(tenant, contract)
        or decision["digest"] != fingerprint(raw)
        or raw
        != {
            "tenant": tenant,
            "contract": contract,
            "command": decision["command"],
            "artifact": decision["artifact"],
            "amount_cents": terms["collectible_cents"],
            "status": decision["status"],
        }
        or decision["status"] not in ("ACCEPTED", "REJECTED")
    ):
        return None
    report = reviewed_report(db, decision["command"], reader, tenant, principal)
    if not report or report[0]["artifact_digest"] != decision["artifact"]:
        return None
    # Reconstruct exact cost from every independently accepted child and its
    # corresponding immutable usage journal; never treat the quoted cap as actual spend.
    parent = decision["command"]
    reserve = db["reservations"].get(parent)
    if (
        not reserve
        or reserve["open"]
        or reserve["remaining"]
        or reserve["authorized"] != terms["liability_cents"]
    ):
        return None
    used = {}
    for task in db["plans"][parent]["nodes"]:
        child = db["bindings"].get(identity(parent, task))
        proof = proof_binding(db, child, reader, tenant, principal)
        if not proof:
            return None
        receipt = reader.read(tenant, proof[0]["provider_id"])
        journal = (
            db["journals"].get(identity(tenant, "usage:" + receipt.provider_id))
            if receipt
            else None
        )
        if (
            not journal
            or journal["tenant"] != tenant
            or journal["postings"] != {"cash": -receipt.cost_cents, "expense": receipt.cost_cents}
        ):
            return None
        used[child] = receipt.cost_cents
    if used != reserve["used"] or sum(used.values()) > reserve["authorized"]:
        return None
    acquisition = acquisition_cost(db, reader, tenant, principal, contract)
    if acquisition is None:
        return None
    actual_cost = sum(used.values()) + acquisition
    payments = [
        x
        for x in db["payment_receipts"].values()
        if x["contract"] == contract and x["tenant"] == tenant
    ]
    if hasattr(reader, "payments_for_contract"):
        independent = reader.payments_for_contract(tenant, contract)
        if independent and any(p.get("version") == 2 for p in independent):
            if {p["provider_id"]: p for p in independent} != {
                p["provider_id"]: p for p in payments
            }:
                return None
    if payments and all(p.get("version") == 2 for p in payments):
        from .commercial import event_summary

        summary = event_summary(db, reader, tenant, contract)
        if not summary:
            return None
        if decision["status"] == "REJECTED" and summary["net_collected_cents"] == 0:
            return {
                "terms": terms,
                "decision": decision,
                "payment": None,
                "status": "declined",
                "cost_cents": actual_cost,
                "received_cents": 0,
            }
        if decision["status"] != "ACCEPTED" or summary["unearned_cents"]:
            return None
        if summary["earned_cents"] != terms["collectible_cents"]:
            # A partial or adjusted balance is not a final economic outcome
            # without independent financial closure of that exact inventory.
            from .commercial import verified_closure

            closure = verified_closure(reader, tenant, contract, decision, payments)
            if not closure:
                return None
            return {
                "terms": terms,
                "decision": decision,
                "payment": None,
                "closure": closure,
                "payment_events": summary["event_ids"],
                "status": "closed_adjusted",
                "cost_cents": actual_cost,
                "received_cents": summary["earned_cents"],
            }
        final = max(payments, key=lambda x: x["sequence"])
        return {
            "terms": terms,
            "decision": decision,
            "payment": final,
            "review_binding": report[0],
            "payment_events": summary["event_ids"],
            "status": "settled",
            "cost_cents": actual_cost,
            "received_cents": summary["earned_cents"],
        }
    if decision["status"] == "REJECTED":
        if payments:
            return None
        return {
            "terms": terms,
            "decision": decision,
            "payment": None,
            "status": "declined",
            "cost_cents": actual_cost,
            "received_cents": 0,
        }
    if len(payments) != 1:
        return None  # acceptance/unpaid is not a payment or a negative label
    payment = payments[0]
    journal = db["journals"].get(identity(tenant, "payment:" + payment["provider_id"]))
    if (
        reader.payment(tenant, payment["provider_id"]) != payment
        or payment
        != {
            "tenant": tenant,
            "contract": contract,
            "acceptance": decision["digest"],
            "amount_cents": decision["amount_cents"],
            "book": "paper:USD",
            "provider_id": payment["provider_id"],
            "status": "SETTLED",
        }
        or not journal
        or journal["tenant"] != tenant
        or journal["postings"]
        != {"cash": payment["amount_cents"], "revenue": -payment["amount_cents"]}
    ):
        return None
    return {
        "terms": terms,
        "decision": decision,
        "payment": payment,
        "review_binding": report[0],
        "status": "settled",
        "cost_cents": actual_cost,
        "received_cents": payment["amount_cents"],
    }


async def cohort_experience(
    state, reader, observer, tenant, principal, goal_digest, liability_cents, *, semantic_scope=None
):
    """Only exact retained ILE observations backed by current independent readback
    can contribute. Unreconciled truth holds this cohort rather than masquerading as cold.
    Pending work is exposed separately and never classified as rejected."""
    from backend.observation.verified_outcome import commercial_frame

    samples = []
    unresolved = []
    pending = []
    semantic = tuple(sorted(tuple(x) for x in semantic_scope)) if semantic_scope else None
    for key, row in state["commands"].items():
        terms = row["intent"].get("metadata", {}).get("commercial_offer")
        if (
            not terms
            or row["tenant"] != tenant
            or row["principal"] != principal
            or (
                service_signature(state, key) != semantic
                if semantic
                else terms["goal_digest"] != goal_digest
            )
            or terms["liability_cents"] != liability_cents
        ):
            continue
        contract = terms["identity"]
        decision = state["acceptances"].get(identity(tenant, contract))
        external = reader.acceptance(tenant, contract)
        paid = any(
            x["contract"] == contract and x["tenant"] == tenant
            for x in state["payment_receipts"].values()
        )
        terminal = paid or (decision and decision["status"] == "REJECTED")
        if not terminal:
            # A customer refusal not yet recorded must be reconciled, not ignored.
            if external and external.get("status") == "REJECTED":
                unresolved.append(contract)
            else:
                pending.append(
                    {
                        "contract": contract,
                        "state": row["state"],
                        "face_cents": terms["collectible_cents"],
                    }
                )
            continue
        evidence = commercial_evidence(state, reader, tenant, contract)
        if evidence is None:
            unresolved.append(contract)
            continue
        from backend.ile_engine.memory_index import Scope

        frame = commercial_frame(tenant, evidence)
        current = await observer.runtime(tenant).read(
            Scope(identities=tuple(x.identity for x in frame))
        )
        known = {x.identity: x for x in current.ledger.active()}
        if not all(known.get(x.identity) == x for x in frame):
            unresolved.append(contract)
            continue
        samples.append(
            {
                "contract": contract,
                "status": evidence["status"],
                "face_cents": terms["collectible_cents"],
                "received_cents": evidence["received_cents"],
                "cost_cents": evidence["cost_cents"],
                "evidence": [x.identity for x in frame],
            }
        )
    samples.sort(key=lambda s: s["contract"])
    face = sum(s["face_cents"] for s in samples)
    received = sum(s["received_cents"] for s in samples)
    cost = sum(s["cost_cents"] for s in samples)
    return {
        "samples": samples,
        "received_cents": received,
        "face_cents": face,
        "verified_cost_cents": cost,
        "realized_net_cents": received - cost,
        "unresolved": sorted(unresolved),
        "pending": sorted(pending, key=lambda s: s["contract"]),
        "collection_fraction": {"numerator": received, "denominator": face} if face else None,
    }
