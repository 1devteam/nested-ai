"""Independent actual PostgreSQL dump and external fixture economics/campaign verifier."""
import argparse,json,sqlite3,tempfile,shutil,xml.etree.ElementTree as ET
from pathlib import Path
from simulations.scale04.verify import verify_case,copies,require,read,sha
from simulations.scale05.verify import verify_report

def economic_readback(path):
    tables=copies(path/"database-readback.sql")
    state={}
    for r in tables["execution_records"]:
        state.setdefault(r["bucket"],{})[r["id"]]=json.loads(r["body"])
    with tempfile.TemporaryDirectory() as tmp:
        f=Path(tmp)/"provider.sqlite";shutil.copy2(path/"provider.sqlite",f)
        if (path/"provider.sqlite-wal").exists():shutil.copy2(path/"provider.sqlite-wal",f.with_name("provider.sqlite-wal"))
        c=sqlite3.connect(f)
        def get(table):
            return [json.loads(r[0]) for r in c.execute(f"SELECT body FROM {table}")]
        offers=get("opportunities");customer=get("customer_acceptance");payments=get("payments");posts=get("fixture_posts");removals=get("fixture_removals")
        provider={rid:(json.loads(body),json.loads(a)) for rid,body,a in c.execute("SELECT rid,body,artifact FROM receipts")}
        c.close()
    commands=state.get("commands",{})
    proofs=state.get("proofs",{})
    contracts=[(k,r) for k,r in commands.items() if r["intent"].get("metadata",{}).get("commercial_offer")]
    for key,row in contracts:
        term=row["intent"]["metadata"]["commercial_offer"]
        require(term in offers and row["intent"]["commercial"]=={"contract":term["identity"],"amount_cents":term["collectible_cents"]}
                and row["intent"]["paper_quote"]["max_cost_cents"]==term["liability_cents"],"independent offer terms")
        if row["state"]=="succeeded":
            verify_report(path,{},target_parent=key)
    accepts=state.get("acceptances",{})
    for k,a in accepts.items():
        require({k:v for k,v in a.items() if k!="digest"} in customer and sha({k:v for k,v in a.items() if k!="digest"})==a["digest"],"customer acceptance readback")
        parent=commands[a["command"]];plan=state["plans"][a["command"]]
        review_task=next(k for k,v in plan["nodes"].items() if v.get("artifact_contract")=="review")
        child=state["bindings"][json.dumps([a["command"],review_task],separators=(",",":"))]
        matching=[p for p in proofs.values() if p["command"]==child]
        require(len(matching)==1 and matching[0]["artifact"]==a["artifact"] and parent["state"]=="succeeded","customer accepted wrong report")
    journals=state.get("journals",{}); settlements=state.get("payment_receipts",{})
    for k,v in settlements.items():
        require(v in payments and v["status"]=="SETTLED" and v["book"]=="paper:USD","independent payment")
        a=accepts[json.dumps([v["tenant"],v["contract"]],separators=(",",":"))]
        require(v["acceptance"]==a["digest"] and v["amount_cents"]==a["amount_cents"],"payment binds exact acceptance")
        journal=journals[json.dumps([v["tenant"],"payment:"+v["provider_id"]],separators=(",",":"))]
        require(journal["postings"]=={"cash":v["amount_cents"],"revenue":-v["amount_cents"]},"balanced exact payment")
    require(all(sum(x["postings"].values())==0 for x in journals.values()),"unbalanced paper ledger")
    revenue=-sum(x["postings"].get("revenue",0) for x in journals.values())
    expenses=sum(x["postings"].get("expense",0) for x in journals.values())
    require(revenue==sum(x["amount_cents"] for x in settlements.values()),"revenue without settled receipt")
    for post in posts:
        require(post["external"] is False and post["simulated"] is True and "tenant-a-" not in post["text"],"fixture privacy/publication")
        matches=[(bid,art) for bid,art in provider.values() if art==post]
        require(len(matches)==1,"fixture effect lacking receipt")
    for removal in removals:
        previous=[x for x in posts if x["post_id"]==removal["post_id"]]
        require(len(previous)==1 and removal["original_digest"]==sha(previous[0]) and removal["external"] is False,"removal source")
        require(len([x for _,x in provider.values() if x==removal])==1,"removal receipt missing")
    for k,row in commands.items():
        payload=row["intent"].get("effects",{}).get("work",{})
        if payload.get("campaign_contract")=="fixture_publish" and row["state"]=="succeeded":
            proof=next(x for x in proofs.values() if x["command"]==k)
            require(provider[proof["provider_id"]][1] in posts,"accepted post lacks independent provider effect")
    payment_observations=[x for x in tables["ile_observation_records"] if x["origin"]=="independent-fixture-payment"]
    return {"contracts":len(contracts),"acceptances":len(accepts),"settlements":len(settlements),
            "revenue":revenue,"expenses":expenses,"fixture_posts":len(posts),"fixture_removals":len(removals),
            "payment_observations":len(payment_observations)}

