"""Read-only TGSE cross-boundary gap projection. No runtime import, writes, or authority.

A passed diagnostic does not mean that the mission fulfilled. Correlate independent
HTTP, process witness, provider and SQL state; retain missing evidence explicitly.
"""
import argparse,hashlib,json
from pathlib import Path
from collections import Counter

def read(path,default):
    return json.loads(path.read_text()) if path.exists() else default

def lines(path):
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []

def fingerprint(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode()).hexdigest()

def observe(path):
    receipt=read(path/"receipt.json",{});state=read(path/"state.json",{})
    gaps=[];requests=[];providers=lines(path/"gateway-calls.jsonl");models=lines(path/"model-calls.jsonl")
    commits=[x for x in providers if x.get("method")=="issue"]
    request_ids={x.get("request_id") for x in commits}
    if None in request_ids:gaps.append("provider_request_identity_missing")
    completed_models=[x for x in models if x.get("method")=="chat" and x.get("status")==200]
    states=[("primary",state)]
    if (path/"fresh-state.json").exists():
        if not (path/"fresh-database-readback.sql").exists():
            gaps.append("fresh_database_independent_dump_missing")
        states.append(("fresh_install",read(path/"fresh-state.json",{})))
    commands={"mission_"+fingerprint(k)[:32]:(k,v,label,db) for label,db in states for k,v in db.get("commands",{}).items()}
    for h in receipt.get("http",[]):
        if h.get("method")!="POST" or h.get("url")!="/api/v1/missions":continue
        status=h["status"];body=h.get("response") or {}
        r={"http":status,"request_key":h.get("key"),"detail":body.get("detail")}
        if status==201:
            k,row,db_label,db=commands.get(body.get("id"),(None,None,None,None))
            if row is None:gaps.append("admitted_http_without_canonical_command")
            else:
                payload=row["intent"].get("effects",{}).get("work",{})
                proofs=[p for p in db.get("proofs",{}).values() if p.get("command")==k]
                r.update(command=k,observed_database=db_label,objective_result=row["state"],execution=payload.get("execution","model_bound"),proofs=len(proofs),
                         paper_cost_cents=sum(p.get("cost_cents",0) for p in proofs))
                if row["state"]=="succeeded" and not proofs:gaps.append("success_without_independent_proof")
                if row["state"] in ("queued","executing","reconciliation_required"):gaps.append("unresolved_lifecycle")
        elif status==503:r["objective_result"]="held_resource_or_readiness"
        elif status in (403,422,409):r["objective_result"]="rejected_or_governed_hold"
        else:r["objective_result"]="unexpected_http";gaps.append("unexpected_mission_http")
        requests.append(r)
    for c in receipt.get("checks",[]):
        if not c.get("pass_"):gaps.append("forecast_mismatch:"+c["id"])
    if receipt.get("error"):gaps.append("scenario_error")
    model_attribution="zero_completed_chat" if not completed_models else "mixed_or_model_bound"
    if any(r.get("execution")=="ile_read_only" for r in requests) and completed_models:
        checks={c["id"]:c.get("pass_") for c in receipt.get("checks",[])}
        if checks.get("zero additional chat responses while model disconnected") and checks.get("new model responses after model restore"):
            model_attribution="verified_separate_phases_not_per_call_identity"
        else:
            # Mixed-history model logs do not reliably attribute call to individual command.
            gaps.append("mixed_model_history_needs_per_command_attribution")
    if not receipt:gaps.append("missing_receipt")
    return {"case":receipt.get("case"),"diagnostic_status":receipt.get("status"),"requests":requests,
            "gateway_issue_log_events":len(commits),"gateway_distinct_issue_requests":len(request_ids-{None}),
            "model_attribution":model_attribution,"model_chat_completed":len(completed_models),"model_chat_errors":sum(x.get("status")!=200 for x in models),
            "canonical_command_states":dict(Counter(x["state"] for _,db in states for x in db.get("commands",{}).values())),
            "independent_learning_origins":receipt.get("readback",{}).get("learning",[]),"gaps":sorted(set(gaps))}

def main():
    p=argparse.ArgumentParser();p.add_argument("outputs",nargs="+",type=Path);a=p.parse_args()
    print(json.dumps([observe(path) for out in a.outputs for path in sorted(out.glob("H*")) if path.is_dir()],indent=2))
if __name__=="__main__":main()
