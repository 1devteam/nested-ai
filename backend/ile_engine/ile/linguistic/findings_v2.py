"""Conservative assertion identity refinement for the existing findings consumer."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from typing import Any

from .findings import Findings, _plain, render_findings
from .language_cooperation_v4 import CooperationV4
from .language_cooperation_v3 import ScopedUnderstandingV3
from .document_scope import DOCUMENT, DocumentUnderstanding


def render_findings_v2(
    engine: CooperationV4, meaning: ScopedUnderstandingV3, records: list[dict[str, Any]]
) -> Findings:
    """Count identical supplied assertions once across IDs, without inferring entity identity.

    Preserve same-ID conflict groups for the original validation boundary. Distinct
    evidence references are not proof of distinct companies, and this is not an
    authenticated entity registry. The consumer does not alter shared mechanisms.
    """
    if isinstance(meaning, DocumentUnderstanding):
        if (
            meaning.issues
            or not meaning.document_scope
            or not isinstance(records, list)
            or len(records) != 1
        ):
            return Findings("blocked", (), "Document findings unresolved.")
        row = records[0]
        if not isinstance(row, dict) or not all(
            _plain(row.get(k)) for k in ("id", "name", "website", "category", "evidence")
        ):
            return Findings("blocked", (), "Document assertion invalid.")
        try:
            expected = engine.use("document", meaning.document_scope, "produce", "findings")
            observed = engine.use(
                "document", (row["website"], row["category"]), "produce", "findings"
            )
        except ValueError:
            return Findings("blocked", (), "Document assertion unresolved.")
        if expected != observed or row["evidence"] != meaning.document_scope[0]:
            return Findings("blocked", (), "Document different from requested source.")
        label = (
            "Supplied public document assertion: "
            if meaning.document_scope[1] == DOCUMENT
            else "Supplied homepage assertion: "
        )
        return Findings("complete", (row["id"],), label + row["name"])
    if not isinstance(records, list) or len(records) > 200:
        return render_findings(engine, meaning, records)
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        if isinstance(record, dict) and _plain(record.get("id"), 80):
            groups[record["id"]].append(record)
    conflicted = {key for key, group in groups.items() if any(row != group[0] for row in group)}
    seen: dict[tuple[str, ...], str] = {}
    kept: list[dict[str, Any]] = []
    duplicates: list[tuple[str, str]] = []
    fields = ("name", "category", "city", "evidence")
    for row in records:
        if (
            not isinstance(row, dict)
            or not _plain(row.get("id"), 80)
            or row["id"] in conflicted
            or not all(_plain(row.get(f)) for f in fields)
        ):
            kept.append(row)
            continue
        signature = tuple(" ".join(row[f].casefold().split()) for f in fields[:3]) + (
            row["evidence"],
        )
        previous = seen.get(signature)
        if previous is not None and previous != row["id"]:
            duplicates.append((row["id"], "duplicate_supplied_assertion"))
            continue
        seen[signature] = row["id"]
        kept.append(row)
    result = render_findings(engine, meaning, kept)
    if result.status == "blocked" or not duplicates:
        return result
    return replace(
        result,
        rejected=result.rejected + tuple(duplicates),
        text=result.text + "\nRepeated supplied assertions were not counted as additional records.",
    )
