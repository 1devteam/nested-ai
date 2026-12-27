"""Independent PostgreSQL/SQLite economic occurrence and decision proof."""
import argparse,json,sqlite3,tempfile,shutil,xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime,timedelta
from simulations.scale04.verify import verify_case,copies,require,read,sha
from simulations.scale05.verify import verify_report
from simulations.scale06.verify import economic_readback
from simulations.scale07.verify import economic_decisions

def cycle_readback(path,receipt):
    tables=copies(path/"database-readback.sql");state={}
    for r in tables["execution_records"]:
        state.setdefault(r["bucket"],{})[r["id"]]=json.loads(r["body"])
    obs={(r["tenant_id"],r["identity"]):json.loads(r["payload"]) for r in tables["ile_observation_records"]}
    with tempfile.TemporaryDirectory() as tmp:
        f=Path(tmp)/"provider.sqlite";shutil.copy2(path/"provider.sqlite",f)
        if (path/"provider.sqlite-wal").exists():shutil.copy2(path/"provider.sqlite-wal",f.with_name("provider.sqlite-wal"))
        c=sqlite3.connect(f)
        markets={(r[0],r[1],r[2]):json.loads(r[3]) for r in c.execute("SELECT tenant,market,slot,body FROM market_slots")}
        offers={(r[0],r[1]):json.loads(r[2]) for r in c.execute("SELECT tenant,id,body FROM opportunities")}
        c.close()
    def key(*a):return json.dumps(list(a),separators=(",",":"))
    selected=set();market_count=0;no_action=0;liability=0;synthetic=[]
    for k,job in state.get("schedules",{}).items():
        policy=job.get("intent",{}).get("economic_cycle")
        if not policy:continue
        t,sid=json.loads(k);p=job["principal"]
        rows=sorted([(json.loads(oid),r) for oid,r in state.get("occurrences",{}).items() if json.loads(oid)[:2]==[t,sid]],key=lambda x:x[1]["sequence"])
        require(job["count"]==job["nominal"]["next_index"]==len(rows)<=job["cap"],"nominal cap/cursor diverged")
        spend=0;prior=None
        for n,(oid,r) in enumerate(rows):
            d=r["economic"];source=d["market"]
            slot=(datetime.fromisoformat(job["nominal"]["anchor"])+timedelta(seconds=n*job["nominal"]["interval_seconds"])).isoformat()
            require(oid==[t,sid,"scheduled",slot] and r["sequence"]==n+1 and r["principal"]==p and r["digest"]==job["intent_digest"],"nominal occurrence identity")
            require(markets[t,policy["market"],slot]==source and source["principal"]==p and sha(source)==d["market_digest"],"market source readback")
            require(len(d["source_state_digest"])==64,"no atomic source-state binding")
            if prior:
                decision=state["acceptances"][key(t,prior)]
                payments=[x for x in state.get("payment_receipts",{}).values() if x["tenant"]==t and x["contract"]==prior]
                if decision["status"]=="ACCEPTED":
                    require(len(payments)==1,"preceding customer acceptance not settled")
                    payment=payments[0];ev="verified-payment:"+sha([t,payment["provider_id"]])
                    expected={"contract":prior,"status":"settled","decision_digest":decision["digest"],
                              "payment_digest":sha(payment),"observations":[ev+":ability",ev+":definition"]}
                else:
                    require(decision["status"]=="REJECTED" and not payments,"preceding refusal not definitive")
                    ev="verified-decline:"+sha([t,prior,decision["digest"]])
                    expected={"contract":prior,"status":"declined","decision_digest":decision["digest"],
                              "payment_digest":None,"observations":[ev+":customer",ev+":cost"]}
                require(d["previous_outcome"]==expected and all((t,x) in obs for x in expected["observations"]),"preceding ILE economic binding")
            else:require(d["previous_outcome"] is None,"fabricated predecessor")
            result=d["proposal"];chosen=d["selected"]
            require(chosen==result["selected"]==max((a for a in result["alternatives"] if a["eligible"]),key=lambda a:(a["net"],a["id"]))["id"],"wrong selected alternative")
            synthetic.append({"url":"/offers/compare","status":200,"principal":p,"response":result})
            if chosen=="no_action":
                require(r["command"] is None and d["liability_cents"]==0,"no action created command")
                no_action+=1
            else:
                term=offers[t,chosen];matched=[x for x in source["offers"] if x["id"]==chosen]
                require(len(matched)==1 and matched[0]["goal"] in policy["goals"] and sha(matched[0]["goal"])==term["goal_digest"],"market goal binding")
                require(term["principal"]==p and term["tenant"]==t and chosen not in selected,"duplicate or foreign offer")
                selected.add(chosen);prior=chosen
                cmd=state["commands"][r["command"]]
                require(cmd["intent"]["metadata"]["commercial_offer"]==term and cmd["principal"]==p and r["command"]==state["keys"][key(t,p,key("workforce","commercial:"+chosen))],"canonical commercial binding")
                require(cmd["intent"]["paper_quote"]["max_cost_cents"]==d["liability_cents"]==term["liability_cents"]<=policy["max_offer_liability_cents"],"per-slot approved liability")
                require(state["reservations"][r["command"]]["authorized"]==d["liability_cents"] and r["command"] in state["plans"],"atomic plan/hold missing")
            spend+=d["liability_cents"];liability+=d["liability_cents"];market_count+=1
            require(spend==d["cumulative_liability_cents"]<=policy["max_total_liability_cents"],"cumulative schedule cap")
    result=economic_decisions(path,{"http":synthetic})
    return {"market_occurrences":market_count,"selected":len(selected),"no_action":no_action,"committed_liability":liability,"decision_readback":result}

