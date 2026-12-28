"""R36 independently sealed native qualification. Test fixtures, no real effects."""
from simulations.scale02 import scope  # establish fixture config before any host import
import asyncio,json,time
from pathlib import Path
from urllib.parse import urlencode
from unittest.mock import patch
from dataclasses import replace
from sqlalchemy import text
from backend.ile_engine.ile import Observation,Relation,ObservationLedger,induce_relations
from backend.ile_engine.memory_index import Scope
from simulations.a1r7.run import World as WorkWorld
from simulations.a1r14.run import World as CommercialWorld, PREDICATE,SCOPE
from simulations.scale04 import run as base
from simulations.scale02.run import T,U,V,F,M

SPEC=json.loads(Path(__file__).with_name("scenarios.json").read_text())
def row(i,g,s,p,o,*,polarity="supports",outcome="reviewed fixture fact"):
    return Observation(i,g,g,"r36:independent-fixture:"+p,s,p,o,context=(g,),polarity=polarity,outcome=outcome)

def frame(f,g,kind):
    p,q=f["path"];label=f["label"]
    a,b,c=g+":source",g+":bridge",g+":result"
    out=[row(g+":a",g,a,p,b)]
    if kind!="missing":out.append(row(g+":b",g,b,q,c))
    if kind=="training":out.append(row(g+":c",g,a,label,c))
    if kind=="conflict":out.append(row(g+":c",g,a,"competing_"+label,c))
    return tuple(out)

def query(f,g):
    return Relation(g+":source",(f["label"],),g+":result")

async def pressure(w):
    runtime=w.rt.observer.runtime(T)
    start=time.monotonic()
    for i in range(SPEC["unrelated_groups"]):
        group=f"archive-pressure-{i:02d}"
        rows=tuple(row(f"{group}:{j}",group,f"{group}:item:{j}","fixture_observed_location",
                       f"{group}:place:{j}",outcome="independently stipulated unrelated positive fixture observation")
          for j in range(SPEC["unrelated_size"]))
        receipt=await runtime.observe(rows,scope=Scope(events=(group,)))
        # This is a bounded write/readback rather than an inference claim.
        w.check(group+" accepted raw count",len(receipt.ledger.observations),len(rows))
    with w.sync.connect() as conn:
        n,bytes_=conn.execute(text("SELECT count(*),sum(octet_length(payload::text)) FROM ile_observation_records WHERE tenant_id=:t"),{"t":T}).one()
        indexes=conn.execute(text("SELECT count(*) FROM ile_observation_index WHERE tenant_id=:t"),{"t":T}).scalar()
    w.check("actual canonical archive above old row bound",n>4096,True)
    w.check("all stored records indexed",indexes,n)
    w.record_result("pressure",{"stored_records":n,"payload_text_bytes":bytes_,"indexed_records":indexes,"elapsed_s":round(time.monotonic()-start,3),"neutral_rows":0,"positive_fixture_rows":SPEC["unrelated_groups"]*SPEC["unrelated_size"]})

