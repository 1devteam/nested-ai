"""One operator entrypoint over existing native TGSE runner, Shadow and GRAFT+.

Reusing previously completed stages is explicit, and every artifact is
revalidated. A failed stage is not treated as successful evidence.
"""

from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import copy
import tempfile
import shutil
from .intelligence_evidence import (
    read,
    write,
    require,
    checked_run,
    compare_pair,
    lineage,
    validate_checkpoint,
    digest,
    verify_intervention,
    compare_terms,
    EvidenceError,
)
from .shadow_graft import align

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


def verify_graft_pin(root, pin):
    for item in pin["files"]:
        data = (root / item["path"]).read_bytes()
        sha = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
        require(sha == item["git_blob"], "GRAFT pinned source differs: " + item["path"])
    return len(pin["files"])


def pressure_summary(path):
    receipt, state = checked_run(path)
    records = read(path / "reasoning-pressure.json")
    expected = (
        [(0, "baseline")]
        + [
            (n, s)
            for n in (16, 48, 96, 192, 384)
            for s in ("disconnected", "one_way", "relevant", "recovered")
        ]
        + [
            (384, "external_explicit_correction"),
            (384, "correction_recovered"),
            (384, "restart_recovered"),
        ]
    )
    require(
        [(x["tier"], x["stage"]) for x in records] == expected,
        "pressure ladder incomplete/out of order",
    )
    for row in records:
        stage = row["stage"]
        q = row["qualification"]
        if stage == "relevant":
            require(
                q["mode"] == ("indeterminate" if row["focused"]["truncated"] else "qualified"),
                "relevant stage mislabeled",
            )
        elif stage == "external_explicit_correction":
            require(q["mode"] == "unqualified", "explicit external correction ignored")
        else:
            require(
                q["mode"] == "qualified" and not row["focused"]["truncated"],
                "unrelated/recovered proof lost",
            )
    before = validate_checkpoint(read(path / "checkpoint-pressure-before.json"))
    after = validate_checkpoint(read(path / "checkpoint-pressure-after.json"))
    require(
        before["state"] == after["state"] and before["authority"] == after["authority"],
        "pressure mutated actual state or authority",
    )
    global_threshold = next(
        (x["tier"] for x in records if x["stage"] == "disconnected" and x["whole"]["truncated"]),
        None,
    )
    relevant_threshold = next(
        (x["tier"] for x in records if x["stage"] == "relevant" and x["focused"]["truncated"]), None
    )
    require(
        global_threshold is not None and relevant_threshold is not None,
        "pressure range never challenged limits",
    )
    return {
        "status": "qualified",
        "stages": len(records),
        "native_checks": len(receipt["checks"]),
        "global_first_tested_cutoff": global_threshold,
        "relevant_first_tested_cutoff": relevant_threshold,
        "unrelated_proof_preserved_to_tier": 384,
        "cash_unchanged_cents": after["cash_cents"],
        "records": records,
        "threshold_scope": "first observed tested tier; not an exact universal capacity limit",
    }


