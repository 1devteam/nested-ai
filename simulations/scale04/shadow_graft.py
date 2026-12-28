"""Join Shadow call-segments to exact GRAFT+ source anchors, not semantic authority."""

from __future__ import annotations
import argparse, ast
from collections import Counter
from pathlib import Path
import json, subprocess
from .intelligence_evidence import require, read, write


def anchors(subject, graph):
    index = {}
    trees = {}
    for n in graph["nodes"]:
        if n.get("type") not in ("python_function", "python_method"):
            continue
        source = n["source"]
        if source not in trees:
            trees[source] = ast.parse((subject / source).read_text())
        matches = [
            x
            for x in ast.walk(trees[source])
            if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef))
            and x.lineno == n["start_line"]
            and x.name == n["name"]
        ]
        require(len(matches) == 1, "GRAFT source anchor not exact: " + n["id"])
        definition = matches[0]
        first = min([definition.lineno] + [d.lineno for d in definition.decorator_list])
        key = (source, n["qualified_name"], first)
        index.setdefault(key, []).append(n["id"])
    return index


def align(subject, graft, shadow):
    source_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=subject, text=True
    ).strip()
    receipt = read(graft / "graft-plus-receipt.json")
    require(
        receipt["subject_sha"] == source_sha
        and receipt["status"] == "passed"
        and receipt["status_scope"] == "instrument-integrity-only",
        "GRAFT subject or integrity differs",
    )
    graph = read(graft / "dependency-graph.v1.json")
    index = anchors(subject, graph)
    static = {
        (edge["from"], edge["to"])
        for edge in graph["edges"]
        if edge["type"] in ("calls", "calls_function", "calls_method")
    }
    segments = {}
    counts = Counter()
    unmapped = Counter()
    ambiguous = Counter()
    summaries = []
    for summary in sorted(shadow.glob("summary-*.json")):
        stat = read(summary)
        pid = int(summary.stem.split("-")[1])
        trace = shadow / f"segments-{pid}.jsonl"
        require(trace.is_file(), "missing Shadow segment file")
        rows = [json.loads(line) for line in trace.read_text().splitlines()]
        require(
            stat["starts"] == stat["completed"] == len(rows)
            and not any(stat[k] for k in ("unmatched_returns", "dropped", "remaining_active"))
            and stat["contains_payloads"] is False,
            "incomplete Shadow process trace",
        )
        summaries.append({"pid": pid, **stat})
        for row in rows:
            require(
                row["pid"] == pid and row["segment_id"].startswith(str(pid) + ":"),
                "bad Shadow segment identity",
            )
            require(row["segment_id"] not in segments, "duplicate Shadow segment")
            key = (
                row["owner"],
                row["qualified_name"].replace(".<locals>.", "."),
                row["first_line"],
            )
            found = index.get(key, [])
            if len(found) == 1:
                row["graft_node"] = found[0]
                counts[found[0]] += 1
            elif not found:
                row["graft_node"] = None
                unmapped[str(key)] += 1
            else:
                row["graft_node"] = None
                ambiguous[str(key)] += 1
            segments[row["segment_id"]] = row
    require(bool(summaries), "no complete Shadow process traces")
    links = Counter()
    roots = 0
    unresolved_links = 0
    for row in segments.values():
        parent = row["parent_segment_id"]
        if parent is None:
            roots += 1
            continue
        require(parent in segments, "missing selected ancestor")
        p = segments[parent]
        require(
            p["pid"] == row["pid"]
            and p["thread"] == row["thread"]
            and p["start_ns"] <= row["start_ns"],
            "invalid selected ancestor scope/order",
        )
        if not (p["graft_node"] and row["graft_node"]):
            unresolved_links += 1
            continue
        links[(p["graft_node"], row["graft_node"])] += 1
    linked = [
        {"from": a, "to": b, "segments": count, "static_direct_call_observed": (a, b) in static}
        for (a, b), count in sorted(links.items())
    ]
    return {
        "status": "instrument_integrity_passed",
        "source_sha": source_sha,
        "graft_nodes": len(graph["nodes"]),
        "graft_edges": len(graph["edges"]),
        "shadow_segments": len(segments),
        "mapped_segments": sum(counts.values()),
        "mapped_symbols": dict(counts),
        "unmapped": dict(unmapped),
        "ambiguous": dict(ambiguous),
        "selected_parent_links": sum(links.values()),
        "unresolved_parent_links": unresolved_links,
        "root_segments": roots,
        "observed_symbol_links": linked,
        "processes": summaries,
        "contains_payloads": False,
        "boundary": "Static generated observations and dynamic selected ancestor segments; missing static edges are unresolved, not runtime defects. No authorization or proof of business outcome.",
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--subject", type=Path, required=True)
    p.add_argument("--graft", type=Path, required=True)
    p.add_argument("--shadow", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    write(a.out, align(a.subject, a.graft, a.shadow))


if __name__ == "__main__":
    main()
