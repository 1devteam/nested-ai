"""Independent raw PostgreSQL and fixture provider checks for economic decisions."""
import argparse,json,sqlite3,tempfile,shutil,xml.etree.ElementTree as ET
from pathlib import Path
from simulations.scale04.verify import verify_case,copies,require,read,sha
from simulations.scale05.verify import verify_report
from simulations.scale06.verify import economic_readback

def economic_decisions(path,receipt):
    tables=copies(path/"database-readback.sql")
    state={}
    for r in tables["execution_records"]:
        state.setdefault(r["bucket"],{})[r["id"]]=json.loads(r["body"])
    observations={(r["tenant_id"],r["identity"]):json.loads(r["payload"]) for r in tables["ile_observation_records"]}
    with tempfile.TemporaryDirectory() as tmp:
        f=Path(tmp)/"provider.sqlite";shutil.copy2(path/"provider.sqlite",f)
        if (path/"provider.sqlite-wal").exists():shutil.copy2(path/"provider.sqlite-wal",f.with_name("provider.sqlite-wal"))
        c=sqlite3.connect(f)
        offers={r[1]:json.loads(r[2]) for r in c.execute("SELECT tenant,id,body FROM opportunities")}
        provider={r[0]:json.loads(r[1]) for r in c.execute("SELECT rid,body FROM receipts")}
        customer={r[0]:json.loads(r[1]) for r in c.execute("SELECT contract,body FROM customer_acceptance")}
        payment={r[0]:json.loads(r[1]) for r in c.execute("SELECT rid,body FROM payments")}
        c.close()
    def key(*a):return json.dumps(list(a),separators=(",",":"))
    commands=state.get("commands",{})
    decisions=state.get("acceptances",{})
    settlements=state.get("payment_receipts",{})
    journals=state.get("journals",{})
    samples_n=0;compares=0
    for event in receipt.get("http",[]):
        if not event["url"].endswith("/offers/compare") or event["status"]!=200:continue
        compares+=1;result=event["response"]
        require(result["proposal_only"] is True,"compare has execution authority")
        options=result["alternatives"]
        require(result["selected"]==max((x for x in options if x["eligible"]),key=lambda x:(x["net"],x["id"]))["id"],"ranking not matched by reported decision inputs")
        for opt in options:
            if "experience" not in opt:continue
            experience=opt["experience"];term=offers[opt["id"]]
            require(term["principal"]==event["principal"],"cross-principal experience")
            totalcost=totalreceived=totalface=0
            seen=set()
            for sample in experience["samples"]:
                contract=sample["contract"];require(contract not in seen,"duplicate outcome");seen.add(contract)
                prior=offers[contract]
                require(all(prior[k]==term[k] for k in ("tenant","principal","goal_digest","liability_cents")),"incompatible economic cohort")
                tenant=prior["tenant"];d=decisions[key(tenant,contract)]
                require(customer[contract]=={k:v for k,v in d.items() if k!="digest"} and sha(customer[contract])==d["digest"],"customer outcome mismatched")
                parent=d["command"];r=state["reservations"][parent]
                cost=0
                for child,spent in r["used"].items():
                    receipts=[x for x in provider.values() if x["command"]==child and x["tenant"]==tenant]
                    require(len(receipts)==1,"cost source missing")
                    effect=receipts[0]
                    require(spent==effect["cost_cents"] and journals[key(tenant,"usage:"+effect["provider_id"])]["postings"]=={"cash":-spent,"expense":spent},"cost journal mismatch")
                    cost+=spent
                require(cost==sample["cost_cents"] and r["open"] is False and cost<=prior["liability_cents"],"actual cost not verified")
                paid=[p for p in settlements.values() if p["tenant"]==tenant and p["contract"]==contract]
                if sample["status"]=="settled":
                    require(d["status"]=="ACCEPTED" and len(paid)==1 and payment[paid[0]["provider_id"]]==paid[0],"no independent payment")
                    p=paid[0];received=p["amount_cents"]
                    ev="verified-payment:"+sha([tenant,p["provider_id"]])
                    ids=[ev+":ability",ev+":definition"]
                    require(all(observations[tenant,x]["origin"]=="independent-fixture-payment" and observations[tenant,x]["context"]==[parent,sha(p)] for x in ids),"paid ILE provenance")
                else:
                    require(sample["status"]=="declined" and d["status"]=="REJECTED" and not paid,"decline not definitive")
                    received=0;ev="verified-decline:"+sha([tenant,contract,d["digest"]])
                    ids=[ev+":customer",ev+":cost"]
                    require(observations[tenant,ids[0]]["outcome"]=="rejected" and observations[tenant,ids[1]]["object"]=="paper:expense:"+str(cost),"decline ILE provenance")
                require(ids==sample["evidence"] and sample["received_cents"]==received and sample["face_cents"]==prior["collectible_cents"],"sample derivation differs")
                totalcost+=cost;totalreceived+=received;totalface+=prior["collectible_cents"];samples_n+=1
            require((experience["received_cents"],experience["face_cents"],experience["verified_cost_cents"],experience["realized_net_cents"])==(totalreceived,totalface,totalcost,totalreceived-totalcost),"incorrect economic aggregates")
            fraction={"numerator":totalreceived,"denominator":totalface} if totalface else None
            require(fraction==experience["collection_fraction"],"incorrect collection fraction")
            predicted=term["collectible_cents"]*totalreceived//totalface if totalface else term["collectible_cents"]
            require(opt["projected_collection_cents"]==predicted and opt["net"]==predicted-term["liability_cents"] and opt["quoted_net_cents"]==term["collectible_cents"]-term["liability_cents"],"risk adjustment incorrect")
            if experience["unresolved"] or opt["net"]<=0:require(opt["eligible"] is False,"unresolved evidence or negative net must hold")
    return {"compares":compares,"sample_uses":samples_n,"declines":sum(d["status"]=="REJECTED" for d in decisions.values()),
            "decline_observations":sum(r["origin"]=="independent-fixture-customer-decline" for r in observations.values())}