def artifact_negative_controls(warm, cold, graft, shadow, plan):
    """Alter copies of the actual evidence; each forgery must be refused."""
    results = []

    def reject(label, run):
        try:
            run()
        except (EvidenceError, ValueError, KeyError) as exc:
            results.append({"control": label, "rejected": True, "reason": str(exc)})
        else:
            raise EvidenceError("negative control admitted: " + label)

    before = read(cold / "checkpoint-before.json")
    after = read(cold / "checkpoint-after.json")
    actual = read(cold / "milestone.json")["initial_use"]["identity"]
    reject("wrong intervention", lambda: verify_intervention(before, after, []))
    tampered = copy.deepcopy(after)
    tampered["authority"]["fixture_governance"]["invented_permission"] = True
    tampered["digests"]["authority"] = digest(tampered["authority"])
    reject(
        "changed authority with matching digest",
        lambda: verify_intervention(before, tampered, [actual]),
    )
    wterms = read(warm / "source-terms.json")
    cterms = read(cold / "source-terms.json")
    wr = read(warm / "receipt.json")
    cr = read(cold / "receipt.json")
    bad = copy.deepcopy(cterms)
    bad[0]["lead_id"] = "unverified-identity"
    reject("forged fresh identity", lambda: compare_terms(wterms, bad, wr, cr))
    bad = copy.deepcopy(cterms)
    bad[0]["collectible_cents"] += 1
    reject("changed opportunity price", lambda: compare_terms(wterms, bad, wr, cr))
    with tempfile.TemporaryDirectory(prefix="tgse-instrument-negative-") as td:
        root = Path(td)
        f = root / "use"
        f.mkdir()
        for name in ("state.json", "receipt.json", "database-readback.sql", "further-proof.json"):
            source = warm / name
            if source.exists():
                shutil.copy2(source, f / name)
        state = read(f / "state.json")
        use = read(warm / "further-proof.json")["deep_use"]
        key = use["context"][0]
        state["commands"][key]["intent"]["metadata"]["qualification"]["required_proof"][
            "dependencies"
        ].pop()
        write(f / "state.json", state)
        rr = read(f / "receipt.json")
        rr["state_digest"] = digest(state)
        write(f / "receipt.json", rr)
        reject(
            "forged committed proof even with recomputed state digest",
            lambda: lineage(f, plan["tenant"]),
        )
        g = root / "graft"
        g.mkdir()
        gr = read(graft / "graft-plus-receipt.json")
        gr["subject_sha"] = "wrong"
        write(g / "graft-plus-receipt.json", gr)
        reject("wrong GRAFT revision", lambda: align(ROOT, g, shadow))
        sh = root / "shadow"
        shutil.copytree(shadow, sh)
        first = next(sh.glob("summary-*.json"))
        summary = read(first)
        summary["dropped"] += 1
        write(first, summary)
        reject("incomplete Shadow trace", lambda: align(ROOT, graft, sh))
    return results


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--graft-root", type=Path, required=True)
    p.add_argument("--pair", type=Path, help="Explicit existing pair output root")
    p.add_argument("--pressure", type=Path, help="Explicit existing native ladder case directory")
    p.add_argument("--shadow", type=Path, help="Explicit existing Shadow metadata directory")
    p.add_argument(
        "--trace-case", type=Path, help="Native traced case directory corresponding to --shadow"
    )
    p.add_argument(
        "--graft-pack", type=Path, help="Explicit existing GRAFT pack, must match source SHA"
    )
    for n in ("pgbin", "pgshare", "natsbin", "library-path"):
        p.add_argument("--" + n, type=Path)
    a = p.parse_args()
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    require(
        bool(a.shadow) == bool(a.trace_case),
        "reuse Shadow and corresponding runtime receipt together",
    )
    plan = read(ROOT / "simulations/a1r13/causal-plan.json")
    pin = read(HERE / "graft-pin.json")
    require(verify_graft_pin(a.graft_root, pin) == len(pin["files"]), "instrument pin incomplete")
    source = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    tree = subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=ROOT, text=True).strip()
    require(
        subprocess.check_output(
            ["git", "diff", "--name-only", plan["reference"], "HEAD", "--", "backend"],
            cwd=ROOT,
            text=True,
        ).strip()
        == "",
        "campaign subject changed application relative to selected reference",
    )
    require(
        not subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True).strip(),
        "campaign requires exact clean source",
    )
    write(
        out / "campaign-plan.json",
        {
            "plan": plan,
            "plan_sha256": digest(plan),
            "subject_sha": source,
            "tree": tree,
            "graft_pin": pin["revision"],
            "reused": {
                "pair": str(a.pair) if a.pair else None,
                "pressure": str(a.pressure) if a.pressure else None,
                "graft": str(a.graft_pack) if a.graft_pack else None,
                "trace": str(a.trace_case) if a.trace_case else None,
            },
        },
    )
    prior = out / "prior"
    prior.mkdir()
    write(prior / "summary.json", [])
    stages = []
    stage_jobs = []

    def native(module, cases, label, trace=None):
        args = [
            sys.executable,
            "-m",
            module,
            "--out",
            str(out / label),
            "--services",
            str(out / (label + "-services")),
            "--prior",
            str(prior),
            "--cases",
            *map(str, cases),
        ]
        for flag in ("pgbin", "pgshare", "natsbin", "library_path"):
            value = getattr(a, flag)
            require(value is not None, "native dependencies not supplied")
            args.extend(["--" + flag.replace("_", "-"), str(value.resolve())])
        env = os.environ.copy()
        if trace:
            env.update(
                TGSE_R4_SHADOW_ENTRY=str(ROOT / "simulations/a1r5/shadow_entry.py"),
                R5_SHADOW_OUTPUT=str(trace),
            )
        stage_jobs.append((label, args, env))

    pair = a.pair.resolve() if a.pair else out / "pair"
    pressure = a.pressure.resolve() if a.pressure else out / "pressure" / "H281"
    shadow = a.shadow.resolve() if a.shadow else out / "shadow"
    trace_case = a.trace_case.resolve() if a.trace_case else out / "trace" / "H279"
    graft = a.graft_pack.resolve() if a.graft_pack else out / "graft"
    if not a.pair:
        native("simulations.a1r13.run", [plan["warm_case"], plan["ablated_case"]], "pair")
    if not a.pressure:
        native("simulations.scale04.intelligence_pressure", [281], "pressure")
    if not a.shadow:
        native("simulations.a1r13.run", [279], "trace", shadow)
    if not a.graft_pack:
        stage_jobs.append(
            (
                "graft",
                [
                    sys.executable,
                    "-m",
                    "graft_plus",
                    "reconstruct",
                    "--subject",
                    str(ROOT),
                    "--out",
                    str(graft),
                    "--base-ref",
                    plan["reference"],
                    "--head-ref",
                    source,
                ],
                os.environ.copy() | {"PYTHONPATH": str(a.graft_root.resolve() / "src")},
            )
        )

    def run(job):
        label, args, env = job
        with (out / (label + ".log")).open("wb") as log:
            code = subprocess.run(
                args, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT
            ).returncode
        return {"stage": label, "exit": code}

    with ThreadPoolExecutor(max_workers=3) as pool:
        for result in pool.map(run, stage_jobs):
            stages.append(result)
            write(out / "stage-results.json", stages)
    require(all(r["exit"] == 0 for r in stages), "one or more native stages failed")
    warm = pair / f"H{plan['warm_case']}"
    cold = pair / f"H{plan['ablated_case']}"
    result = compare_pair(warm, cold, plan)
    write(out / "causal-comparison.json", result)
    for name, path in (("warm", warm), ("ablated", cold)):
        write(out / ("lineage-" + name + ".json"), lineage(path, plan["tenant"]))
    write(out / "pressure-summary.json", pressure_summary(pressure))
    checked_run(trace_case)
    write(out / "shadow-graft-map.json", align(ROOT, graft, shadow))
    write(
        out / "negative-controls.json", artifact_negative_controls(warm, cold, graft, shadow, plan)
    )
    write(
        out / "campaign-result.json",
        {
            "status": "qualified_instrument",
            "source_sha": source,
            "tree": tree,
            "stages": stages,
            "artifact_roots": {
                "pair": str(pair),
                "pressure": str(pressure),
                "graft": str(graft),
                "trace_case": str(trace_case),
                "shadow": str(shadow),
            },
            "boundary": "selected isolated fixture intelligence qualification, not production approval",
        },
    )
    print("TGSE intelligence campaign instrument qualified")


if __name__ == "__main__":
    main()
