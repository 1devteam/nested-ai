"""Exact frozen Shadow observes, never authorizes, actual API/worker histories."""

from . import scope  # noqa:F401
import argparse, asyncio, gzip, importlib.util, json, sys
from pathlib import Path
from unittest.mock import patch
from backend.core.execution.identity import fingerprint
from backend.agents.tools.tool_registry import WebSearchTool
from .run import World, scenario


async def run(out, observer):
    results = []
    for i in (3, 13, 26, 30):
        w = World(out / f"H{i:02d}", "event")

        async def search(tool, query, max_results=5):
            return await w.search(tool, query, max_results)

        with patch.object(WebSearchTool, "execute", search):
            sys.setprofile(observer.observe)
            try:
                await scenario(w, i)
            finally:
                sys.setprofile(None)
        r = {
            "case": i,
            "status": "PASS",
            "checks": w.checks,
            "state_digest": fingerprint(w.repo.snapshot()),
        }
        (w.path / "receipt.json").write_text(json.dumps(r, indent=2))
        results.append(r)
        await w.close()
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--shadow", type=Path, required=True)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)
    spec = importlib.util.spec_from_file_location("shadow012", a.shadow)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with gzip.open(a.out / "call-trace.jsonl.gz", "wt", encoding="utf-8") as stream:
        observer = module.Shadow(Path(__file__).resolve().parents[2], stream)
        receipts = asyncio.run(run(a.out, observer))
    summary = {
        "calls": observer.calls,
        "completed": observer.completed,
        "errors": observer.errors,
        "dropped": observer.dropped,
        "remaining_active": len(observer.active),
        "lineage_objects": len(observer.lineage.objects),
        "omitted_identity": observer.lineage.omitted,
        "receipts": receipts,
    }
    (a.out / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps({k: v for k, v in summary.items() if k != "receipts"}))
    assert not observer.errors
