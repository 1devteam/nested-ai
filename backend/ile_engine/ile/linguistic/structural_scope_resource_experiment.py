"""Reproduce structural pass 03 on the recovered pass 02 foundation."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
from typing import Any

from .composition_relations import Relations as LegacyRelations
from .composition_v2_relations import Relations
from .language_cooperation import Quantities
from .scope_compatibility import scoped_resolve
from .linguistic_resources import DEFAULT, NUMBER_WORDS, ResourceSnapshot

ROOT = Path(__file__).resolve().parent
FROZEN = "003b83ec0b4725c06c030979e4e323b8b16423467bc6d0a706d135395a269e1f"


def isolated_resource_load() -> bool:
    """A fresh interpreter must load the resource without operational imports."""
    script = """
import importlib.abc
import sys
class RejectOperational(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith(('backend.ile_engine.ile.linguistic.language_',
                                'backend.ile_engine.ile.linguistic.composition',
                                'backend.ile_engine.ile.linguistic.resource_consumers',
                                'backend.ile_engine.ile.linguistic.english_support',
                                'backend.ile_engine.ile.linguistic.structural_reconciliation')):
            raise ImportError('prohibited operational dependency: ' + fullname)
sys.meta_path.insert(0, RejectOperational())
from backend.ile_engine.ile.linguistic.linguistic_resources import ResourceSnapshot
s = ResourceSnapshot.load()
assert s.version == '0.1.0' and len(s.entries) == 5
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT.parents[3],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if result.returncode:
        raise RuntimeError(result.stderr)
    return True


def normalized(value: Any) -> Any:
    """Convert tuple-valued results to the frozen JSON representation."""
    return json.loads(json.dumps(value))


def additional_probe(case: dict[str, Any]) -> Any:
    kind = case["kind"]
    if kind in ("relation", "legacy"):
        facts = {tuple(k): v for k, v in case["facts"]}
        edges = {tuple(k): tuple(v) for k, v in case["edges"]}
        resolver: Relations | LegacyRelations = (
            Relations(edges) if kind == "relation" else LegacyRelations(edges)
        )
        return normalized(resolver.resolve(tuple(case["key"]), facts, tenant=case["tenant"]))
    if kind == "resource_import":
        return isolated_resource_load()
    if kind == "resource_contract":
        return Quantities().words == NUMBER_WORDS == ResourceSnapshot.load().number_words
    if kind == "invalid_resource":
        data = json.loads(DEFAULT.read_bytes())
        if case["mutation"] == "number_order":
            data["number_words"].reverse()
        elif case["mutation"] == "restriction_verb":
            data["restrictions"]["verbs"].append("pay")
        else:
            raise ValueError("unknown resource mutation")
        try:
            ResourceSnapshot.parse(json.dumps(data).encode())
        except ValueError:
            return "rejected"
        return "accepted"
    if kind == "wrapper":
        a, b = ("a", "one", "field"), ("b", "private", "field")
        direct = Relations({a: b}).resolve(a, {b: "secret"}, tenant="a")
        wrapped = scoped_resolve("a", a, {b: "secret"}, {a: b})
        return normalized(wrapped) if direct == wrapped else {"divergence": True}
    raise ValueError("unknown structural probe")
