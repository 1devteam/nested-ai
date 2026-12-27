"""Replayable resource qualification, with no evolutionary write authority.

This bounded evaluator tests alias-only additions and retained rollback. Its
frozen expectations are same-author research evidence, not semantic ground truth.
"""

from __future__ import annotations

from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import platform
from typing import Any, Callable

from .english_support import EnglishSupport
from .findings_v2 import render_findings_v2
from .linguistic_resources import ResourceSnapshot
from .structural_boundary_experiment import probe
from .structural_reconciliation import ReconciledCooperation
from .structural_scope_resource_experiment import additional_probe, normalized

ROOT = Path(__file__).resolve().parent
PLANS = {
    "tgse/evolution-integrity-plan.json": (
        "062f97b2e82bc6b35d14376a31949820c313b536256169c605e8c7a001a356cc"
    ),
    "tgse/polarity-work-reconciliation-plan.json": (
        "b4389a60a8abbe2fe8d1d7ee19d73bd2608dea25a3bb384b2a45836cf08cd64b"
    ),
    "tgse/structural-boundary-plan.json": (
        "86b9f3fde06e523231eb2f54bff7581741102d0ea9bdc9e59d707895b9079ed0"
    ),
    "tgse/structural-scope-resource-plan.json": (
        "003b83ec0b4725c06c030979e4e323b8b16423467bc6d0a706d135395a269e1f"
    ),
}


class QualificationError(ValueError):
    """Evidence could not be established within the frozen experiment."""