def main():
    p=argparse.ArgumentParser()
    for n in ("application","interruptions","scale05-interruptions","prior-interruptions","shadow","native","retained","prior","out"):p.add_argument("--"+n,type=Path,required=True)
    p.add_argument("--corrected",type=Path,help="Fresh H66 proof replacing the single typed legacy revenue assertion")
    a=p.parse_args()
    rows=read(a.application/"summary.json")
    correction=None
    if a.corrected is not None:
        selected=read(a.corrected/"summary.json")
        require([r["case"] for r in selected]==[66],"correction must be exactly H66")
        old=next(r for r in rows if r["case"]==66)
        correction=selected[0]
        require(old["state_digest"]==correction["state_digest"] and old["checks"]==correction["checks"],"correction changed canonical behavior")
        old_receipt=read(a.application/"H66"/"receipt.json")
        new_receipt=read(a.corrected/"H66"/"receipt.json")
        witnesses=[x for x in old_receipt["checks"] if x["id"]=="no live revenue"]
        require(len(witnesses)==1 and type(witnesses[0]["actual"]) is float and type(witnesses[0]["expected"]) is int
                and witnesses[0]["actual"]==0.0 and witnesses[0]["expected"]==0,"unexpected original correction")
        witnesses[0]["expected"]=0.0
        require(sha(old_receipt["checks"])==sha(new_receipt["checks"]),"more than typed expectation changed")
        rows=[correction if r["case"]==66 else r for r in rows]
    require([r["case"] for r in rows]==list(range(1,81)),"application coverage")
    prior={r["case"]:r["state_digest"] for r in read(a.prior/"summary.json")}
    proof={}
    for r in rows:
        i=r["case"];path=(a.corrected if i==66 and correction else a.application)/f"H{i:02d}";receipt=read(path/"receipt.json")
        info=verify_case(path,receipt)
        require(info["state_digest"]==r["state_digest"],"summary mismatch")
        if i in prior:require(info["state_digest"]==prior[i],f"retained divergence H{i}")
        if i>=66:info["economic_readback"]=economic_readback(path)
        if i in (52,53,58,59):info["verified_report_children"]=verify_report(path,receipt)
        proof[str(i)]=info
    require(proof["50"]["learning"]==proof["50"]["providers"]==proof["50"]["lineage_completions"]==32,"concurrent learning")
    require(proof["52"]["learning"]==proof["52"]["providers"]==5,"previous report learning")
    for i,n,rev in ((66,1,1000),(71,1,1000),(79,2,2000),(80,1,1000)):
        e=proof[str(i)]["economic_readback"]
        require(e["settlements"]==n and e["revenue"]==rev and e["payment_observations"]==n*2,"settlement learning/readback")
    for i in (67,68,69,70,72):
        require(proof[str(i)]["economic_readback"]["revenue"]==0,"denied or mismatched offer minted revenue")
    for i in (73,75,77):
        e=proof[str(i)]["economic_readback"];require(e["fixture_posts"]==1 and e["fixture_removals"]==int(i==77),"fixture post or removal effects")
    for i in (74,76,78):require(proof[str(i)]["economic_readback"]["fixture_posts"]==0,"unauthorized publication")
    interruptions=0
    for directory,expected in ((a.interruptions,{"payment_commit","publish_intent","publish_receipt","removal_receipt"}),
                               (a.scale05_interruptions,{"after_intent","after_provider","nominal_commit"}),
                               (a.prior_interruptions,{"after_claim","after_intent","after_provider","after_receipt","broker_restart"})):
        rs=read(directory/"summary.json");require({r["boundary"] for r in rs}==expected and len(rs)==len(expected),"interruptions coverage")
        for r in rs:
            path=directory/r["boundary"];verify_case(path,r)
            if directory==a.interruptions:economic_readback(path)
        interruptions+=len(rs)
    sh=read(a.shadow/"summary.json")
    require(sh["calls"]==sh["completed"] and not any(sh[k] for k in ("errors","dropped","remaining_active","omitted_identity")),"Shadow integrity")
    require({r["case"] for r in sh["receipts"]}=={66,73,77},"Shadow coverage")
    for r in sh["receipts"]:
        path=a.shadow/f'H{r["case"]:02d}';require(verify_case(path,r)["state_digest"]==proof[str(r["case"])]["state_digest"],"observer interference")
        require(economic_readback(path)==proof[str(r["case"])]["economic_readback"],"observer changed economics or provider truth")
    native=ET.parse(a.native).getroot().findall(".//testcase")
    require(len(native)==631 and not any(c.find(k) is not None for c in native for k in ("failure","error","skipped")),"native controls")
    retained=read(a.retained/"summary.json")
    require(len(retained["results"])==60 and retained["equivalent_states"]==30 and all(x["status"]=="PASS" for x in retained["results"]),"paired retained histories")
    out={"status":"PASS","application":80,"retained_exact":len(prior),"assertions":sum(r["checks"] for r in rows),"interruptions":interruptions,
         "native":len(native),"prior_histories":60,"shadow":3,"shadow_segments":sh["completed"],"proof":proof,
         "scope":"actual PostgreSQL and JetStream, independent fixture acceptance/payment/publication/removal; no live contact, posts or money",
         "focused_correction": "H66 exact canonical state; only legacy revenue field numeric type expectation changed" if correction else None}
    a.out.write_text(json.dumps(out,indent=2))
if __name__=="__main__":main()