def main():
    p=argparse.ArgumentParser()
    for n in ("application","interruptions","scale06-interruptions","scale05-interruptions","prior-interruptions","shadow","native","retained","prior","out"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args();rows=read(a.application/"summary.json")
    require([r["case"] for r in rows]==list(range(1,88)),"complete application coverage")
    prior={r["case"]:r["state_digest"] for r in read(a.prior/"summary.json")};proof={}
    for r in rows:
        i=r["case"];path=a.application/f"H{i:02d}";receipt=read(path/"receipt.json");info=verify_case(path,receipt)
        require(info["state_digest"]==r["state_digest"],"summary mismatch")
        if i in prior:require(info["state_digest"]==prior[i],f"retained divergence H{i}")
        if i>=66:info["economic_readback"]=economic_readback(path)
        if i>=81:info["decisions"]=economic_decisions(path,receipt)
        if i in (52,53,58,59):info["verified_report_children"]=verify_report(path,receipt)
        proof[str(i)]=info
    require(proof["50"]["learning"]==proof["50"]["providers"]==proof["50"]["lineage_completions"]==32,"concurrent learning")
    require(proof["52"]["learning"]==proof["52"]["providers"]==5,"report learning")
    for i,n,rev in ((66,1,1000),(71,1,1000),(79,2,2000),(80,1,1000),(81,2,2100),(84,1,1000),(86,1,1000)):
        e=proof[str(i)]["economic_readback"]
        require(e["settlements"]==n and e["revenue"]==rev and e["payment_observations"]==n*2,"settlement learning/readback")
    for i in (67,68,69,70,72,82,83,85,87):require(proof[str(i)]["economic_readback"]["revenue"]==0,"unsupported revenue")
    for i in (81,82,87):
        require(proof[str(i)]["decisions"]["declines"]==proof[str(i)]["decisions"]["decline_observations"]==1,"one independently learned negative outcome")
    require(proof["81"]["decisions"]["sample_uses"]>=2 and proof["81"]["economic_readback"]["expenses"]==400,"multi-cycle economics")
    for i in (73,75,77):
        e=proof[str(i)]["economic_readback"];require(e["fixture_posts"]==1 and e["fixture_removals"]==int(i==77),"fixture effects")
    for i in (74,76,78):require(proof[str(i)]["economic_readback"]["fixture_posts"]==0,"unauthorized publication")
    interruptions=0
    for directory,expected in ((a.interruptions,{"paid_before_learning","declined_before_learning"}),
        (a.scale06_interruptions,{"payment_commit","publish_intent","publish_receipt","removal_receipt"}),
        (a.scale05_interruptions,{"after_intent","after_provider","nominal_commit"}),
        (a.prior_interruptions,{"after_claim","after_intent","after_provider","after_receipt","broker_restart"})):
        rs=read(directory/"summary.json");require({r["boundary"] for r in rs}==expected and len(rs)==len(expected),"interruptions coverage")
        for r in rs:
            path=directory/r["boundary"];verify_case(path,r)
            if directory in (a.interruptions,a.scale06_interruptions):economic_readback(path)
            if directory==a.interruptions:
                evidence=read(path/"interruption.json")
                require(not any(x[1] in ("independent-fixture-payment","independent-fixture-customer-decline") for x in evidence["readback"]["learning"]),"process did not stop before learning")
                economic_decisions(path,r)
        interruptions+=len(rs)
    sh=read(a.shadow/"summary.json")
    require(sh["calls"]==sh["completed"] and not any(sh[k] for k in ("errors","dropped","remaining_active","omitted_identity")),"Shadow integrity")
    require({r["case"] for r in sh["receipts"]}=={81,82,87},"Shadow coverage")
    for r in sh["receipts"]:
        path=a.shadow/f'H{r["case"]:02d}';require(verify_case(path,r)["state_digest"]==proof[str(r["case"])]["state_digest"],"observer interference")
        require(economic_readback(path)==proof[str(r["case"])]["economic_readback"],"observer changed economics")
    native=ET.parse(a.native).getroot().findall(".//testcase")
    require(len(native)==631 and not any(c.find(k) is not None for c in native for k in ("failure","error","skipped")),"native controls")
    retained=read(a.retained/"summary.json")
    require(len(retained["results"])==60 and retained["equivalent_states"]==30 and all(x["status"]=="PASS" for x in retained["results"]),"paired retained histories")
    out={"status":"PASS","application":len(rows),"retained_exact":len(prior),"assertions":sum(r["checks"] for r in rows),
         "interruptions":interruptions,"native":len(native),"prior_histories":60,"shadow":3,"shadow_segments":sh["completed"],"proof":proof,
         "scope":"actual PostgreSQL and JetStream; independent paper commercial evidence and decision consumption; no live customer, income, or posts"}
    a.out.write_text(json.dumps(out,indent=2))
if __name__=="__main__":main()
