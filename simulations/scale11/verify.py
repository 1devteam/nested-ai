"""Independent portfolio evidence readback, not the allocation owner's self-report."""
import argparse,itertools,json,sqlite3,shutil,tempfile
from pathlib import Path
from simulations.scale04.verify import copies,read,require,sha
from simulations.scale06.verify import economic_readback
from simulations.scale10.verify import inspect_case

def inspect(path,receipt):
    result=inspect_case(path,receipt)
    tab=copies(path/"database-readback.sql");db=read(path/"state.json")
    with tempfile.TemporaryDirectory() as td:
        p=Path(td)/"provider.sqlite";shutil.copy2(path/"provider.sqlite",p)
        if (path/"provider.sqlite-wal").exists():shutil.copy2(path/"provider.sqlite-wal",p.with_name("provider.sqlite-wal"))
        c=sqlite3.connect(p)
        markets={(t,m,s):json.loads(body) for t,m,s,body in c.execute("SELECT tenant,market,slot,body FROM market_slots")}
        offers={(t,o):json.loads(body) for t,o,body in c.execute("SELECT tenant,id,body FROM opportunities")}
        c.close()
    used=set();portfolios=[]
    totals={}
    for oid,r in sorted(db["occurrences"].items(),key=lambda x:(json.loads(x[0])[:2],x[1]["sequence"])):
        d=r.get("economic",{})
        if d.get("portfolio_version")!=2:continue
        t,sid,kind,slot=json.loads(oid);job=db["schedules"][json.dumps([t,sid],separators=(",",":"))]
        policy=job["intent"]["economic_cycle"]
        require(kind=="scheduled" and policy["portfolio_version"]==2,"wrong portfolio occurrence mode")
        require(d["market"]==markets[t,policy["market"],slot] and sha(d["market"])==d["market_digest"],"independent market identity")
        market_terms={x["id"]:offers.get((t,x["id"])) for x in d["market"]["offers"]}
        require(sha(market_terms)==d["terms_digest"],"bound independent full market terms digest")
        require("terms" not in d and d["basis_kind"]=="economic-dependencies-v1" and len(d["source_state_digest"])==64,
                "raw terms retained or incompatible decision basis")
        bound=r["authorization"]["scope"]["portfolio_bounds"]
        require(bound=={k:policy[k] for k in ("max_members_per_slot","max_outstanding_contracts","max_outstanding_liability_cents")},
                "scope did not explicitly bind portfolio capacity")
        require(r["command"] is None,"invented singular command")
        selected=d["selected"];members=d["members"]
        require(selected==[m["contract"] for m in members] and selected==sorted(set(selected)),"member inventory")
        require(len(members)<=policy["max_members_per_slot"] and len(members)<=d["selection"]["max_members"],"member count")
        liability=sum(m["liability_cents"] for m in members)
        require(liability==d["liability_cents"]==d["selection"]["liability_cents"] and liability<=d["selection"]["capacity_cents"],"liability mismatch")
        prev=totals.get((t,sid),0);totals[t,sid]=prev+liability
        require(totals[t,sid]==d["cumulative_liability_cents"]<=policy["max_total_liability_cents"],"cumulative liability")
        require(liability+d["exposure_before"]["liability_cents"]<=policy["max_outstanding_liability_cents"],"exposure liability")
        require(len(members)+d["exposure_before"]["contracts"]<=policy["max_outstanding_contracts"],"exposure count")
        workforce=[]
        for m in members:
            k=m["command"];ref=m["contract"]
            require(k not in used,"root reused by competing nominal occurrence");used.add(k)
            row=db["commands"][k];term=row["intent"]["metadata"]["commercial_offer"]
            require(term==offers[t,ref]==market_terms[ref] and term["principal"]==r["principal"] and term["goal_digest"]==sha(next(x["goal"] for x in d["market"]["offers"] if x["id"]==ref)),"exact independent selected terms")
            require(row["tenant"]==t and row["principal"]==r["principal"],"foreign portfolio command")
            require(db["reservations"][k]["authorized"]==m["liability_cents"]==term["liability_cents"],"per-root reserve")
            require(term["liability_cents"]<=policy["max_offer_liability_cents"],"member cap")
            workforce.append(term["workforce_id"])
        require(len(workforce)==len(set(workforce)) and not {sha(x) for x in workforce}.intersection(d["exposure_before"]["busy_workforce_digests"]),"busy workforce selected")
        # For the actual bounded witness markets, independently enumerate all subsets.
        alternatives=[a for a in d["proposal"]["alternatives"] if a["id"]!="no_action" and a["eligible"] and a["net"]>0]
        require(len(alternatives)<=16,"independent witness oracle limit")
        values=[]
        for n in range(min(len(alternatives),d["selection"]["max_members"])+1):
            for subset in itertools.combinations(alternatives,n):
                ids=tuple(sorted(x["id"] for x in subset));terms=[market_terms[x] for x in ids]
                costs=sum(x["liability_cents"] for x in terms);wf=[x["workforce_id"] for x in terms]
                if (costs<=d["selection"]["capacity_cents"] and len(set(wf))==len(wf)
                    and not {sha(x) for x in wf}.intersection(d["exposure_before"]["busy_workforce_digests"])):
                    values.append((sum(x["net"] for x in subset),-costs,ids))
        require(max(values)==(d["selection"]["net_cents"],-liability,tuple(selected)),"independent subset oracle disagrees")
        portfolios.append({"schedule":sid,"sequence":r["sequence"],"selected":selected,"liability_cents":liability})
    econ=economic_readback(path)
    cash=sum(j["postings"].get("cash",0) for j in db["journals"].values() if j["tenant"]=="tenant-a")
    # Use actual tenant identity from the command/fixture setup rather than hardcoded name if different.
    result.update(portfolios=portfolios,root_count=len(used),economic=econ,
                  cash_by_tenant={t:sum(j["postings"].get("cash",0) for j in db["journals"].values() if j["tenant"]==t)
                                  for t in {j["tenant"] for j in db["journals"].values()}})
    return result

