"""Independent timing and evidence collection; no model mutation or policy decisions."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from time import perf_counter_ns
from typing import Any, Callable

from composition_helper import canonical


def measure(label: str, case_id: str, operation: Callable[[], Any]) -> dict:
    """Observe a call including actual client round-trip time and any exception."""
    start = perf_counter_ns()
    try:
        result = operation()
        return {"operation": label, "case_id": case_id, "elapsed_ns": perf_counter_ns()-start,
                "result": result, "error": None}
    except Exception as exc:
        return {"operation": label, "case_id": case_id, "elapsed_ns": perf_counter_ns()-start,
                "result": None, "error": {"type": type(exc).__name__, "message": str(exc)}}


def summarize(rows: list[dict]) -> dict:
    """Nearest-rank latency statistics, retaining every failed observation."""
    if not rows:
        raise ValueError("Empty measurement set")
    values = sorted(row["elapsed_ns"] for row in rows)
    def quantile(q: float) -> float:
        return values[math.ceil(q*len(values))-1]/1_000_000
    return {"count": len(rows), "errors": sum(row["error"] is not None for row in rows),
            "p50_ms": quantile(.5), "p95_ms": quantile(.95), "p99_ms": quantile(.99),
            "max_ms": values[-1]/1_000_000}


def write_receipt(path: Path, body: dict) -> None:
    """Publish immutable-by-convention evidence with a canonical payload digest."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(body)
    payload["sha256"] = hashlib.sha256(canonical(body).encode()).hexdigest()
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True)+"\n", encoding="utf-8")
    temporary.replace(path)
