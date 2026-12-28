"""Pure execution-result contract. Observer and lifecycle are separate consumers.
Fixture inventories are independent source records; result text is not authority.
"""

from .identity import fingerprint


def evaluate_work(intent, effect, artifact, reader, tenant, *, db=None, principal=None, depth=0):
    payload = intent["effects"][effect]
    if not isinstance(artifact, dict):
        return False
    if payload.get("specialized_contract"):
        from .artifacts import numeric_artifact, code_artifact, finance_values, finance_artifact

        if payload["specialized_contract"] == "financial_summary":
            return bool(
                db is not None
                and finance_values(db, tenant, payload["journal_refs"]) == payload["data"]
                and artifact == finance_artifact(payload)
            )
        if payload["specialized_contract"] == "numeric_summary":
            return artifact == numeric_artifact(payload)
        if payload["specialized_contract"] == "arithmetic_candidate":
            target = code_artifact(payload, artifact.get("code"))
            return target is not None and artifact == target
        return False
    if payload.get("operation") in ("fixture_offer_draft", "fixture_offer_submit"):
        from .commercial_application import expected_quote, verify_offer_response

        if db is None or principal is None:
            return False
        if payload["operation"] == "fixture_offer_draft":
            return artifact == expected_quote(payload, reader, tenant, principal)
        return verify_offer_response(db, payload, artifact, reader, tenant, principal, depth)
    if "artifact_contract" in payload:
        from .artifacts import load_inputs, expected

        if db is None or principal is None or depth > 8:
            return False
        inputs = load_inputs(db, intent, reader, tenant, principal, depth=depth)
        target = expected(payload, inputs, reader, tenant) if inputs else None
        return target is not None and artifact == target
    if payload.get("campaign_contract"):
        from .campaign_contract import expected_draft, publication_readback, DRAFT, PUBLISH

        if db is None or principal is None:
            return False
        if payload["campaign_contract"] == DRAFT:
            target = expected_draft(db, payload, reader, tenant, principal)
        elif payload["campaign_contract"] == PUBLISH:
            target = publication_readback(db, payload, reader, tenant, principal, depth=depth)
        else:
            return False
        return target is not None and artifact == target
    if effect == "compensate" and payload.get("operation") == "fixture_remove_post":
        from .campaign_contract import removal_source

        if db is None or principal is None:
            return False
        post = removal_source(db, payload, reader, tenant, principal)
        if not post:
            return False
        target = {
            "ok": True,
            "kind": "fixture_removal",
            "post_id": post["post_id"],
            "original_digest": fingerprint(post),
            "simulated": True,
            "external": False,
        }
        return artifact == target and reader.fixture_removal(tenant, post["post_id"]) == target
    if "criteria" not in payload:
        # Generic proof is for the low-level historical fixture substrate only;
        # independently configured application work must declare a typed contract.
        return getattr(reader, "profile", None) != "configured-paper" and artifact.get("ok") is True
    c = payload["criteria"]
    ids = artifact.get("ids")
    if c.get("website"):
        from datetime import datetime, timezone, timedelta
        from .public_source import PublicWebsite
        from backend.ile_engine.ile.linguistic.document_scope import MODE, document_id

        if (
            not PublicWebsite.supports(c)
            or not getattr(reader, "website_source", None)
            or payload.get("source_mode") != MODE
            or payload.get("execution") != "ile_read_only"
            or artifact.get("ok") is not True
            or artifact.get("no_contact") is not True
            or artifact.get("source_mode") != MODE
            or artifact.get("execution") != "ile_read_only"
            or artifact.get("website") != c["website"]
            or artifact.get("category") != c["category"]
            or artifact.get("capability") != c["capability"]
            or artifact.get("source_exhaustive") is not False
            or artifact.get("real_income_verified") is not False
            or not isinstance(ids, list)
            or len(ids) != 1
            or not isinstance(ids[0], str)
            or ids[0] != document_id(c["website"], c["category"])
        ):
            return False
        try:
            at = datetime.fromisoformat(artifact["source_observed_at"])
            if at.utcoffset() != timedelta(0) or at > datetime.now(timezone.utc) + timedelta(
                seconds=5
            ):
                return False
            row = reader.record(tenant, ids[0])
            if (
                not row
                or row["id"] != ids[0]
                or row["website"] != c["website"]
                or row["category"] != c["category"]
                or row["evidence"] != c["website"]
            ):
                return False
            observed = [
                {field: row[field] for field in ("id", "name", "category", "website", "evidence")}
            ]
            assertions = [row["source_assertion"]]
            return (
                artifact.get("records") == observed
                and artifact.get("records_digest") == fingerprint(observed)
                and artifact.get("source_assertions") == assertions
                and artifact.get("source_assertions_digest") == fingerprint(assertions)
            )
        except (ValueError, TypeError, KeyError, AttributeError):
            return False
    if (
        artifact.get("ok") is not True
        or not isinstance(ids, list)
        or not all(isinstance(rid, str) and 0 < len(rid) <= 80 for rid in ids)
        or len(ids) != c["quantity"]
        or len(set(ids)) != len(ids)
        or artifact.get("category") != c["category"]
        or artifact.get("city") != c["city"]
        or artifact.get("no_contact") is not True
        or artifact.get("capability") != c["capability"]
    ):
        return False
    rows = [reader.record(tenant, rid) for rid in ids]
    matches = all(
        isinstance(row, dict)
        and row.get("id") == rid
        and row.get("category") == c["category"]
        and row.get("city") == c["city"]
        for rid, row in zip(ids, rows)
    )
    if not matches:
        return False
    if payload.get("execution") == "ile_read_only":
        from .artifacts import FIELDS

        if not all(
            all(isinstance(row.get(field), str) and row[field] for field in FIELDS) for row in rows
        ):
            return False
        observed = [{field: row[field] for field in FIELDS} for row in rows]
        if payload.get("source_mode"):
            assertions = [r.get("source_assertion") for r in rows]
            from datetime import datetime, timezone, timedelta

            try:
                at = datetime.fromisoformat(artifact["source_observed_at"])
                if at.utcoffset() != timedelta(0) or at > datetime.now(timezone.utc) + timedelta(
                    seconds=5
                ):
                    return False
                if any(
                    not (
                        at.date() - timedelta(days=90)
                        <= datetime.fromisoformat(x["issue_date"]).date()
                        <= at.date()
                    )
                    for x in assertions
                ):
                    return False
            except (ValueError, TypeError, KeyError, AttributeError):
                return False
            if (
                getattr(reader, "source_mode", None) != payload["source_mode"]
                or artifact.get("source_mode") != payload["source_mode"]
                or not all(isinstance(x, dict) for x in assertions)
                or artifact.get("source_assertions") != assertions
                or artifact.get("source_assertions_digest") != fingerprint(assertions)
                or artifact.get("source_exhaustive") is not False
                or artifact.get("real_income_verified") is not False
                or len({" ".join(r["name"].casefold().split()) for r in rows}) != len(rows)
            ):
                return False
        elif artifact.get("source_mode"):
            return False
        return (
            artifact.get("execution") == "ile_read_only"
            and artifact.get("records") == observed
            and artifact.get("records_digest") == fingerprint(observed)
        )
    return True


def evaluate_command(db, key, reader):
    from backend.core.execution.readback import readback

    reader = readback(reader)
    row = db["commands"][key]
    proofs = {
        r["effect"]: (rid, r)
        for rid, r in db["receipts"].items()
        if r["command"] == key and r["outcome"] == "SUCCESS"
    }
    if not row["intent"]["effects"] or set(proofs) != set(row["intent"]["effects"]):
        return False
    for effect, (rid, r) in proofs.items():
        stored = db["proofs"].get(rid)
        if stored is None:
            return False
        p = reader.read(row["tenant"], stored["provider_id"])
        artifact = reader.artifact(row["tenant"], stored["provider_id"])
        if (
            p is None
            or p.digest != r["digest"]
            or p.command != key
            or p.effect != effect
            or fingerprint(artifact) != p.artifact
            or not evaluate_work(
                row["intent"],
                effect,
                artifact,
                reader,
                row["tenant"],
                db=db,
                principal=row["principal"],
            )
        ):
            return False
    return True
