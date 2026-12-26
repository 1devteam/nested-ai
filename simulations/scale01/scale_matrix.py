"""128 child nodes, four tenants and four concurrent clients, same two candidates."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter_ns
import argparse, json, statistics
from backend.core.execution.repository import SQLiteCandidate
from backend.core.execution.lifecycle import Admission, Grant, Lifecycle, fingerprint
from backend.core.execution.workforce import Workforce
from backend.economy.treasury.paper import PaperTreasury
from .provider import FixtureProvider


def run(out):
    out.mkdir(parents=True, exist_ok=False)
    results = []
    for mode in ("aggregate", "partitioned"):
        path = out / mode
        path.mkdir()
        provider = FixtureProvider(path / "provider.sqlite")
        repo = SQLiteCandidate(path / "state.sqlite", mode, provider)

        def tenant_work(n):
            tenant = f"tenant-{n}"
            principal = "fixture"
            worker = f"worker-{n}"
            a = Admission(repo)
            w = Workforce(repo)
            life = Lifecycle(repo)
            timings = []

            def grant(i):
                return Grant(tenant, principal, fingerprint(i), 99)

            assert repo.transact(
                lambda db: PaperTreasury.genesis(db, tenant, 1000), scope=("paper", tenant)
            )
            tasks = [
                {
                    "id": f"t{i}",
                    "role": "researcher",
                    "goal": f"fixture {i}",
                    "deps": [] if i == 0 else [f"t{i-1}"],
                    "cap": 100,
                }
                for i in range(32)
            ]
            pi = w.parent_intent(tasks, 3200, 90, paper=True)
            parent = a.submit(tenant, principal, "parent", pi, grant(pi))
            assert w.attach(parent, tenant, principal, tasks, 3200)
            pg = life.claim(parent, tenant, worker)
            for task in tasks:
                start = perf_counter_ns()
                i = w.proposal(parent, task["id"])
                k = w.dispatch(parent, task["id"], tenant, principal, grant(i))
                g = life.claim(k, tenant, worker)
                assert life.effect(k, worker, g, "work", i["effects"]["work"])
                p = provider.issue(
                    tenant, principal, k, g, "work", i["effects"]["work"], {"ok": True}, 30
                )
                assert life.receipt(k, worker, g, "work", p.provider_id, p.outcome, p.digest)
                assert life.finish(k, worker, g, fingerprint({"work": p.artifact}), True)
                timings.append(perf_counter_ns() - start)
            assert w.finish(parent, tenant, principal, worker, pg)
            snap = repo.tenant_snapshot(tenant)
            assert (
                PaperTreasury.balance(snap, tenant) == 49040
                and PaperTreasury.reserved(snap, tenant) == 0
                and len(snap["commands"]) == 33
            )
            return timings

        start = perf_counter_ns()
        with ThreadPoolExecutor(max_workers=4) as pool:
            durations = [x for rows in pool.map(tenant_work, range(4)) for x in rows]
        total = perf_counter_ns() - start
        state = repo.snapshot()
        assert len(state["commands"]) == 132 and all(
            row["state"] == "succeeded" for row in state["commands"].values()
        )
        assert len(state["proofs"]) == 128
        row = {
            "mode": mode,
            "nodes": 128,
            "tenants": 4,
            "clients": 4,
            "commands": 132,
            "verified_receipts": 128,
            "total_cash_cents": sum(PaperTreasury.balance(state, f"tenant-{n}") for n in range(4)),
            "elapsed_ms": total / 1e6,
            "median_node_ms": statistics.median(durations) / 1e6,
            "p95_node_ms": sorted(durations)[int(0.95 * len(durations)) - 1] / 1e6,
            "state_digest": fingerprint(state),
            "status": "PASS",
        }
        results.append(row)
        print(json.dumps(row), flush=True)
    assert results[0]["state_digest"] == results[1]["state_digest"]
    (out / "summary.json").write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    run(a.out)
