"""Observation-only helpers for synthetic composition cases.

These helpers do not own state, implement domain contracts, or qualify a stage.
Callers supply actual connected operations and independent expected observations.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Callable, Sequence


def canonical(value: Any) -> str:
    """Serialize JSON-compatible synthetic evidence deterministically."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def capture(value: Any) -> Any:
    """Detach recorded evidence from mutable model objects."""
    return json.loads(canonical(value))


@dataclass(frozen=True)
class Probe:
    """An observation and its independently specified expected value."""
    id: str
    observe: Callable[[], Any]
    expected: Any


@dataclass(frozen=True)
class Step:
    """A named component operation and observations of its outcome."""
    id: str
    component: str
    operation: Callable[[], Any]
    probes: tuple[Probe, ...]


def run_case(
    *, case_id: str, seed: int, adapter_revision: str,
    inputs: Any, snapshot: Callable[[], Any], steps: Sequence[Step],
    required_probes: Sequence[str], limitations: Sequence[str],
) -> dict[str, Any]:
    """Execute a mock history and report first divergence without hiding faults.

    A case pass is not a composition-stage pass. The caller owns fixtures,
    deterministic seed use, shared repository wiring and independent oracles.
    """
    if not case_id or not adapter_revision or not steps or not required_probes or not limitations:
        raise ValueError("Missing case metadata, operations, coverage or limitations")
    step_ids = [step.id for step in steps]
    probe_ids = [probe.id for step in steps for probe in step.probes]
    if (any(not step.id or not step.component or not step.probes for step in steps)
            or any(not pid for pid in probe_ids)
            or len(set(step_ids)) != len(step_ids)
            or len(set(probe_ids)) != len(probe_ids)
            or len(set(required_probes)) != len(required_probes)
            or set(probe_ids) != set(required_probes)):
        raise ValueError("Invalid step identity or exact probe coverage")
    initial = capture(snapshot())
    frozen_inputs = capture(inputs)
    trace: list[dict[str, Any]] = []
    divergence = None
    for step in steps:
        row: dict[str, Any] = {
            "step_id": step.id, "component": step.component,
            "before": capture(snapshot()), "probes": [],
        }
        try:
            row["result"] = capture(step.operation())
            for probe in step.probes:
                expected = capture(probe.expected)
                actual = capture(probe.observe())
                passed = canonical(expected) == canonical(actual)
                row["probes"].append({"id": probe.id, "expected": expected,
                                      "actual": actual, "passed": passed})
                if not passed and divergence is None:
                    divergence = {"step_id": step.id, "probe_id": probe.id}
        except Exception as exc:
            row["error"] = {"type": type(exc).__name__, "message": str(exc)}
            if divergence is None:
                divergence = {"step_id": step.id, "probe_id": None}
        row["after"] = capture(snapshot())
        trace.append(row)
        if divergence is not None:
            break
    executed = [p["id"] for row in trace for p in row["probes"]]
    receipt = {
        "schema_version": 1, "evidence_class": "mock",
        "qualification": "CASE_ONLY_NOT_STAGE_PROOF", "case_id": case_id,
        "seed": seed, "adapter_revision": adapter_revision, "inputs": frozen_inputs,
        "initial": initial, "final": capture(snapshot()), "trace": trace,
        "required_probes": list(required_probes),
        "missing_probes": sorted(set(required_probes) - set(executed)),
        "first_divergence": divergence, "limitations": list(limitations),
        "status": "CASE_PASS" if divergence is None else "CASE_FAIL",
    }
    receipt["digest"] = hashlib.sha256(canonical(receipt).encode("utf-8")).hexdigest()
    return receipt
