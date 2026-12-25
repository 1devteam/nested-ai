"""Exploratory structural controls; probes never mutate the inherited source files."""

from __future__ import annotations

import ast
import json
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any, Callable
from unittest.mock import patch

from .composition_v2_relations import Relations
from .english_support import EnglishSupport, SupportedCooperation
from .findings_v2 import render_findings_v2
from .scope_compatibility import scoped_resolve
from .linguistic_resources import DEFAULT, ResourceSnapshot
from .resource_consumers import ResourceLexicon

ROOT = Path(__file__).resolve().parent

SOURCE = "Find 1 roofers in Dallas."
RECORDS = [
    dict(id="fixture-1", name="Example", category="roofers", city="Dallas", evidence="fixture:1")
]


def revised_snapshot() -> ResourceSnapshot:
    data = json.loads(DEFAULT.read_bytes())
    data["version"] = "0.2.0"
    data["concepts"][0]["aliases"].append("roof installers")
    return ResourceSnapshot.parse(json.dumps(data).encode())


def rejected(call: Callable[[], Any]) -> Any:
    try:
        return call()
    except (ValueError, FrozenInstanceError):
        return "rejected"
    except Exception as exc:
        return {"unexpected_exception": type(exc).__name__, "message": str(exc)}


def probe(case: str, engine: SupportedCooperation, support: EnglishSupport) -> Any:
    if case == "S01":
        return engine.lexicon.convert("roofers", "interpret")
    if case == "S02":
        meaning = engine.interpret(SOURCE)
        output = engine.produce(meaning)
        report = render_findings_v2(engine, meaning, RECORDS)
        calls = [r for r in engine.trace if r["mechanism"] == "lexicon"]
        return bool(
            output
            and report.status == "complete"
            and {r["instance"] for r in calls} == {id(engine.lexicon)}
            and {"digest", "work", "findings"} <= {r["consumer"] for r in calls}
        )
    if case == "S03":
        return rejected(lambda: setattr(engine.snapshot, "version", "9.9.9"))
    if case == "S04":
        before = engine.snapshot.digest
        source = "Find 1 roof installers in Dallas."
        initial = engine.produce(engine.interpret(source))
        try:
            engine.lexicon = ResourceLexicon(revised_snapshot().entries)
        except (ValueError, AttributeError):
            return True
        return (
            initial == engine.produce(engine.interpret(source)) or before != engine.snapshot.digest
        )
    if case == "S05":
        try:
            engine.snapshot = revised_snapshot()
        except (ValueError, AttributeError):
            return True
        return engine.lexicon.entries == engine.snapshot.entries
    if case == "S06":
        return rejected(lambda: engine.quantities.convert(True, "interpret"))
    if case == "S07":
        return rejected(lambda: engine.quantities.convert(1.9, "interpret"))
    if case == "S08":
        return rejected(lambda: engine.lexicon.convert(None, "interpret"))
    if case == "S09":
        return rejected(lambda: engine.restrictions.convert(None, "interpret"))
    if case in ("S10", "S11"):
        a, b = ("a", "company", "name"), ("b", "company", "name")
        facts, edges = {b: "foreign fixture"}, {a: b}
        result = (
            Relations(edges).resolve(a, facts, tenant="a")
            if case == "S10"
            else scoped_resolve("a", a, facts, edges)
        )
        return result[0]["status"]
    if case == "S12":
        support.close()
        return engine.interpret(SOURCE).objectives[0].concept
    if case == "S13":
        meaning = engine.interpret(SOURCE)
        support.close()
        return engine.produce(meaning)
    if case == "S14":
        meaning = engine.interpret(SOURCE)
        with patch.object(engine, "interpret", side_effect=RuntimeError("removed entry point")):
            return render_findings_v2(engine, meaning, RECORDS).status
    if case == "S15":
        # Ablate at construction of an isolated candidate, never replace an active binding.
        with patch(
            f"{__package__}.resource_consumers.ResourceLexicon", return_value=ResourceLexicon(())
        ):
            isolated = type(engine)(engine.snapshot, support)
        meaning = isolated.interpret(SOURCE)
        return "unknown_concept" in meaning.issues and isolated.produce(meaning) is None
    if case == "S16":
        meaning = engine.interpret(SOURCE)
        trace_count = len(engine.support_trace)
        report = render_findings_v2(engine, meaning, RECORDS)
        return (
            report.status == "complete"
            and len(engine.support_trace) == trace_count
            and any(
                r["consumer"] == "findings" and r["instance"] == id(engine.lexicon)
                for r in engine.trace
            )
        )
    if case == "S17":
        from .resource_consumers import ResourceCooperation

        resource_only = ResourceCooperation(revised_snapshot())
        source = "Find 1 roof installers in Dallas."
        return (
            bool(resource_only.produce(resource_only.interpret(source)))
            and engine.produce(engine.interpret(source)) is None
        )
    if case == "S18":
        tree = ast.parse((ROOT / "linguistic_resources.py").read_text())
        return not any(
            isinstance(node, ast.ImportFrom)
            and node.module
            and node.module.startswith("language_cooperation")
            for node in tree.body
        )
    raise ValueError("unknown probe")
