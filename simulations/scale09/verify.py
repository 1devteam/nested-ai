"""Independent validation of native governance binding and retained behavior."""
import argparse,json,uuid
from pathlib import Path
from simulations.scale04.verify import copies,read,require,sha,verify_case
from simulations.scale08.verify import cycle_readback
from simulations.scale06.verify import economic_readback

def inspect_case(p,receipt):
    info=verify_case(p,receipt)
    tables=copies(p/"database-readback.sql")
    state=read(p/"state.json")
    decisions={r["id"]:json.loads(r["event_data"]) for r in tables["governance_audit_events"]
               if r["event_type"]=="scoped_execution_decision"}
    approvals={r["id"]:r for r in tables["governance_approvals"]}
    for k,r in state["commands"].items():
        d=r["authorization"];s=d["scope"]
        require(d==decisions[d["decision_id"]] and d["status"]=="allowed","unbound decision")
        require((s["tenant"],s["principal"],s["intent_digest"])==(r["tenant"],r["principal"],sha(r["intent"])),"incorrect scope")
        require(state["keys"][json.dumps([r["tenant"],r["principal"],s["binding"]],separators=(",",":"))]==k,"operation identity not bound")
        if d["approval_id"]:
            a=approvals[d["approval_id"]];context=json.loads(a["context"])
            require(a["status"]=="approved" and context["scope"]==s and context["policy_digest"]==d["policy_digest"] and a["approved_by"]!=r["principal"],"approval proof")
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
                projections=len(es),legacy_missions=len(tables["missions"]),legacy_schedules=len(tables["scheduled_jobs"]),
                denied=sum(d["status"]=="denied" for d in decisions.values()),
                pending=sum(d["status"]=="pending" for d in decisions.values()))
    return info

def main():
    p=argparse.ArgumentParser()
    for name in ("native-governance","retained-qualification","ownership","out"):p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    rs=read(a.native_governance/"summary.json")
    require([r["case"] for r in rs]==list(range(96,103)),"native case inventory")
    proof={}
    for r in rs:
        path=a.native_governance/f'H{r["case"]:02}';receipt=read(path/"receipt.json")
        proof[str(r["case"])]=inspect_case(path,receipt)
    path=a.native_governance/"H99";e=economic_readback(path);c=cycle_readback(path,read(path/"receipt.json"))
    require((e["revenue"],e["expenses"],e["settlements"])==(2100,400,2),"native cycle business outcome divergence")
    require((c["market_occurrences"],c["selected"],c["no_action"],c["committed_liability"])==(4,3,1,1200),"native cycle bounds")
    require(proof["97"]["approvals"]==3 and proof["97"]["providers"]==1,"approval reuse")
    require(proof["98"]["providers"]==1 and proof["101"]["scope_bound_commands"]==0,"denied effects")
    require(proof["102"]["providers"]==1,"native lifecycle restart duplicate")
    prior=read(a.retained_qualification)
    require(prior["status"]=="PASS" and prior["application"]==95,"retained behavior qualification")
    ow=read(a.ownership)
    require(ow["status"]=="PASS" and not ow["grants_runtime_authority"],"ownership witness")
    out=dict(status="PASS",prior_histories=95,exact=prior["retained_exact"],native_regressions=prior["native"],
             native_governance_histories=len(rs),native_governance_assertions=sum(r["checks"] for r in rs),
             prior_assertions=prior["assertions"],prior_interruptions=prior["interruptions"],
             native_scoped_commands=sum(x["scope_bound_commands"] for x in proof.values()),
             native_event_projections=sum(x["projections"] for x in proof.values()),
             governance_decisions=sum(x["decisions"] for x in proof.values()),
             native_cycle=e,cycle_proof=c,proof=proof,ownership=ow,scope="isolated native fixture; no live effects")
    a.out.write_text(json.dumps(out,indent=2))
if __name__=="__main__":main()
