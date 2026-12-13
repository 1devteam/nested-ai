"""Run bounded source-derived contract models and reconcile receipts."""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temp.replace(path)


def load_manifest() -> dict:
    manifest = read_json(ROOT / "manifest.json")
    contracts = read_json(ROOT / "contracts.json")["contracts"]
    ids = [s["id"] for s in manifest["sections"]]
    cases = [i for s in manifest["sections"] for i in s["scenario_ids"]]
    if len(ids) != len(set(ids)) or len(cases) != len(set(cases)):
        raise ValueError("Duplicate section or scenario")
    if any(c not in contracts for s in manifest["sections"] for c in s["contracts"]):
        raise ValueError("Unknown contract")
    return manifest


def fingerprints(spec: dict) -> dict:
    return {str(p.relative_to(ROOT)): digest(p) for p in (
        ROOT / "manifest.json", ROOT / "contracts.json",
        ROOT / "run.py", ROOT / "sections" / (spec["id"] + ".json"),
        ROOT / "sections" / (spec["module"] + ".py"),
    )}


def run_section(spec: dict, manifest: dict, output: Path) -> dict:
    """Load only one section's cases and evaluator."""
    cases = read_json(ROOT / "sections" / (spec["id"] + ".json"))
    if [c["id"] for c in cases] != spec["scenario_ids"]:
        raise ValueError("Scenario identity mismatch")
    model = importlib.import_module("sections." + spec["module"])
    rows = []
    for case in cases:
        current = model.evaluate(case["kind"], case["inputs"], False)
        narrow = model.evaluate(case["kind"], case["inputs"], True)
        expected = case["expected"]
        rows.append({**case, "current": current, "narrow": narrow,
                     "current_matches": current == expected,
                     "narrow_matches": narrow == expected,
                     "first_divergence": None if current == expected else spec["anchors"][0]})
    receipt = {"schema_version": 1, "evidence_class": "source_model",
               "source_sha": manifest["source_sha"], "authority_sha": manifest["authority_sha"],
               "section": spec, "fingerprints": fingerprints(spec), "rows": rows}
    write_json(output / (spec["id"] + ".json"), receipt)
    print(spec["id"], len(rows), "scenarios")
    return receipt


def reconcile(manifest: dict, output: Path) -> dict:
    """Consume receipts only; do not rerun section evaluators."""
    rows = []
    missing = []
    invalid = []
    contract_sections: dict[str, list[str]] = {}
    for spec in manifest["sections"]:
        section_id = spec["id"]
        path = output / (section_id + ".json")
        if not path.exists():
            missing.append(section_id)
            continue
        try:
            receipt = read_json(path)
            valid = (receipt["schema_version"] == 1
                     and receipt["evidence_class"] == "source_model"
                     and receipt["source_sha"] == manifest["source_sha"]
                     and receipt["authority_sha"] == manifest["authority_sha"]
                     and receipt["section"] == spec
                     and receipt["fingerprints"] == fingerprints(spec)
                     and [r["id"] for r in receipt["rows"]] == spec["scenario_ids"]
                     and all(r["current_matches"] == (r["current"] == r["expected"])
                             and r["narrow_matches"] == (r["narrow"] == r["expected"])
                             for r in receipt["rows"]))
        except (OSError, ValueError, KeyError, TypeError):
            valid = False
        if not valid:
            invalid.append(section_id)
            continue
        rows.extend(receipt["rows"])
        for contract in spec["contracts"]:
            contract_sections.setdefault(contract, []).append(section_id)
    summary = {"schema_version": 1, "evidence_class": "source_model",
               "source_sha": manifest["source_sha"], "authority_sha": manifest["authority_sha"],
               "status": "INCOMPLETE" if missing or invalid else "COMPLETE_MODEL",
               "missing_sections": missing, "invalid_sections": invalid,
               "scenarios": len(rows), "current_matches": sum(r["current_matches"] for r in rows),
               "narrow_matches": sum(r["narrow_matches"] for r in rows),
               "unresolved": [r["id"] for r in rows if not r["narrow_matches"]],
               "shared_contracts": {k: v for k, v in contract_sections.items() if len(v) > 1},
               "qualification": "NOT_RUNTIME_PROOF"}
    write_json(output / "SIM-08.json", summary)
    print(json.dumps(summary, indent=2))
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--section", choices=[f"SIM-{i:02}" for i in range(1, 9)])
    group.add_argument("--all", action="store_true")
    group.add_argument("--reconcile", action="store_true")
    parser.add_argument("--output", type=Path, default=ROOT / "results")
    args = parser.parse_args()
    manifest = load_manifest()
    if args.all:
        for spec in manifest["sections"]:
            run_section(spec, manifest, args.output)
    elif args.section and args.section != "SIM-08":
        run_section(next(s for s in manifest["sections"] if s["id"] == args.section),
                    manifest, args.output)
        return 0
    summary = reconcile(manifest, args.output)
    return 0 if summary["status"] == "COMPLETE_MODEL" else 2


if __name__ == "__main__":
    raise SystemExit(main())