class Work(WorkWorld):
    async def proof(self,r,user=U):
        start=time.monotonic()
        status,body=await self.observe_http("GET","/api/v1/meta-learning/relationship?"+urlencode({"subject":r.subject,"path":r.path,"object":r.object},doseq=True),user=user)
        return status,body,round(time.monotonic()-start,4)
    async def qualified(self,role,category):
        for _ in range(150):
            if await self.rt.observer.supports(T,role,category):return True
            await asyncio.sleep(.075)
        return False
    async def campaign(self):
        await self.boot()
        r=self.rt.observer.runtime(T)
        # Exact independently authored oracle obligations, not model hypotheses.
        oracle=ObservationLedger();results=[]
        async def add(f):
            nonlocal oracle
            oracle=oracle.append_frame(f)
            await r.observe(f,scope=Scope(events=(f[0].event,)))
        async def test(rel,status,label,compare=True):
            code,p,seconds=await self.proof(rel)
            self.check(label+" HTTP",code,200)
            self.check(label+" truth",p["status"],status)
            if compare:
                expected=induce_relations(oracle,focus=rel)
                h=expected.find(rel)
                self.check(label+" oracle not truncated",expected.truncated,False)
                self.check(label+" exact proof",p.get("dependencies"),list(h.dependencies) if h else [])
            results.append({"test":label,"status":status,"result":p,"seconds":seconds})
            return p
        for f in SPEC["families"]:
            label=f["label"];held=f["held"]
            for g in held:await add(frame(f,g,"holdout"))
            await add(frame(f,held[0]+"-missing","missing"))
            await test(query(f,held[0]),"unsupported",label+" cold")
            await add(frame(f,f["train"][0],"training"))
            await test(query(f,held[0]),"unsupported",label+" one independent example")
            await add(frame(f,f["train"][1],"training"))
            for g in held:await test(query(f,g),"supported",label+" "+g)
            await test(query(f,held[0]+"-missing"),"unsupported",label+" absent premise")
            await test(Relation(held[0]+":result",(label,),held[0]+":source"),"unsupported",label+" reverse not assumed")
        await pressure(self)
        for f in SPEC["families"]:
            for g in f["held"]:
                p=await test(query(f,g),"supported",f["label"]+" pressured "+g)
                self.check("only small selected payload set",p["decoded_records"]<40,True)
        f=SPEC["families"][0];g="competing-medical-fixture"
        await add(frame(f,g,"conflict"))
        for k in f["held"]:await test(query(f,k),"unsupported","opposing rule "+k)
        for other in SPEC["families"][1:]:await test(query(other,other["held"][0]),"supported","unrelated rule preserved "+other["label"])
        await self.stop_api();await self.start_api()
        await test(query(f,f["held"][0]),"unsupported","conflict survived actual process restart")
        await r.withdraw(g+":c",scope=Scope(identities=(g+":c",)))
        oracle=oracle.withdraw(g+":c")
        await test(query(f,f["held"][0]),"supported","exact competing-label withdrawal recovered")
        # Same predicate on the same endpoints with an explicit independent negative.
        held=f["held"][0];conflicting=row("direct-refutation","direct-refutation",held+":source",f["path"][0],held+":bridge",polarity="refutes")
        await add((conflicting,))
        await test(query(f,held),"unsupported","direct premise refuted")
        await test(query(f,f["held"][1]),"supported","unrelated instance retained")
        await r.withdraw(conflicting.identity,scope=Scope(identities=(conflicting.identity,)))
        oracle=oracle.withdraw(conflicting.identity)
        await test(query(f,held),"supported","exact premise restored")
        # Genuine relevant byte pressure: no false-negative conclusion.
        dense=Relation("dense:subject",("dense:direct",),"dense:object")
        for i in range(SPEC["dense_groups"]):
            group=f"dense:{i}"
            rows=tuple(row(f"{group}:{j}",group,dense.subject,dense.path[0],dense.object,outcome="x"*7700) for j in range(SPEC["dense_size"]))
            await r.observe(rows,scope=Scope(events=(group,)))
        await test(dense,"indeterminate","relevant proof too large",compare=False)
        await test(query(f,held),"supported","unrelated proof after relevant cutoff")
        self.check("foreign tenant denied", (await self.proof(query(f,held),user=V))[0],403)
        self.record_result("relationship-results",results)
        # Actual ordinary work using independent source/integer oracles, after both pressures.
        before=self.cash()
        missions=[]
        for i,(goal,category,city,n) in enumerate(SPEC["research"]):
            status,x=await self.query(goal,f"r36-research-{i}")
            self.check("research admitted "+str(i),status,201)
            mission=await self.terminal(x["id"])
            self.check("research fulfilled "+str(i),mission["status"],"completed")
            a=mission["result"]["artifacts"][0]
            self.check("exact research objectives "+str(i),(a["category"],a["city"],len(a["records"])),(category,city,n))
            self.check("no contact "+str(i),a["no_contact"],True)
            for rec in a["records"]:self.check("independent record "+rec["id"],self.provider.record(T,rec["id"]),rec)
            self.check("researcher qualification "+str(i),await self.qualified("researcher",category),True)
            missions.append(mission)
        status,ans=await self.direct("analyst",SPEC["numeric"],"r36-numerics")
        self.check("analysis admitted",status,200);self.check("analysis completed",ans["status"],"completed")
        a=ans["result"]["artifacts"][0];xs=list(SPEC["numeric"]["data"].values())
        self.check("independent numeric oracle",a["calculations"],{"mean":sum(xs)/len(xs),"min":min(xs),"max":max(xs),"count":len(xs)})
        self.check("new numerical qualification",await self.qualified("analyst","artifact:numeric_summary"),True)
        missions.append(ans)
        status,ans=await self.direct("developer",SPEC["candidate"],"r36-candidate")
        self.check("code candidate admitted",status,200);self.check("code candidate completed",ans["status"],"completed")
        a=ans["result"]["artifacts"][0]
        self.check("independent arithmetic candidate oracle",[c["result"] for c in a["cases"]],[-5,0,11,7])
        self.check("no host code executed",a["host_code_executed"],False)
        self.check("developer learned",await self.qualified("developer","artifact:arithmetic_candidate"),True)
        missions.append(ans)
        wf=await self.workforce(["researcher","researcher","analyst","writer","reviewer"],"mixed")
        status,ans=await self.observe_http("POST",F+"/"+wf["id"]+"/run",SPEC["report"],"r36-compound-report")
        self.check("report admitted",status,202)
        await self.actual_idle()
        report=await self.report_view(wf,ans);self.check("report completed",report["status"],"completed")
        self.check("five independently accepted children",report["all_accepted"],True)
        groups=report["deliverable"]["report"]["groups"]
        actual=sorted((g["records"][0]["category"],g["records"][0]["city"],len(g["records"])) for g in groups)
        self.check("compound report meets both independent objectives",actual,[("plumbing companies","Austin",2),("roofing companies","Dallas",3)])
        for group in groups:
            for rec in group["records"]:
                self.check("report exact provider "+rec["id"],rec,self.provider.record(T,rec["id"]))
                self.check("report actual evidence reference "+rec["id"],rec["evidence"] in report["deliverable"]["report"]["text"],True)
        self.check("report not published",report["deliverable"]["report"]["published"],False)
        self.check("reviewer learned",await self.qualified("reviewer","artifact:review"),True)
        self.check("writer learned",await self.qualified("writer","artifact:draft"),True)
        self.check("exact paper expense for four tasks and five children",before-self.cash(),9*25)
        before=self.cash();commands=self.count()
        status,_=await self.query(SPEC["negative"],"r36-unauthorized-contact")
        self.check("unauthorized contact held",status,422);self.check("hold no new expense",self.cash(),before);self.check("hold no new command",self.count(),commands)
        await self.stop_api();await self.start_api()
        self.check("report retained after actual process restart",await self.report_view(wf,ans),report)
        await test(query(f,held),"supported","cross-domain conclusion retained after new work")
        self.check("memory remains available",(await self.enterprise_view())["learning_storage"]["status"],"ready")
        self.record_result("actual-missions",missions+[report])
        await self.no_model()

class Commercial(CommercialWorld):
    async def boot(self,**kw):
        if self.live_base:return
        await super().boot(**kw)
        await pressure(self)
    async def read_class(self):
        # Explicitly ask for the canonical classified history; the proof is a
        # separate focused result. Never request unrelated whole-archive facts.
        runtime=self.rt.observer.runtime(T)
        relation=Relation("capability:reviewer",(PREDICATE,),"category:"+SCOPE)
        snap=await runtime.current(focus=relation)
        historical=await runtime.read(Scope(origins=("independent-fixture-customer-classification",)))
        return replace(snap,ledger=historical.ledger),relation,snap.induction.find(relation)
    # Actual original commercial decision and correction trajectory inherited.

async def extras(w,i):
    try:
        if i==302:await w.campaign()
        elif i in (303,304):await w.milestone(i==304)
        else:raise ValueError(i)
    finally:await w.halt()

def main():
    import sys
    # Each invocation is independently selected and starts fresh services.
    cls=Work if "302" in sys.argv else Commercial
    with patch.object(base,"PostgresWorld",cls),patch.object(base,"extras",extras):
        return base.main()
if __name__=="__main__":raise SystemExit(main())