def canonical(value: Any) -> bytes:
    """Deterministic serialization used for artifact comparison and digests."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("ascii")


def digest(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def executable_manifest() -> dict[str, str]:
    """Identify the exact local executable sources and pinned resource files.

    The deployment process and Python interpreter are trusted. These digests do
    not attest arbitrary in-memory code or the native library's executable image.
    """
    paths = list(ROOT.glob("*.py"))
    paths += [p for p in (ROOT / "resources").rglob("*") if p.is_file()]
    paths += [ROOT / p.removeprefix("tgse/") for p in PLANS] + [
        ROOT / "requirements-experiment.txt"
    ]
    return {str(p.relative_to(ROOT)): digest(p.read_bytes()) for p in sorted(set(paths))}


def _plans() -> dict[str, Any]:
    result = {}
    for name, expected in PLANS.items():
        raw = (ROOT / name.removeprefix("tgse/")).read_bytes()
        if digest(raw) != expected:
            raise QualificationError("frozen plan identity mismatch: " + name)
        result[name] = json.loads(raw)
    return result


def _alias_scope(parent: ResourceSnapshot, candidate: ResourceSnapshot, rollback: bool) -> bool:
    """Only ordered, append-only alias changes may be proposed in this pass."""
    if rollback:
        # Exact retained bytes and rollback target are enforced by the overseer.
        return True
    p, c = asdict(parent), asdict(candidate)
    for key in ("version", "digest", "entries"):
        p.pop(key)
        c.pop(key)
    if p != c or len(parent.entries) != len(candidate.entries):
        return False
    return (
        all(
            old_id == new_id and new_aliases[: len(old_aliases)] == old_aliases
            for (old_id, old_aliases), (new_id, new_aliases) in zip(
                parent.entries, candidate.entries
            )
        )
        and parent.entries != candidate.entries
    )


def _capture(call: Callable[[], Any]) -> Any:
    """Retain unexpected candidate/control exceptions as failed observations."""
    try:
        return normalized(call())
    except Exception as exc:
        # The error is evidence, not a matched output, and cannot qualify.
        return {"exception": type(exc).__name__, "message": str(exc)[:500]}


def _failed(value: Any) -> bool:
    return isinstance(value, dict) and "exception" in value


def _projection(engine: ReconciledCooperation, case: dict[str, Any]) -> dict[str, Any]:
    meaning = engine.interpret(case["source"])
    output = (
        asdict(render_findings_v2(engine, meaning, case["records"]))
        if "records" in case
        else engine.produce(meaning)
    )
    return normalized({"meaning": asdict(meaning), "output": output})


def _aliases(snapshot: ResourceSnapshot) -> dict[str, tuple[str, str]]:
    result = {
        alias: (concept, aliases[0]) for concept, aliases in snapshot.entries for alias in aliases
    }
    if len(result) > 64 or any(len(alias) > 100 for alias in result):
        raise QualificationError("alias experiment bound exceeded")
    return result


def evaluate(parent_raw: bytes, candidate_raw: bytes, *, rollback: bool = False) -> dict[str, Any]:
    """Execute the actual candidate and retain complete bounded observations.

    No activation, signing, or policy change occurs here. Expected baseline
    projections are the current parent's outputs, plus explicit frozen controls.
    """
    if type(rollback) is not bool:
        raise QualificationError("invalid qualification mode")
    plans = _plans()
    parent, candidate = ResourceSnapshot.parse(parent_raw), ResourceSnapshot.parse(candidate_raw)
    previous_aliases, candidate_aliases = _aliases(parent), _aliases(candidate)
    corpus = plans["tgse/polarity-work-reconciliation-plan.json"]
    cases = corpus["cases"] + corpus["reports"]
    structural_cases = plans["tgse/structural-boundary-plan.json"]["cases"]
    fixed_cases = plans["tgse/structural-scope-resource-plan.json"]["cases"]
    if (len(cases), len(structural_cases), len(fixed_cases)) != (100, 18, 24):
        raise QualificationError("unexpected frozen case inventory")
    comparisons, aliases, structural, fixed = [], [], [], []
    with EnglishSupport() as support:
        for case in cases:
            before = _capture(lambda: _projection(ReconciledCooperation(parent, support), case))
            after = _capture(lambda: _projection(ReconciledCooperation(candidate, support), case))
            comparisons.append(
                {
                    "case": case,
                    "expected_parent": before,
                    "observed_candidate": after,
                    "matched": not (_failed(before) or _failed(after)) and before == after,
                }
            )
        for alias, (concept, expression) in sorted(candidate_aliases.items()):
            source = f"Find 2 {alias} in Dallas. Do not contact anyone."
            old = ReconciledCooperation(parent, support)
            new = ReconciledCooperation(candidate, support)
            before = _capture(lambda: _projection(old, {"source": source}))
            after = _capture(lambda: _projection(new, {"source": source}))
            expected = f"Research 2 {expression} in Dallas. Do not contact anyone."
            # Do not treat a candidate exception as a valid abstention.
            meaning = after.get("meaning")
            roundtrip = (
                _capture(lambda: asdict(new.interpret(after["output"])))
                if after.get("output")
                else None
            )
            expected_objective = {
                "concept": concept,
                "quantity": 2,
                "relation": "in",
                "location": "Dallas",
                "restrictions": ["no_contact"],
                "tentative": False,
                "exclusions": [],
                "exclusion_residuals": [],
            }
            roundtrip_ok = bool(
                roundtrip
                and meaning
                and not _failed(roundtrip)
                and roundtrip["objectives"] == meaning["objectives"]
                and roundtrip["global_restrictions"] == meaning["global_restrictions"]
                and not roundtrip["issues"]
            )
            matched = (
                not (_failed(before) or _failed(after))
                and after.get("output") == expected
                and meaning is not None
                and meaning["objectives"] == [expected_objective]
                and meaning["global_restrictions"] == ["no_contact"]
                and not meaning["issues"]
                and roundtrip_ok
                and (rollback or alias in previous_aliases or before.get("output") is None)
            )
            aliases.append(
                {
                    "alias": alias,
                    "source": source,
                    "expected_concept": concept,
                    "expected_directive": expected,
                    "expected_objective": expected_objective,
                    "expected_global_restrictions": ["no_contact"],
                    "parent": before,
                    "candidate": after,
                    "roundtrip": roundtrip,
                    "matched": matched,
                }
            )
        removed = []
        for alias in sorted(previous_aliases.keys() - candidate_aliases.keys()):
            source = f"Find 2 {alias} in Dallas. Do not contact anyone."
            after = _capture(
                lambda: _projection(ReconciledCooperation(candidate, support), {"source": source})
            )
            removed.append(
                {
                    "alias": alias,
                    "source": source,
                    "candidate": after,
                    "expected_output": None,
                    "matched": rollback and not _failed(after) and after.get("output") is None,
                }
            )
    for case in structural_cases:
        with EnglishSupport() as support:
            actual = _capture(
                lambda: probe(case["id"], ReconciledCooperation(candidate, support), support)
            )
            structural.append(
                {
                    **case,
                    "actual": actual,
                    "matched": not _failed(actual) and actual == case["expected"],
                }
            )
    for case in fixed_cases:
        actual = _capture(lambda: additional_probe(case))
        fixed.append(
            {
                **case,
                "actual": actual,
                "matched": not _failed(actual) and actual == case["expected"],
            }
        )
    reference_raw = (ROOT / "resources/semantic-reference-v1.json").read_bytes()
    if digest(reference_raw) != "d108e26d78cdebf244963a064a47aeb6c7bba0375d0004aec7f2cbda9469c5fc":
        raise QualificationError("semantic reference identity mismatch")
    reference = json.loads(reference_raw)["aliases"]
    semantic = [
        {
            "alias": alias,
            "proposed": concept,
            "expected": reference.get(alias),
            "matched": reference.get(alias) == concept,
        }
        for alias, (concept, _) in sorted(candidate_aliases.items())
        if alias not in previous_aliases or previous_aliases[alias][0] != concept
    ]
    scope = _alias_scope(parent, candidate, rollback)
    qualified = scope and all(
        r["matched"] for r in comparisons + aliases + removed + structural + fixed + semantic
    )
    artifact = {
        "schema": "ile-resource-replay-v2",
        "parent_digest": parent.digest,
        "candidate_digest": candidate.digest,
        "rollback": rollback,
        "plan_sha256": PLANS,
        "source_sha256": executable_manifest(),
        "python": platform.python_version(),
        "scope_matched": scope,
        "comparisons": comparisons,
        "alias_controls": aliases,
        "removed_alias_controls": removed,
        "candidate_structural_controls": structural,
        "fixed_relation_resource_controls": fixed,
        "semantic_reference_sha256": digest(reference_raw),
        "semantic_controls": semantic,
        "qualified": qualified,
        "formal_qualification": False,
    }
    if len(canonical(artifact)) > 1_000_000:
        raise QualificationError("qualification artifact exceeds size bound")
    return artifact


def make_evidence(parent_raw: bytes, candidate_raw: bytes, *, rollback: bool = False) -> bytes:
    """Generate the complete artifact for an external reviewer to examine/sign."""
    return canonical(evaluate(parent_raw, candidate_raw, rollback=rollback))


def verify_evidence(
    evidence: bytes,
    parent_raw: bytes,
    candidate_raw: bytes,
    *,
    rollback: bool,
    trusted_manifest: dict[str, str],
) -> None:
    """Reject a signed claim unless actual replay matches every byte and check."""
    if executable_manifest() != trusted_manifest:
        raise QualificationError("installed executable identity changed")
    # Reject cheap malformed / old summary receipts before executing the evaluator.
    try:
        data = json.loads(evidence)
        if (
            not isinstance(data, dict)
            or data.get("schema") != "ile-resource-replay-v2"
            or data.get("qualified") is not True
        ):
            raise QualificationError("full qualified artifact required")
        if data.get("source_sha256") != trusted_manifest or data.get("plan_sha256") != PLANS:
            raise QualificationError("qualification executable or plan identity mismatch")
        if (
            data.get("parent_digest") != digest(parent_raw)
            or data.get("candidate_digest") != digest(candidate_raw)
            or data.get("rollback") is not rollback
        ):
            raise QualificationError("qualification generation binding mismatch")
    except (TypeError, ValueError, RecursionError) as exc:
        raise QualificationError("invalid qualification artifact") from exc
    observed = evaluate(parent_raw, candidate_raw, rollback=rollback)
    if not observed["qualified"] or canonical(observed) != evidence:
        raise QualificationError("qualification replay failed or artifact differs")
