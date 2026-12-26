"""Concurrent actual authenticated ingress and native worker delivery comparison."""

from . import scope  # noqa:F401
import argparse
import asyncio
import json
from pathlib import Path
import time
from unittest.mock import patch
from backend.agents.tools.tool_registry import WebSearchTool
from backend.core.execution.identity import fingerprint
from backend.ile_engine.sql_store import SQLAlchemyObservationStore
from .run import World, T, B, U, V, GOAL, OTHER, M


async def one(path, mode, n):
    w = World(path, mode)

    async def search(tool, query, max_results=5):
        return await w.search(tool, query, max_results)

    # Sequential admissions per tenant, two clients concurrently and four competing workers.
    t0 = time.perf_counter()

    async def ingress(user, count):
        goals = [
            GOAL,
            OTHER,
            "Find 1 HVAC companies in Houston. Do not contact anyone.",
            "Find 4 roofers in Fort Worth. Do not contact anyone.",
        ]
        return [
            await w.submit(goals[i % len(goals)], user=user, token=f"scale-{i}")
            for i in range(count)
        ]

    a, b = await asyncio.gather(ingress(U, n // 2), ingress(V, n // 2))
    t1 = time.perf_counter()
    with patch.object(WebSearchTool, "execute", search):
        await asyncio.gather(*(w.rt.drain(worker="worker", mode=mode) for _ in range(4)))
        # Replay catches up independent observer if the lightweight SQLite store contended.
        await w.rt.drain(mode=mode)
    elapsed = time.perf_counter() - t1
    for user, records, t in [(U, a, T), (V, b, B)]:
        for r in records:
            result = await w.completed(r["id"], user)
            assert all(x.startswith(t + "-") for x in result["result"]["artifacts"][0]["ids"])
        w.check("single charge per command", w.cash(t), 50000 - 25 * len(records))
        w.check("no liability", w.reserved(t), 0)
        ledger = await SQLAlchemyObservationStore(w.sessions, t).snapshot()
        w.check(
            "all verified outcomes retained",
            len([r for r in ledger.observations if r.origin == "independent-fixture-delivery"]),
            len(records),
        )
    w.check("each command exactly one external fixture lookup", len(w.calls), n)
    state = w.repo.snapshot()
    r = {
        "mode": mode,
        "status": "PASS",
        "commands": len(state["commands"]),
        "receipts": len(state["receipts"]),
        "worker_coroutines": 4,
        "tenants": 2,
        "ingress_seconds": t1 - t0,
        "worker_seconds": elapsed,
        "cash": [w.cash(T), w.cash(B)],
        "state_digest": fingerprint(state),
        "checks": w.checks,
        "observer_pending": sum("observation_pending" in v for v in w.rt.trace),
    }
    (path / "receipt.json").write_text(json.dumps(r, indent=2))
    await w.close()
    return r


async def run(out, n):
    out.mkdir(parents=True, exist_ok=False)
    result = []
    for mode in ("scan", "event"):
        r = await one(out / mode, mode, n)
        result.append(r)
        print(json.dumps({k: v for k, v in r.items() if k != "checks"}), flush=True)
    # Different claim interleavings may produce different event order, but command
    # version history is per-command and worker identity is canonical for comparison.
    assert result[0]["state_digest"] == result[1]["state_digest"]
    (out / "summary.json").write_text(json.dumps(result, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--count", type=int, default=32)
    a = p.parse_args()
    assert a.count > 0 and a.count % 2 == 0
    asyncio.run(run(a.out, a.count))
