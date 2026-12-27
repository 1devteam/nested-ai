"""Bounded campaign saga artifacts and independent fixture posting readback."""

from .identity import fingerprint
from .artifacts import reviewed_report, proof_binding

BRIEF = "Prepare a redacted aggregate research summary."
DRAFT = "campaign_draft"
PUBLISH = "fixture_publish"
REMOVE = "fixture_remove_post"


def aggregate_text(report):
    count = sum(len(g["records"]) for g in report["groups"])
    return (
        f"Simulation-only research summary: verified {count} supplied records across "
        f"{len(report['groups'])} research scopes. No entities or contact information "
        f"disclosed."
    )


def source(db, payload, reader, tenant, principal):
    review = reviewed_report(db, payload["report_parent"], reader, tenant, principal)
    if not review or review[0] != payload["report_binding"]:
        return None
    return review[1]


def expected_draft(db, payload, reader, tenant, principal):
    report = source(db, payload, reader, tenant, principal)
    if not report or payload.get("brief") != BRIEF:
        return None
    text = aggregate_text(report)
    return {
        "ok": True,
        "kind": "campaign_draft",
        "platform": payload["platform"],
        "report_binding": payload["report_binding"],
        "text": text,
        "content_digest": fingerprint(text),
        "published": False,
        "simulated": True,
    }


def draft_for_publish(db, payload, reader, tenant, principal, *, depth=0):
    if depth > 8:
        return None
    proof = proof_binding(db, payload["campaign"], reader, tenant, principal, depth=depth)
    if (
        not proof
        or proof[0] != payload["draft_binding"]
        or proof[1].get("kind") != DRAFT
        or proof[1]["platform"] != payload["platform"]
        or proof[1]["content_digest"] != payload["content_digest"]
        or payload.get("fixture_only") is not True
        or db["commands"][payload["campaign"]]["intent"]["metadata"]["agent_id"]
        != payload.get("agent_id")
    ):
        return None
    return proof[1]


def expected_post(payload, text, tenant):
    return {
        "ok": True,
        "kind": "fixture_publication",
        "platform": payload["platform"],
        "post_id": "sim-" + fingerprint([tenant, payload["campaign"]])[:32],
        "campaign": payload["campaign"],
        "draft_binding": payload["draft_binding"],
        "content_digest": payload["content_digest"],
        "text": text,
        "simulated": True,
        "external": False,
    }


def publication_readback(db, payload, reader, tenant, principal, *, depth=0):
    draft = draft_for_publish(db, payload, reader, tenant, principal, depth=depth)
    if not draft:
        return None
    post = expected_post(payload, draft["text"], tenant)
    return post if reader.fixture_post(tenant, post["post_id"]) == post else None


def removal_source(db, payload, reader, tenant, principal):
    row = db["commands"].get(payload.get("source"))
    rr = db["receipts"].get(payload.get("receipt"))
    proof = db["proofs"].get(payload.get("receipt"))
    if (
        not row
        or (row["tenant"], row["principal"]) != (tenant, principal)
        or not row.get("cancel")
        or payload.get("operation") != REMOVE
        or payload.get("effect") != "work"
        or not rr
        or not proof
        or fingerprint(rr) != payload["receipt_digest"]
        or rr["command"] != payload["source"]
    ):
        return None
    source_payload = row["intent"]["effects"].get("work", {})
    if source_payload.get("campaign_contract") != PUBLISH:
        return None
    receipt = reader.read(tenant, proof["provider_id"])
    post = publication_readback(db, source_payload, reader, tenant, principal)
    if (
        not receipt
        or not post
        or receipt.digest != rr["digest"]
        or fingerprint(post) != receipt.artifact
    ):
        return None
    return post