def main():
    p=argparse.ArgumentParser()
    for n in ("application","interruptions","scale07-interruptions","scale06-interruptions","scale05-interruptions","prior-interruptions","shadow","native","retained","prior","out"):p.add_argument("--"+n,type=Path,required=True)
    p.add_argument("--native-delta",type=Path)
    a=p.parse_args();rows=read(a.application/"summary.json")
    require([r["case"] for r in rows]==list(range(1,96)),"complete application coverage")
    prior={r["case"]:r["state_digest"] for r in read(a.prior/"summary.json")};proof={}
    for r in rows:
        i=r["case"];path=a.application/f"H{i:02d}";receipt=read(path/"receipt.json");info=verify_case(path,receipt)
        require(info["state_digest"]==r["state_digest"],"summary divergence")
        if i in prior:require(info["state_digest"]==prior[i],f"retained divergence H{i}")
        if i>=66:info["economic_readback"]=economic_readback(path)
        if 81<=i<=87:info["decisions"]=economic_decisions(path,receipt)
        if i>=88:info["cycles"]=cycle_readback(path,receipt)
        if i in (52,53,58,59):info["verified_report_children"]=verify_report(path,receipt)
        proof[str(i)]=info
    require(proof["50"]["learning"]==proof["50"]["providers"]==proof["50"]["lineage_completions"]==32,"concurrent learning")
    require(proof["52"]["learning"]==proof["52"]["providers"]==5,"report learning")
    for i,n,rev in ((66,1,1000),(71,1,1000),(79,2,2000),(80,1,1000),(81,2,2100),(84,1,1000),(86,1,1000),
                    (88,2,2100),(90,1,1000),(91,1,1000),(93,1,1000),(94,1,1000),(95,1,1000)):
        e=proof[str(i)]["economic_readback"]
        require(e["settlements"]==n and e["revenue"]==rev and e["payment_observations"]==n*2,"settlement learning/readback")
    for i in (67,68,69,70,72,82,83,85,87,89,92):require(proof[str(i)]["economic_readback"]["revenue"]==0,"unsupported revenue")
    for i in (81,82,87):
        require(proof[str(i)]["decisions"]["declines"]==proof[str(i)]["decisions"]["decline_observations"]==1,"verified negative outcome")
    require(proof["81"]["decisions"]["sample_uses"]>=2 and proof["81"]["economic_readback"]["expenses"]==400,"multi-cycle economics")
    for i,occ,selected,noact,cap in ((88,4,3,1,1200),(89,1,0,1,0),(90,1,1,0,400),(91,1,1,0,400),
                                     (92,1,1,0,400),(93,1,1,0,400),(94,1,1,0,400),(95,2,1,1,400)):
        q=proof[str(i)]["cycles"];require((q["market_occurrences"],q["selected"],q["no_action"],q["committed_liability"])==(occ,selected,noact,cap),"cycle accounting")
    require(proof["88"]["economic_readback"]["expenses"]==400 and proof["88"]["cycles"]["decision_readback"]["declines"]==1,"autonomous economic cycle actual results")
    for i in (73,75,77):
        e=proof[str(i)]["economic_readback"];require(e["fixture_posts"]==1 and e["fixture_removals"]==int(i==77),"fixture effects")
    for i in (74,76,78):require(proof[str(i)]["economic_readback"]["fixture_posts"]==0,"unauthorized publication")
    interruptions=0
    for directory,expected in ((a.interruptions,{"economic_admission_commit","economic_no_action_commit"}),
        (a.scale07_interruptions,{"paid_before_learning","declined_before_learning"}),
        (a.scale06_interruptions,{"payment_commit","publish_intent","publish_receipt","removal_receipt"}),
        (a.scale05_interruptions,{"after_intent","after_provider","nominal_commit"}),
        (a.prior_interruptions,{"after_claim","after_intent","after_provider","after_receipt","broker_restart"})):
        rs=read(directory/"summary.json");require({r["boundary"] for r in rs}==expected and len(rs)==len(expected),"interruptions coverage")
        for r in rs:
            path=directory/r["boundary"];verify_case(path,r)
            if directory in (a.interruptions,a.scale07_interruptions,a.scale06_interruptions):economic_readback(path)
            if directory==a.interruptions:
                c=cycle_readback(path,r);require(c["market_occurrences"]==1,"lost nominal occurrence")
                require(c["selected"]==int(r["boundary"]=="economic_admission_commit"),"replayed economic effect")
            if directory==a.scale07_interruptions:economic_decisions(path,r)
        interruptions+=len(rs)
    sh=read(a.shadow/"summary.json")
    require(sh["calls"]==sh["completed"] and not any(sh[k] for k in ("errors","dropped","remaining_active","omitted_identity")),"Shadow integrity")
    require({r["case"] for r in sh["receipts"]}=={88,89,90},"Shadow coverage")
    for r in sh["receipts"]:
        path=a.shadow/f'H{r["case"]:02d}';require(verify_case(path,r)["state_digest"]==proof[str(r["case"])]["state_digest"],"observer interference")
        require(economic_readback(path)==proof[str(r["case"])]["economic_readback"],"observer changed economics")
        require(cycle_readback(path,r)==proof[str(r["case"])]["cycles"],"observer changed market decision")
    native=ET.parse(a.native).getroot().findall(".//testcase")
    if a.native_delta:
        import hashlib
        delta=read(a.native_delta)
        failures={n.get("classname")+"::"+n.get("name") for n in native if n.find("failure") is not None}
        require(delta["status"]=="PASS_WITH_CONTRACT_CHANGES" and delta["xml_sha256"]==hashlib.sha256(a.native.read_bytes()).hexdigest()
                and len(native)==631 and failures=={x["id"] for x in delta["classified"]}
                and not any(n.find("error") is not None or n.find("skipped") is not None for n in native),"classified native controls")
    else:
        require(len(native)==631 and not any(c.find(k) is not None for c in native for k in ("failure","error","skipped")),"native controls")
    retained=read(a.retained/"summary.json")
    require(len(retained["results"])==60 and retained["equivalent_states"]==30 and all(x["status"]=="PASS" for x in retained["results"]),"paired retained histories")
    out={"status":"PASS","application":len(rows),"retained_exact":len(prior),"assertions":sum(r["checks"] for r in rows),
         "interruptions":interruptions,"native":len(native),"prior_histories":60,"shadow":3,"shadow_segments":sh["completed"],"proof":proof,
         "scope":"actual PostgreSQL, JetStream and nominal scheduler; independent fixture opportunity, customer, payment, bounded treasury and ILE outcomes; no live financial or publishing effects"}
    if a.native_delta:out["native_contract_changes"]=read(a.native_delta)
    a.out.write_text(json.dumps(out,indent=2))
if __name__=="__main__":main()
