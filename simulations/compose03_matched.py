"""Run the original workload against both backends and independently compare outcomes."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from compose03_empirical import run
from empirical_observer import write_receipt


def compare(directory: Path) -> int:
    directory.mkdir(parents=True,exist_ok=True)
    results={}
    exits={}
    for backend in ("aggregate","relational"):
        path=directory/f"{backend}.json"
        exits[backend]=run(path,backend)
        results[backend]=json.loads(path.read_text())
    a,b=results["aggregate"],results["relational"]
    checks=[]
    def check(name,expected,actual):
        checks.append({"id":name,"expected":expected,"actual":actual,"passed":expected==actual})
    check("both_pass",{"aggregate":0,"relational":0},exits)
    check("same_workload",a["workload"],b["workload"])
    check("same_check_ids",[x["id"] for x in a["checks"]],[x["id"] for x in b["checks"]])
    check("both_checks_pass",True,all(x["passed"] for r in results.values() for x in r["checks"]))
    for key in ("commands","keys","attempts","effects","receipts","events","schedules","occurrences"):
        # Concurrent claim winner and occurrence sequence may differ; do not require identical history.
        check(f"{key}:count",len(a["final_state"][key]),len(b["final_state"][key]))
    check("command_identity_set",sorted(a["final_state"]["commands"]),sorted(b["final_state"]["commands"]))
    check("terminal_dispositions",{k:v["state"] for k,v in a["final_state"]["commands"].items()},
          {k:v["state"] for k,v in b["final_state"]["commands"].items()})
    check("same_observation_count",len(a["observations"]),len(b["observations"]))
    metrics=[{"workers":x["workers"],"phase":x["phase"],"aggregate_p95_ms":x["p95_ms"],
              "relational_p95_ms":y["p95_ms"],"aggregate_ops_s":x["operations_per_second"],
              "relational_ops_s":y["operations_per_second"]}
             for x,y in zip(a["phases"],b["phases"],strict=True)]
    body={"schema_version":1,"evidence_class":"disposable_postgresql","revision":a["revision"],
          "checks":checks,"metrics":metrics,"passed":all(c["passed"] for c in checks),
          "limitations":["One sequential matched run in same runner, aggregate first; order bias remains.",
                         "Full snapshots remain for evidence only; transaction reads are scoped.",
                         "Synthetic clock and proof; no production throughput claim."]}
    write_receipt(directory/"comparison.json",body)
    print(f"MATCHED checks={len(checks)} passed={sum(c['passed'] for c in checks)}")
    for row in metrics:
        print("MATCHED "+json.dumps(row,sort_keys=True))
    return 0 if body["passed"] else 1


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,required=True)
    raise SystemExit(compare(p.parse_args().output))
