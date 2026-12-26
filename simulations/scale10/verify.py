"""Independent SQL/fixture evidence for converged core and deliberate native contracts."""
import argparse,json,uuid
from pathlib import Path
from datetime import datetime
from simulations.scale04.verify import copies,read,require,sha,verify_case
from simulations.scale08.verify import cycle_readback
from simulations.scale06.verify import economic_readback

def inspect_case(p,receipt):
    info=verify_case(p,receipt);tables=copies(p/"database-readback.sql");state=read(p/"state.json")
    audit={r["id"]:r for r in tables["governance_audit_events"] if r["event_type"]=="scoped_execution_decision"}
    decisions={k:json.loads(r["event_data"]) for k,r in audit.items()}
    approvals={r["id"]:r for r in tables["governance_approvals"]}
    transitions=[(r,json.loads(r["event_data"])) for r in tables["governance_audit_events"] if r["event_type"]=="approval_transition"]
    for k,r in state["commands"].items():
        d=r["authorization"];s=d["scope"]
        require(d==decisions[d["decision_id"]] and d["status"]=="allowed","unbound decision")
        require((s["tenant"],s["principal"],s["intent_digest"])==(r["tenant"],r["principal"],sha(r["intent"])),"incorrect scope")
        require(state["keys"][json.dumps([r["tenant"],r["principal"],s["binding"]],separators=(",",":"))]==k,"operation identity not bound")
        if d["approval_id"]:
            a=approvals[d["approval_id"]];context=json.loads(a["context"])
            require(a["status"] in ("approved","expired") and context["scope"]==s and context["policy_digest"]==d["policy_digest"]
                    and a["approved_by"]!=r["principal"],"approval proof")
            require(any(x["approval_id"]==a["id"] and x["action"]=="approve" and ar["actor_id"]==a["approved_by"] for ar,x in transitions),"durable approval transition")
            if a["status"]=="expired":
                require(any(x["approval_id"]==a["id"] and x["action"]=="revoke" for ar,x in transitions),"revoked approval history")
    for k,r in state["occurrences"].items():
        d=r["authorization"]
        require(d==decisions[d["decision_id"]] and d["scope"]["binding"]==k and d["scope"]["intent_digest"]==r["digest"],"occurrence scope mismatch")
    es={json.loads(e["data"])["canonical_event_id"]:e for e in tables["event_store"]}
    require(len(es)==len(tables["event_store"])==len(state["events"]),"double or omitted native projection")
    for k,e in state["events"].items():
        pr=es[k];body=json.loads(pr["data"])
        require(pr["event_id"]==str(uuid.uuid5(uuid.NAMESPACE_URL,"nested-execution:"+k))
                and int(pr["version"])==e["version"] and body["canonical_command"]==e["command"],"event identity divergence")
    require(not tables["missions"] and not tables["scheduled_jobs"],"legacy lifecycle writer active")
    info.update(decisions=len(decisions),approvals=len(approvals),scope_bound_commands=len(state["commands"]),
                projections=len(es),approval_transitions=len(transitions),legacy_missions=0,legacy_schedules=0)
    return info

def main():
    p=argparse.ArgumentParser()
    for name in ("native-governance","retained-qualification","ownership","native-delta","out"):p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args();rs=read(a.native_governance/"summary.json")
    require([r["case"] for r in rs]==list(range(96,112)),"native case inventory")
    proof={}
    for r in rs:
        path=a.native_governance/f'H{r["case"]:02}';receipt=read(path/"receipt.json")
        proof[str(r["case"])]=inspect_case(path,receipt)
    path=a.native_governance/"H99";e=economic_readback(path);c=cycle_readback(path,read(path/"receipt.json"))
    require((e["revenue"],e["expenses"],e["settlements"])==(2100,400,2),"native cycle business outcome divergence")
    require((c["market_occurrences"],c["selected"],c["no_action"],c["committed_liability"])==(4,3,1,1200),"native cycle bounds")
    for i,expected in ((96,1),(97,1),(98,1),(102,1),(103,1),(104,1),(105,1),(106,0),(107,1),(108,1),(109,1),(110,0)):
        require(proof[str(i)]["providers"]==expected,f"H{i} unexpected effect count")
    require(proof["104"]["approvals"]==2 and proof["104"]["approval_transitions"]==3,"approval lifecycle")
    require(proof["101"]["scope_bound_commands"]==0,"unapproved command")
    pth=a.native_governance/"H111";tables=copies(pth/"database-readback.sql")
    require(len(tables["deals"])==1 and tables["deals"][0]["payment_status"]=="paid","historical claim witness")
    econ=economic_readback(pth);require(econ["revenue"]==1000 and econ["settlements"]==1,"fake historical revenue")
    prior=read(a.retained_qualification);delta=read(a.native_delta)
    require(prior["status"]=="PASS" and prior["application"]==95 and delta["status"]=="PASS_WITH_CONTRACT_CHANGES","retained qualification")
    require(prior["native_contract_changes"]==delta,"native delta binding")
    for row in delta["classified"]:
        require(all(c in proof for c in row["replacement_cases"]),"missing replacement evidence")
    ow=read(a.ownership);require(ow["status"]=="PASS" and not ow["grants_runtime_authority"],"ownership witness")
    require(ow["physical_delta"]["physical_lines"]<0,"source did not reduce")
    result={"status":"PASS","prior_histories":95,"exact":prior["retained_exact"],"legacy_native_suite":delta["baseline"],
            "legacy_native_passed":delta["passed"],"classified_superseded_expectations":delta["actual_failed"],
            "governed_native_histories":len(rs),"native_assertions":sum(r["checks"] for r in rs),
            "prior_assertions":prior["assertions"],"prior_interruptions":prior["interruptions"],
            "native_scoped_commands":sum(x["scope_bound_commands"] for x in proof.values()),
            "native_event_projections":sum(x["projections"] for x in proof.values()),
            "governance_decisions":sum(x["decisions"] for x in proof.values()),"native_cycle":e,"cycle_proof":c,
            "proof":proof,"ownership":ow,"scope":"one configured native fixture core; unconfigured core held; no live effects"}
    a.out.write_text(json.dumps(result,indent=2))
if __name__=="__main__":main()
