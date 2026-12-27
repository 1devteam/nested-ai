"""Grounded, non-executing business report consumer of the shared mechanisms."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .language_cooperation_v4 import CooperationV4, PolarityObjective
from .language_cooperation_v3 import ScopedUnderstandingV3


@dataclass(frozen=True)
class Findings:
    """Output about supplied assertions, not verification of real-world facts."""

    status: str
    accepted: tuple[str, ...]
    text: str
    rejected: tuple[tuple[str, str], ...] = ()


def _plain(value: Any, limit: int = 200) -> bool:
    return (
        isinstance(value, str)
        and bool(value.strip())
        and len(value) <= limit
        and value.isprintable()
    )


def render_findings(
    engine: CooperationV4, meaning: ScopedUnderstandingV3, records: list[dict[str, Any]]
) -> Findings:
    """Render a bounded exact-location research brief; no provider or host effects.

    Input records are claims supplied by the caller. Evidence strings are references,
    not authentication. No geographic distance inference or entity dedup beyond IDs.
    """
    blocked = Findings("blocked", (), "Findings withheld: scope or supplied records unresolved.")
    if (
        not isinstance(meaning, ScopedUnderstandingV3)
        or meaning.issues
        or len(meaning.objectives) != 1
        or not isinstance(records, list)
        or len(records) > 200
    ):
        return blocked
    obj = meaning.objectives[0]
    if (
        not isinstance(obj, PolarityObjective)
        or obj.relation != "in"
        or obj.tentative
        or obj.exclusion_residuals
        or obj.location in obj.exclusions
        or obj.concept is None
        or obj.quantity is None
        or obj.location is None
        or not set(meaning.global_restrictions) <= set(obj.restrictions)
    ):
        return blocked
    try:
        category = engine.use("lexicon", obj.concept, "produce", "findings")
        target = engine.use("quantities", obj.quantity, "produce", "findings")
        relation, city = engine.use(
            "geography", (obj.relation, obj.location), "produce", "findings"
        )
        restrictions = [
            engine.use(
                "restrictions",
                (r, "anyone" if r in meaning.global_restrictions else "them"),
                "produce",
                "findings",
            )
            for r in obj.restrictions
        ]
    except (ValueError, TypeError, AttributeError):
        return blocked
    fields = ("id", "name", "category", "city", "evidence")
    groups: dict[str, list[dict[str, Any]]] = {}
    rejected: list[tuple[str, str]] = []
    for record in records:
        if not isinstance(record, dict) or not _plain(record.get("id"), 80):
            rejected.append(("<unidentified>", "invalid_record"))
            continue
        groups.setdefault(record["id"], []).append(record)
    selected: list[tuple[str, str]] = []
    for key, group in groups.items():
        record = group[0]
        if any(other != record for other in group):
            rejected.append((key, "conflicting_record_id"))
            continue
        if not all(_plain(record.get(field)) for field in fields):
            rejected.append((key, "missing_or_invalid_field"))
            continue
        try:
            concept = engine.use("lexicon", record["category"], "interpret", "findings")
            _, place = engine.use("geography", ("in", record["city"]), "interpret", "findings")
            if concept != obj.concept or place != city or place in obj.exclusions:
                rejected.append((key, "out_of_scope"))
                continue
            label = engine.use("lexicon", concept, "produce", "findings")
            _, place = engine.use("geography", ("in", place), "produce", "findings")
        except (ValueError, TypeError, AttributeError):
            rejected.append((key, "unrecognized_record"))
            continue
        if len(selected) == obj.quantity:
            rejected.append((key, "requested_limit"))
            continue
        selected.append(
            (
                key,
                f"{record['name']} — category: {label}; location: {place}; "
                f"supplied reference: {record['evidence']}",
            )
        )
    status = "complete" if len(selected) == obj.quantity else "partial"
    lines = [
        f"Supplied findings: {len(selected)} of {target} requested {category} {relation} {city}.",
        "Evidence references are supplied, not independently verified.",
    ]
    lines.extend(line for _, line in selected)
    if status == "partial":
        lines.append("Remaining requested records are not established.")
    lines.extend(r + "." for r in restrictions)
    return Findings(status, tuple(key for key, _ in selected), "\n".join(lines), tuple(rejected))
