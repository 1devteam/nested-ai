"""Independent post-run reconciliation: raw external SQLite vs actual PostgreSQL projection.
No Nested imports. Do not treat independent fixture facts as real-world money.
"""
import collections, hashlib, json, sqlite3, sys
from pathlib import Path

def key(*x):return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False)
def digest(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
def inspect(path):
    t="tenant-a"
    s=json.loads((path/"state.json").read_text())
    r=json.loads((path/"receipt.json").read_text())
    assert r["status"]=="PASS" and all(x["pass_"] for x in r["checks"])
    c=sqlite3.connect(path/"provider.sqlite")
    foreign=c.execute("SELECT COUNT(*) FROM receipts WHERE tenant<>?",(t,)).fetchone()[0]
    assert foreign==0
    receipts=[(json.loads(x),json.loads(y)) for x,y in c.execute("SELECT body,artifact FROM receipts WHERE tenant=?",(t,))]
    for rp,artifact in receipts:
        assert rp["artifact"]==rp["result_digest"]==digest(artifact)
        orig=s["receipts"][key(t,rp["provider_id"])]
        assert orig["digest"]==digest(rp) and orig["command"]==rp["command"]
        j=s["journals"][key(t,"usage:"+rp["provider_id"])]
        assert j["postings"]=={"cash":-rp["cost_cents"],"expense":rp["cost_cents"]}
    p=[json.loads(x[0]) for x in c.execute("SELECT body FROM payments WHERE tenant=?",(t,))]
    acc={v["contract"]:v for (raw,) in c.execute("SELECT body FROM customer_acceptance WHERE tenant=?",(t,)) if (v:=json.loads(raw))}
    for contract,v in acc.items():
        assert s["acceptances"][key(t,contract)]==dict(v,digest=digest(v))
        term=json.loads(c.execute("SELECT body FROM opportunities WHERE tenant=? AND id=?",(t,contract)).fetchone()[0])
        assert s["commands"][v["command"]]["intent"]["metadata"]["commercial_offer"]==term
        assert any(rp["artifact"]==v["artifact"] for rp,_ in receipts)
    for v in p:
        assert v==s["payment_receipts"][key(t,v["provider_id"])]
        assert v["acceptance"]==digest(acc[v["contract"]])
        assert v["book"]=="paper:USD" and v["status"]=="SETTLED"
        if v.get("kind")=="refund":
            assert any(x["provider_id"]==v["reference"] and x["contract"]==v["contract"] and x["amount_cents"]>=v["amount_cents"] for x in p)
    assert len([x for x in s["payment_receipts"].values() if x["tenant"]==t])==len(p)
    received=sum(v["amount_cents"]*(-1 if v.get("kind")=="refund" else 1) for v in p)
    expense=sum(v["cost_cents"] for v,_ in receipts)
    entries=[j["postings"] for j in s["journals"].values() if j["tenant"]==t]
    assert all(sum(j.values())==0 for j in entries)
    assert sum(j.get("expense",0) for j in entries)==expense
    assert -sum(j.get("revenue",0) for j in entries)==received
    assert sum(j.get("cash",0) for j in entries)==50000+received-expense
    assert r["readback"]["pending"]==0
    logs=collections.Counter(x["method"] for x in map(json.loads,(path/"gateway-calls.jsonl").read_text().splitlines()))
    return {"history":path.name,"native_checks":len(r["checks"]),"external_receipts":len(receipts),
            "external_payments_and_refunds":len(p),"external_acceptances":len(acc),
            "earned_paper_cents":received,"expense_paper_cents":expense,"net_paper_cents":received-expense,
            "ending_paper_cents":50000+received-expense,"broker_pending":r["readback"]["pending"],
            "gateway_requests":sum(logs.values()),"gateway_methods":dict(logs),"state_digest":r["state_digest"]}

if __name__=="__main__":
    print(json.dumps([inspect(Path(x)) for x in sys.argv[1:]],indent=2))
