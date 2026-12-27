"""Independent PostgreSQL COPY + provider readback for actual specialist/scheduler work."""
from pathlib import Path
import argparse,json,sqlite3,tempfile,shutil,xml.etree.ElementTree as ET
from simulations.scale04.verify import verify_case,copies,require,read,sha

def verify_report(path,r,target_parent=None):
    tables=copies(path/"database-readback.sql")
    state={k:{} for k in ("commands","bindings","plans","receipts","proofs")}
    for x in tables["execution_records"]:
        if x["bucket"] in state:state[x["bucket"]][x["id"]]=json.loads(x["body"])
    parents=[(k,v) for k,v in state["commands"].items() if v["intent"].get("metadata",{}).get("deliverable")=="verified_report" and (target_parent is None or k==target_parent)]
    require(len(parents)==1,"expected one report parent")
    parent,row=parents[0];nodes=state["plans"][parent]["nodes"]
    expected={}
    with tempfile.TemporaryDirectory() as tmp:
        db=Path(tmp)/"provider.sqlite";shutil.copy2(path/"provider.sqlite",db)
        c=sqlite3.connect(db)
        def get(key):
            canonical=state["commands"][key]
            require(canonical["state"]=="succeeded","child not accepted")
            receipts=[(rid,x) for rid,x in state["receipts"].items() if x["command"]==key]
            require(len(receipts)==1,"child receipts")
            rid,x=receipts[0];p=state["proofs"][rid]
            body,artifact=c.execute("SELECT body,artifact FROM receipts WHERE tenant=? AND rid=?",(row["tenant"],p["provider_id"])).fetchone()
            body=json.loads(body);artifact=json.loads(artifact)
            require(sha(body)==x["digest"] and sha(artifact)==body["artifact"],"proof digest")
            return {"command":key,"receipt":canonical["terminal_receipt"],"provider_id":body["provider_id"],"artifact_digest":body["artifact"]},artifact
        for task,node in sorted(nodes.items()):
            key=state["bindings"][json.dumps([parent,task],separators=(",",":"))]
            binding,artifact=get(key);expected[task]=(binding,artifact)
            if node["role"]!="researcher":
                deps={d:expected[d][0] for d in node["deps"]}
                require(artifact["predecessors"]==deps==state["commands"][key]["intent"]["predecessors"],"unbound predecessor")
                require(all(artifact.get(k) is v for k,v in (("ok",True),("no_contact",True))),"role contract")
                if node["role"]=="analyst":
                    groups=[]
                    for d in sorted(node["deps"]):
                        b,a=expected[d];actual=[]
                        for rid in a["ids"]:
                            record=json.loads(c.execute("SELECT body FROM inventory WHERE tenant=? AND id=?",(row["tenant"],rid)).fetchone()[0])
                            actual.append({k:record[k] for k in ("id","name","category","city","evidence")})
                        groups.append({"task":d,"goal":nodes[d]["goal"],"source":b,"records":actual})
                    require(artifact["groups"]==groups,"analysis not independently source backed")
                elif node["role"]=="writer":
                    analysis=expected[node["deps"][0]][1]
                    require(artifact["groups"]==analysis["groups"] and artifact["published"] is False,"writer changed facts or published")
                    lines=["Verified fixture research report","No contact or publication authorized."]
                    for g in analysis["groups"]:
                        rs=g["records"];lines.append(f"{len(rs)} records: {rs[0]['category']} in {rs[0]['city']}")
                        lines.extend(f"{rr['name']} | {rr['id']} | reference: {rr['evidence']}" for rr in rs)
                    require(artifact["text"]=="\n".join(lines),"report text is not exact verified source rendering")
                elif node["role"]=="reviewer":
                    draft=expected[node["deps"][0]][1]
                    require(artifact["report_digest"]==sha(draft) and artifact["text"]==draft["text"] and artifact["groups"]==draft["groups"] and artifact["published"] is False,"review not bound to exact draft")
        c.close()
    require(row["state"]=="succeeded" and row["acceptance"]==sha({task:b["receipt"] for task,(b,_) in expected.items()}),"parent aggregate")
    return len(expected)

def main():
    p=argparse.ArgumentParser()
    for n in ("application","interruptions","prior-interruptions","shadow","native","retained","prior","out"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    rows=read(a.application/"summary.json")
    require([r["case"] for r in rows]==list(range(1,66)),"application coverage")
    prior={r["case"]:r["state_digest"] for r in read(a.prior/"summary.json")}
    proof={}
    for r in rows:
        i=r["case"];path=a.application/f"H{i:02d}";receipt=read(path/"receipt.json")
        x=verify_case(path,receipt);require(x["state_digest"]==r["state_digest"],"summary mismatch")
        if i<=44:require(r["state_digest"]==prior[i],"retained divergence")
        if i in (52,53,58,59):x["verified_report_children"]=verify_report(path,receipt)
        proof[str(i)]=x
    require(proof["50"]["providers"]==proof["50"]["learning"]==proof["50"]["lineage_completions"]==32,"prior matrix proof")
    require(proof["52"]["providers"]==proof["52"]["learning"]==5 and proof["52"]["lineage_completions"]==3 and proof["52"]["registered"]==3,"heterogeneous learning and native specialist lineage")
    for i,count in ((61,3),(62,4),(63,1),(64,1)):
        tables=copies(a.application/f"H{i:02d}"/"database-readback.sql")
        occ=[json.loads(x["id"]) for x in tables["execution_records"] if x["bucket"]=="occurrences"]
        jobs=[json.loads(x["body"]) for x in tables["execution_records"] if x["bucket"]=="schedules"]
        require(len(occ)==count and len(jobs)==1 and jobs[0]["count"]==count,"schedule count")
        scheduled=[x for x in occ if x[2]=="scheduled"]
        require(len(scheduled)==jobs[0]["nominal"]["next_index"],"cursor differs from committed slots")
    interruptions=0
    for directory,expected in ((a.interruptions,{"after_intent","after_provider","nominal_commit"}),(a.prior_interruptions,{"after_claim","after_intent","after_provider","after_receipt","broker_restart"})):
        rs=read(directory/"summary.json");require({r["boundary"] for r in rs}==expected and len(rs)==len(expected),"interruption coverage")
        for r in rs:verify_case(directory/r["boundary"],r)
        interruptions+=len(rs)
    sh=read(a.shadow/"summary.json")
    require(sh["calls"]==sh["completed"] and not any(sh[k] for k in ("errors","dropped","remaining_active","omitted_identity")),"Shadow integrity")
    require({r["case"] for r in sh["receipts"]}=={3,52,61},"Shadow coverage")
    for r in sh["receipts"]:require(verify_case(a.shadow/f'H{r["case"]:02d}',r)["state_digest"]==proof[str(r["case"])]["state_digest"],"observer changed canonical state")
    native=ET.parse(a.native).getroot().findall(".//testcase")
    require(len(native)==631 and not any(c.find(k) is not None for c in native for k in ("failure","error","skipped")),"native suite")
    retained=read(a.retained/"summary.json")
    require(len(retained["results"])==60 and retained["equivalent_states"]==30 and all(x["status"]=="PASS" for x in retained["results"]),"SCALE01 retained")
    out={"status":"PASS","application":65,"retained_exact":44,"assertions":sum(r["checks"] for r in rows),"interruptions":interruptions,
         "native":len(native),"prior_histories":60,"shadow":3,"shadow_segments":sh["completed"],"proof":proof,
         "scope":"actual PG/JetStream, bounded verified report and scheduler effects; no publish or external contact"}
    a.out.write_text(json.dumps(out,indent=2))
if __name__=="__main__":main()
