"""Actual worker process death at four committed boundaries; recover in another process."""

from . import scope  # noqa: F401

import argparse
import asyncio
import json
import os
from pathlib import Path
import signal
import sys
import subprocess
from unittest.mock import patch

from backend.agents.tools.tool_registry import WebSearchTool
from backend.core.execution.identity import fingerprint
from .run import World, T, M

FAULTS = ("after_claim", "after_intent", "after_provider", "after_receipt")


async def child(path, public, boundary, mode):
    world = World(path, mode, reopen=True)

    async def search(tool, query, max_results=5):
        return await world.search(tool, query, max_results)

    with patch.object(WebSearchTool, "execute", search):
        await world.one(public, boundary)
    # Durably written boundary marker is observational, never used by recovery.
    (path / "interruption.json").write_text(
        json.dumps(
            {
                "boundary": boundary,
                "state": world.repo.snapshot(),
                "calls": world.calls,
            },
            indent=2,
        )
    )
    os.kill(os.getpid(), signal.SIGKILL)


async def run(out):
    out.mkdir(parents=True, exist_ok=False)
    results = []
    for mode in ("scan", "event"):
        for boundary in FAULTS:
            path = out / (mode + "-" + boundary)
            w = World(path, mode)
            original = await w.submit()
            public = original["id"]
            await w.close()
            process = await asyncio.to_thread(
                subprocess.run,
                [
                    sys.executable,
                    "-m",
                    "simulations.scale02.process_probe",
                    "--child",
                    str(path),
                    "--public",
                    public,
                    "--boundary",
                    boundary,
                    "--mode",
                    mode,
                ],
                capture_output=True,
                text=True,
                timeout=90,
            )
            (path / "child.log").write_text(process.stdout + process.stderr)
            w = World(path, mode, reopen=True)
            w.restart(6)

            async def search(tool, query, max_results=5):
                return await w.search(tool, query, max_results)

            status = "PASS"
            error = None
            try:
                w.check("actual SIGKILL", process.returncode, -signal.SIGKILL)
                mark = json.loads((path / "interruption.json").read_text())
                with patch.object(WebSearchTool, "execute", search):
                    await w.drain()
                r = await w.req("GET", M + "/" + public)
                unknown = boundary == "after_intent"
                w.check("final status", r["status"], "paused" if unknown else "completed")
                w.check(
                    "provider call total",
                    len(mark["calls"]) + len(w.calls),
                    0 if unknown else 1,
                )
                w.check("paper balance", w.cash(), 50000 if unknown else 49975)
                w.check("reserved", w.reserved(), 100 if unknown else 0)
            except Exception as exc:
                status = "FAIL"
                error = repr(exc)
            result = {
                "mode": mode,
                "boundary": boundary,
                "status": status,
                "error": error,
                "checks": w.checks,
                "state_digest": fingerprint(w.repo.snapshot()),
            }
            (path / "receipt.json").write_text(json.dumps(result, indent=2))
            results.append(result)
            print(mode, boundary, status, flush=True)
            await w.close()
    (out / "summary.json").write_text(json.dumps(results, indent=2))
    return 0 if all(r["status"] == "PASS" for r in results) else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path)
    p.add_argument("--child", type=Path)
    p.add_argument("--public")
    p.add_argument("--boundary", choices=FAULTS)
    p.add_argument("--mode", choices=("scan", "event"))
    a = p.parse_args()
    if a.child:
        asyncio.run(child(a.child, a.public, a.boundary, a.mode))
    else:
        raise SystemExit(asyncio.run(run(a.out)))