def main():
    p=argparse.ArgumentParser();p.add_argument("--result",type=Path,required=True);p.add_argument("--out",type=Path,required=True)
    p.add_argument("--cases",nargs="+",type=int,default=list(range(112,133)));a=p.parse_args()
    rows=read(a.result/"summary.json");require([r["case"] for r in rows]==a.cases,"forecast case inventory")
    result={}
    for r in rows:
        q=a.result/f'H{r["case"]}';result[str(r["case"])]=inspect(q,read(q/"receipt.json"))
    # These are predicted effects, independent from self-reported check count.
    roots={112:0,113:2,114:1,115:2,116:2,117:1,118:3,119:2,120:2,121:2,122:2,
           123:2,124:3,125:2,126:0,127:2,128:2,129:4,130:2,131:2,132:8}
    for i in a.cases:require(result[str(i)]["root_count"]==roots[i],f"forecast root count H{i}")
    if 113 in a.cases:require(result["113"]["portfolios"][0]["selected"]==["B","C"],"forecast H113 selection")
    if 124 in a.cases:require(result["124"]["portfolios"][-1]["selected"]==["alternate"],"forecast H124 adaptive selection")
    if 128 in a.cases:
        for boundary in ("admission","provider"):
            require((a.result/"H128"/("interruption-"+boundary+".json")).exists(),"missing actual interruption witness")
        i=read(a.result/"H128"/"interruption-provider.json")
        state=read(a.result/"H128"/"state.json")
        require(sum(r["command"]==i["child"] for r in state["receipts"].values())==1,"interrupted provider not reconciled once")
    if 129 in a.cases:require(len(result["129"]["portfolios"])==6,"six mixed enterprise occurrences")
    if 130 in a.cases:
        proof=result["130"];state=read(a.result/"H130"/"state.json")
        roots=[r for r in state["commands"].values() if r["intent"].get("commercial")]
        approvals={r["authorization"]["approval_id"] for r in roots}
        approvals.update(r["authorization"]["approval_id"] for r in state["occurrences"].values())
        require(len(approvals)==3 and None not in approvals and proof["approval_transitions"]>=3,
                "missing exact independent portfolio approval proof")
    if 131 in a.cases:
        require(sorted(x["selected"] for x in result["131"]["portfolios"])==[[],["a"],["b"]],"relevant basis and unrelated pause forecast")
    if 132 in a.cases:
        require(result["132"]["cash_by_tenant"]["tenant-a"]==49100 and result["132"]["providers"]==36,
                "full-width actual expense/provider evidence")
    a.out.write_text(json.dumps({"status":"PASS","cases":a.cases,"assertions":sum(r["checks"] for r in rows),
                                 "native_proofs":result,"scope":"independent fixture readback; no live effects"},indent=2))
if __name__=="__main__":main()
