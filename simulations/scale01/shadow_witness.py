"""Reuse exact frozen Shadow-012 call observer; it never participates in state writes."""

import argparse, asyncio, gzip, importlib.util, json, sys
from pathlib import Path
from .run import main

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--shadow", type=Path, required=True)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)
    spec = importlib.util.spec_from_file_location("shadow012", a.shadow)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = Path(__file__).resolve().parents[2]
    with gzip.open(a.out / "call-trace.jsonl.gz", "wt", encoding="utf-8") as stream:
        observer = module.Shadow(root, stream)
        sys.setprofile(observer.observe)
        try:
            failed = asyncio.run(main(a.out / "traced", ["partitioned"], [7, 22, 28]))
        finally:
            sys.setprofile(None)
    summary = {
        "calls": observer.calls,
        "completed": observer.completed,
        "errors": observer.errors,
        "dropped": observer.dropped,
        "remaining_active": len(observer.active),
        "lineage_objects": len(observer.lineage.objects),
        "omitted_identity": observer.lineage.omitted,
        "counts": [
            {"file": k[0], "function": k[1], "calls": v} for k, v in observer.counts.most_common()
        ],
        "failed": failed,
        "scope": "main-thread call segments only, synthetic source values, no runtime authority",
    }
    (a.out / "shadow-summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps({k: v for k, v in summary.items() if k != "counts"}))
    sys.exit(bool(failed or observer.errors))
