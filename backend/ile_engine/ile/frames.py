"""Compact, source-backed relationship frames in the existing ILE ledger.

A frame is a neutral immutable observation. Its directional views are
deterministic, occurrence-scoped projections, not additional stored facts or
learned grants. Existing induction remains the only interpretation authority.
"""

from __future__ import annotations
import json
import re
from .observations import Observation

MARKER = "ile:source-relationship-frame:v1"
ORIGIN = "independently-verified-source-frame"
ROLE = re.compile(r"[a-z][a-z0-9_]{0,31}\Z")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def source_frame(identity, event, group, context, record, assertion, observed_at, receipt):
    """Construct a bounded independently verified source record.

    Calling host must establish receipt authenticity/fulfillment before use.
    Only the known structured record schema is projected; the full source
    assertion (when available) is retained verbatim in the neutral anchor.
    """
    if (
        not isinstance(record, dict)
        or not record
        or any(
            not isinstance(k, str)
            or not ROLE.fullmatch(k)
            or not isinstance(v, str)
            or not v
            or len(v) > 1024
            for k, v in record.items()
        )
    ):
        raise ValueError("unsupported source frame record")
    if not isinstance(receipt, str) or not receipt or len(receipt) > 256:
        raise ValueError("invalid source frame receipt")
    if assertion is not None and not isinstance(assertion, dict):
        raise ValueError("invalid source assertion")
    if observed_at is not None and not isinstance(observed_at, str):
        raise ValueError("invalid observed time")
    payload = canonical(
        {
            "version": 1,
            "record": record,
            "assertion": assertion,
            "observed_at": observed_at,
            "receipt": receipt,
        }
    )
    anchor = Observation(
        identity,
        event,
        group,
        ORIGIN,
        identity,
        MARKER,
        identity + ":source",
        context=tuple(context),
        outcome=payload,
        polarity="neutral",
    )
    # Validate generated identities and entity/literal scope before admission.
    views(anchor)
    return anchor


def decode(anchor):
    if anchor.relationship != MARKER or anchor.origin != ORIGIN:
        raise ValueError("not a verified source frame")
    if (
        anchor.polarity != "neutral"
        or anchor.kind != "relation"
        or anchor.subject != anchor.identity
        or anchor.object != anchor.identity + ":source"
    ):
        raise ValueError("invalid source frame anchor")
    data = json.loads(anchor.outcome)
    if (
        not isinstance(data, dict)
        or set(data) != {"version", "record", "assertion", "observed_at", "receipt"}
        or data["version"] != 1
        or canonical(data) != anchor.outcome
        or not isinstance(data["record"], dict)
        or not data["record"]
        or any(
            not isinstance(k, str)
            or not ROLE.fullmatch(k)
            or not isinstance(v, str)
            or not v
            or len(v) > 1024
            for k, v in data["record"].items()
        )
        or not isinstance(data["receipt"], str)
        or not data["receipt"]
        or len(data["receipt"]) > 256
        or (data["assertion"] is not None and not isinstance(data["assertion"], dict))
        or (data["observed_at"] is not None and not isinstance(data["observed_at"], str))
    ):
        raise ValueError("invalid source frame payload")
    return data


def role_values(data):
    values = dict(data["record"])
    assertion = data["assertion"] or {}
    for role, value in assertion.items():
        if isinstance(role, str) and ROLE.fullmatch(role) and isinstance(value, str) and value:
            values["assertion:" + role] = value
    return values


def views(anchor):
    """Reconstruct two directions per source-record role; values are not identity."""
    return role_views(anchor, tuple(sorted(role_values(decode(anchor)))))


def role_views(anchor, roles):
    """Same direction projection for source facts and structural-only index."""
    rows = []
    for role in roles:
        # Even equal names, units, dates and categories do not equate entities
        # or authorize generalization. All values use occurrence-local vertices.
        vertex = anchor.identity + ":value:" + role
        for direction, subject, obj in (
            ("has", anchor.identity, vertex),
            ("in", vertex, anchor.identity),
        ):
            rows.append(
                Observation(
                    anchor.identity + ":" + direction + ":" + role,
                    anchor.event,
                    anchor.evidence_group,
                    ORIGIN,
                    subject,
                    "source-record:" + direction + ":" + role,
                    obj,
                    context=anchor.context,
                    outcome="reconstructed_source_role",
                    dependencies=(anchor.identity,),
                    polarity="supports",
                )
            )
    return tuple(rows)


def expand(rows):
    """Shared deterministic projection of canonical stored observations."""
    out = []
    for row in rows:
        out.append(row)
        if row.relationship == MARKER:
            out.extend(views(row))
    return tuple(out)


def frame_read(anchor):
    """Source data and occurrence-local role references for an authenticated read."""
    data = decode(anchor)
    return {
        "identity": anchor.identity,
        **data,
        "context": list(anchor.context),
        "role_nodes": {
            role: anchor.identity + ":value:" + role for role in sorted(role_values(data))
        },
        "role_values": role_values(data),
    }
