"""Independent verification of persisted PostgreSQL COPY dumps and fixture provider effects."""
from pathlib import Path
import argparse,json,re,sqlite3,hashlib,xml.etree.ElementTree as ET,tempfile,shutil
def sha(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
def require(v,message):
    if not v:raise ValueError(message)
def read(p):return json.loads(p.read_text())
def unescape(x):
    if x=="\\N":return None
    trans={"b":"\b","f":"\f","n":"\n","r":"\r","t":"\t","v":"\v","\\":"\\"}
    return re.sub(r"\\(.)",lambda m:trans.get(m[1],m[1]),x)
def copies(path):
    tables={};name=None;cols=[]
    for line in path.read_text().splitlines():
        if line.startswith("COPY public.") and line.endswith(" FROM stdin;"):
            name,columns=line.removeprefix("COPY public.").split(" (",1)
            cols=columns.removesuffix(") FROM stdin;").split(", ")
            tables[name]=[]
        elif line=="\\.":name=None
        elif name:tables[name].append(dict(zip(cols,map(unescape,line.split("\t")))))
    return tables
def verify_case(path,r):
    require(r["status"]=="PASS" and r.get("error") is None,f"failure {path}")
    require(all(c.get("pass_") is True and sha(c["actual"])==sha(c["expected"]) for c in r["checks"]),f"check divergence {path}")
    tables=copies(path/"database-readback.sql")
    state={k:{} for k in ("commands","keys","attempts","effects","receipts","events","schedules","occurrences","plans","bindings","books","reservations","journals","proofs","acceptances","payment_receipts")}
    for x in tables["execution_records"]:state[x["bucket"]][x["id"]]=json.loads(x["body"])
    require(sha(state)==r["state_digest"],f"raw PostgreSQL dump state divergence {path}")
    if (path/"state.json").exists():require(sha(read(path/"state.json"))==r["state_digest"],f"export divergence {path}")
    with tempfile.TemporaryDirectory() as tmp:
        db=Path(tmp)/"provider.sqlite"
        shutil.copy2(path/"provider.sqlite",db)
        wal=path/"provider.sqlite-wal"
        if wal.exists():shutil.copy2(wal,db.with_name("provider.sqlite-wal"))
        c=sqlite3.connect(db)
        providers={}
        for tenant,rid,command,effect,body,artifact in c.execute("SELECT tenant,rid,command,effect,body,artifact FROM receipts"):
            b=json.loads(body);a=json.loads(artifact)
            require(b["tenant"]==tenant and b["provider_id"]==rid and b["command"]==command and b["effect"]==effect and b["result_digest"]==sha(a)==b["artifact"],"independent provider identity")
            providers[json.dumps([tenant,rid],separators=(",",":"))]=b
        for k,rr in state["receipts"].items():
            require(k in providers and sha(providers[k])==rr["digest"],f"missing independent provider receipt {path}")
        c.close()
    acks=tables["execution_delivery_acks"]
    require(all(x["event_id"] in state["events"] and int(x["sequence"])>0 for x in acks),"outbox ack mismatch")
    assets={x["id"]:x for x in tables.get("governance_assets",[])}
    lineage=tables.get("governance_lineage_events",[])
    completions=[x for x in lineage if x["event_type"]=="mission_completed"]
    require(all(x["asset_id"] in assets and x["actor_id"]==x["asset_id"] for x in completions),"lineage relation missing registered agent")
    audits=tables.get("governance_audit_events",[])
    require(all(not x["asset_id"] or (x["asset_id"] in assets and assets[x["asset_id"]]["tenant_id"]==x["tenant_id"]) for x in audits),"cross-tenant governance lineage")
    learning=[x for x in tables["ile_observation_records"] if x["origin"]=="independent-fixture-delivery"]
    return {"state_digest":sha(state),"providers":len(providers),"acks":len(acks),"learning":len(learning),"registered":len(assets),"lineage_completions":len(completions)}
def main():
    p=argparse.ArgumentParser()
    for n in ("application","interruptions","shadow","regression","prior","out"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    rows=read(a.application/"summary.json")
    require([r["case"] for r in rows]==list(range(1,52)),"application coverage")
    prior={r["case"]:r for r in read(a.prior/"summary.json")}
    proof={}
    for r in rows:
        case=r["case"];receipt=read(a.application/f"H{case:02d}"/"receipt.json")
        x=verify_case(a.application/f"H{case:02d}",receipt)
        require(x["state_digest"]==r["state_digest"],"summary divergence")
        if case<=44:require(x["state_digest"]==prior[case]["state_digest"],f"retained state divergence H{case:02d}")
        proof[str(case)]=x
    require(proof["50"]["providers"]==proof["50"]["learning"]==proof["50"]["lineage_completions"]==32,"scale outcome/learning/governance persistence")
    require(proof["50"]["registered"]==32,"scale governance asset count")
    ir=read(a.interruptions/"summary.json")
    require({r["boundary"] for r in ir}=={"after_claim","after_intent","after_provider","after_receipt","broker_restart"} and len(ir)==5,"interruptions coverage")
    for r in ir:verify_case(a.interruptions/r["boundary"],r)
    sh=read(a.shadow/"summary.json")
    require(sh["calls"]==sh["completed"] and not any(sh[k] for k in ("errors","dropped","remaining_active","omitted_identity")),"Shadow integrity")
    require({r["case"] for r in sh["receipts"]}=={3,13,26,30},"Shadow coverage")
    for r in sh["receipts"]:require(verify_case(a.shadow/f'H{r["case"]:02d}',r)["state_digest"]==proof[str(r["case"])]["state_digest"],"observer interference")
    cases=ET.parse(a.regression).getroot().findall(".//testcase")
    require(len(cases)==631 and not any(c.find(k) is not None for c in cases for k in ("failure","error","skipped")),"native controls")
    out={"status":"PASS","application":len(rows),"retained_exact":44,"assertions":sum(r["checks"] for r in rows),"interruption":5,
         "shadow":4,"shadow_segments":sh["completed"],"native":len(cases),"proof":proof,"scope":"actual PostgreSQL and NATS transport, synthetic provider and model"}
    a.out.write_text(json.dumps(out,indent=2))
if __name__=="__main__":main()
