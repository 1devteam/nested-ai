"""Native selective archive: empty baseline, independent synthetic pressure,
exact cross-domain proofs, actual configured entrypoint and retained work."""
from urllib.parse import urlencode
from unittest.mock import patch
from sqlalchemy import text
from simulations.a1r7.run import World as PriorWorld
from simulations.scale04 import run as base
from simulations.scale02.run import T,U,V
from backend.ile_engine.ile import Observation,Relation,ObservationLedger,induce_relations
from backend.ile_engine.memory_index import Scope

def row(i,s,p,o,g,polarity="supports",**kw):
    return Observation(i,g,g,"fixture:review:"+p,s,p,o,context=(g,),polarity=polarity,**kw)

def lesson(g,label):
    return (row(g+":a",g+":obligation","requires",g+":evidence",g),
            row(g+":b",g+":evidence","establishes",g+":fulfilled",g),
            row(g+":c",g+":obligation",label,g+":fulfilled",g))

class World(PriorWorld):
    async def proof(self,relation,user=U):
        url="/api/v1/meta-learning/relationship?"+urlencode({"subject":relation.subject,"path":relation.path,"object":relation.object},doseq=True)
        return await self.observe_http("GET",url,user=user)

    async def archive(self):
        await self.boot()
        r=self.rt.observer.runtime(T)
        # Boot creates existing system facts only, none of the test lessons.
        fresh=await r.read(Scope(subjects=("accounting:obligation",)))
        self.check("no earlier accounting memory",len(fresh.ledger.observations),0)
        examples=lesson("accounting","verified_fulfilled")+lesson("transport","verified_fulfilled")
        novel=(row("novel:a","manufacturing:obligation","requires","manufacturing:evidence","novel"),
               row("novel:b","manufacturing:evidence","establishes","manufacturing:fulfilled","novel"))
        rel=Relation("manufacturing:obligation",("verified_fulfilled",),"manufacturing:fulfilled")
        reference=ObservationLedger()
        for frame in (examples[:3],examples[3:],novel):
            reference=reference.append_frame(frame)
            await r.observe(frame,scope=Scope(events=(frame[0].event,)))
        expected=induce_relations(reference,focus=rel).find(rel)
        self.check("independently computed small reference",expected is not None,True)
        # The old 2 MB and 4096 row limits are both crossed in actual native
        # PostgreSQL; these test-only neutral observations establish no fact.
        for i in range(18):
            group=f"pressure:{i}"
            rows=tuple(Observation(f"{group}:{j}",group,group,"fixture:neutral-pressure",
              f"{group}:subject:{j}","noise",f"{group}:object:{j}",
              outcome=("x"*7700 if i<2 else "historical neutral evidence")) for j in range(240))
            await r.observe(rows,scope=Scope(events=(group,)))
        # Independently count archive rows; the proof must not decode pressure.
        with self.sync.connect() as conn:
            count,bytes_=conn.execute(text("SELECT count(*),sum(octet_length(payload::text)) FROM ile_observation_records WHERE tenant_id=:t"),{"t":T}).one()
            idx=conn.execute(text("SELECT count(*) FROM ile_observation_index WHERE tenant_id=:t"),{"t":T}).scalar()
        self.check("archive exceeds old row limit",count>4096,True)
        self.check("archive exceeds old byte limit",bytes_>2_000_000,True)
        self.check("one index per accepted archive row",idx,count)
        status,proof=await self.proof(rel)
        self.check("authenticated selective proof",status,200)
        self.check("exact novel cross-domain result",proof["status"],"supported")
        self.check("exact full reference proof IDs",proof["dependencies"],list(expected.dependencies))
        self.check("eight original payloads hydrated, not 4320 pressure rows",proof["decoded_records"],8)
        self.check("archive size reported honestly",proof["stored_records"],count)
        self.check("eight observations in working proof",proof["working_observations"],8)
        self.record_result("archive-proof-before",proof)
        # A different domain offers a contradictory rule. It must be
        # rehydrated even though it has never been part of the focused question.
        conflict=lesson("medicine","other_result")
        await r.observe(conflict,scope=Scope(events=("medicine",)))
        status,contested=await self.proof(rel)
        self.check("dormant competing evidence suspends learning",contested["status"],"unsupported")
        self.check("competing cold group rehydrated",contested["decoded_records"],11)
        await self.stop_api();await self.start_api()
        self.check("contradiction survived process restart",(await self.proof(rel))[1]["status"],"unsupported")
        await r.withdraw("medicine:c",scope=Scope(identities=("medicine:c",)))
        status,recovered=await self.proof(rel)
        self.check("withdrawal restores same exact proof",recovered["dependencies"],proof["dependencies"])
        self.check("withdrawal supports appropriate conclusion",recovered["status"],"supported")
        foreign_status,_=await self.proof(rel,user=V)
        self.check("foreign access remains denied",foreign_status,403)
        # Real configured fixture work still proceeds after archive growth.
        before=self.cash()
        status,mission=await self.query("Find 2 roofers in Dallas. Do not contact anyone.","after-archive")
        self.check("new mission admitted after old capacity ceiling",status,201)
        completed=await self.terminal(mission["id"])
        self.check("new work independently fulfilled",completed["status"],"completed")
        import asyncio
        for _ in range(200):
            learned=await self.rt.observer.supports(T,"researcher","roofing companies")
            if learned: break
            await asyncio.sleep(.075)
        self.check("verified learning after archive pressure",await self.rt.observer.supports(T,"researcher","roofing companies"),True)
        self.check("one paper-only expense",self.cash(),before-25)
        self.check("archive availability separate from working proof",(await self.enterprise_view())["learning_storage"]["status"],"ready")
        self.record_result("archive-proof-after",recovered)
        self.record_result("archive-size",{"raw_records":count,"payload_sql_bytes":bytes_,"index_rows":idx})
        await self.no_model()

async def extras(w,i):
    try:await w.archive()
    finally:await w.halt()

def main():
    with patch.object(base,"PostgresWorld",World),patch.object(base,"extras",extras):
        return base.main()
if __name__=="__main__":raise SystemExit(main())
