"""Actual model-disabled public-source frame persistence/reconstruction."""
import asyncio
from unittest.mock import patch
from urllib.parse import urlencode
from sqlalchemy import text

from simulations.a1r8.run import World as PublicWorld
from simulations.scale04 import run as base
from simulations.scale02.run import T, U, V, F, M
from backend.ile_engine.ile.frames import MARKER, ORIGIN, decode, frame_read

ROOT="/api/v1/meta-learning"

class World(PublicWorld):
    async def relationship(self, subject, path, obj, user=U):
        params=[("subject",subject),*[("path",p) for p in path],("object",obj)]
        return await self.observe_http("GET",ROOT+"/relationship?"+urlencode(params),user=user)

    async def memory_realization(self):
        # Retain actual R8 original native proof, source boundary, authority
        # controls and restart; this is a new case with extra memory witnesses.
        await self.real_direct()
        frames=[]
        for _ in range(200):
            ledger=await self.ledger()
            frames=[r for r in ledger.ledger.observations if r.relationship==MARKER]
            if len(frames)==5:break
            await asyncio.sleep(.075)
        self.check("five independently accepted source record frames",len(frames),5)
        state=self.repo.tenant_snapshot(T)
        for f in frames:
            d=decode(f)
            proofs=[p for p in state["proofs"].values() if p["provider_id"]==d["receipt"]]
            self.check("receipt unique "+f.identity,len(proofs),1)
            from backend.core.execution.identity import fingerprint
            a=self.provider.artifact(T,d["receipt"])
            self.check("independent artifact digest",fingerprint(a),proofs[0]["artifact"])
            i=a["records"].index(d["record"])
            self.check("exact original provider assertion "+f.identity,d["assertion"],a["source_assertions"][i])
            self.check("exact original source timestamp "+f.identity,d["observed_at"],a["source_observed_at"])
            status,x=await self.observe_http("GET",ROOT+"/source-frame?"+urlencode({"identity":f.identity}))
            self.check("native frame endpoint",status,200)
            self.check("exact raw retained record",x["record"],d["record"])
            self.check("exact raw retained assertion",x["assertion"],d["assertion"])
            self.check("native frame role values",x["role_values"]["assertion:contractor_trade"],d["assertion"]["contractor_trade"])
        a=frames[0];b=frames[-1];va=frame_read(a);vb=frame_read(b)
        lookup=ROOT+"/source-lookup?"+urlencode([("role","name"),("value",va["role_values"]["name"]),("role","id"),("value",va["role_values"]["id"])])
        code,found=await self.observe_http("GET",lookup)
        self.check("source recall without evidence identity",code,200)
        self.check("exact factual role match",found["records"],[{**va,"withdrawn":False}])
        self.check("only one factual anchor hydrated",found["decoded_records"],1)
        code,_=await self.observe_http("GET",lookup,user=V)
        self.check("foreign factual recall denied",code,403)
        async def expected(frame,view,path,subject,obj,status="supported"):
            code,answer=await self.relationship(subject,path,obj)
            self.check("native role query status",code,200)
            self.check("native role conclusion "+status,answer["status"],status)
            return answer
        forward=await expected(a,va,["source-record:has:name"],a.identity,va["role_nodes"]["name"])
        reverse=await expected(a,va,["source-record:in:name"],va["role_nodes"]["name"],a.identity)
        reconstructed=await expected(a,va,["source-record:in:name","source-record:has:assertion:contractor_trade"],va["role_nodes"]["name"],va["role_nodes"]["assertion:contractor_trade"])
        self.check("derived native relation depth",reconstructed["depth"],1)
        self.check("forward exact virtual proof",forward["dependencies"],[a.identity+":has:name"])
        self.check("reverse exact virtual proof",reverse["dependencies"],[a.identity+":in:name"])
        self.check("derived exact two views",sorted(reconstructed["dependencies"]),sorted([a.identity+":in:name",a.identity+":has:assertion:contractor_trade"]))
        await expected(a,va,["source-record:in:name","source-record:has:assertion:contractor_trade"],va["role_nodes"]["name"],vb["role_nodes"]["assertion:contractor_trade"],"unsupported")
        # Independent SQL observes raw records, not virtual directions.
        with self.sync.connect() as conn:
            n=conn.execute(text("SELECT count(*) FROM ile_observation_records WHERE tenant_id=:t AND origin=:o"),{"t":T,"o":ORIGIN}).scalar()
            bad=conn.execute(text("SELECT count(*) FROM ile_observation_records WHERE tenant_id=:t AND origin=:o AND payload ->> 'relationship' <> :m"),{"t":T,"o":ORIGIN,"m":MARKER}).scalar()
            self.check("only one durable source anchor per record",n,5)
            self.check("zero persisted virtual source-role rows",bad,0)
        # Cross-tenant ordinary API reads reveal neither frame nor role proof.
        code,_=await self.observe_http("GET",ROOT+"/source-frame?"+urlencode({"identity":a.identity}),user=V)
        self.check("foreign source frame inaccessible",code,403)
        code,x=await self.relationship(a.identity,["source-record:has:name"],va["role_nodes"]["name"],user=V)
        self.check("foreign relationship scoped read",code,403)
        # Real process restart uses exact stored evidence; no provider request.
        await self.stop_api();await self.start_api()
        code,x=await self.relationship(va["role_nodes"]["name"],["source-record:in:name","source-record:has:assertion:contractor_trade"],va["role_nodes"]["assertion:contractor_trade"])
        self.check("same derived proof after restart",x,reconstructed)
        self.check("content recall survives restart",(await self.observe_http("GET",lookup))[1],found)
        self.check("no refetch to reconstruct historic data",(await self.req("GET","/health",user=None))["public_source_last_read"]["discovery_requests"],0)
        # Explicit source-frame correction through the established private
        # evidence owner, authorized only in disposable witness.
        try:
            await self.rt.observer.runtime(T).withdraw(a.identity+":has:name")
        except ValueError:pass
        else:raise AssertionError("virtual view withdrawal must require source anchor")
        await self.rt.observer.runtime(T).withdraw(a.identity)
        await expected(a,va,["source-record:has:name"],a.identity,va["role_nodes"]["name"],"unsupported")
        await expected(b,vb,["source-record:has:name"],b.identity,vb["role_nodes"]["name"])
        code,x=await self.observe_http("GET",ROOT+"/source-frame?"+urlencode({"identity":a.identity}))
        self.check("withdrawn original source remains available",x["withdrawn"],True)
        self.check("withdrawn original storage retained",x["record"],va["record"])
        self.check("content recall identifies corrected record",(await self.observe_http("GET",lookup))[1]["records"],[{**va,"withdrawn":True}])
        self.check("capability evidence independent of factual correction",await self.rt.observer.supports(T,"researcher","hvac companies"),True)
        self.record_result("native-source-frames",[frame_read(r) for r in frames])
        self.record_result("forward-reverse-derived",{"forward":forward,"reverse":reverse,"derived":reconstructed})
        # The source's pre-existing 10-record upper bound must not become
        # an accidental 256-virtual-row write failure after reconstruction.
        before_cost=self.cash()
        status,r=await self.query("Find 10 HVAC companies in Austin. Do not contact anyone.","actual-ten-source-frames")
        self.check("maximum source request admitted",status,201)
        v=await self.terminal(r["id"])
        self.check("maximum source request completed",v["status"],"completed")
        artifact=v["result"]["artifacts"][0]
        self.check("maximum actual source records",len(artifact["records"]),10)
        await self.independent(artifact["records"],artifact["source_assertions"],"ten-source")
        for _ in range(200):
            current=await self.ledger()
            anchors=[r for r in current.ledger.observations if r.relationship==MARKER]
            if len(anchors)==15:break
            await asyncio.sleep(.075)
        self.check("ten compact anchors atomically appended",len(anchors),15)
        self.check("one paper research expense",self.cash(),before_cost-25)
        with self.sync.connect() as conn:
            n=conn.execute(text("SELECT count(*) FROM ile_observation_records WHERE tenant_id=:t AND origin=:o"),{"t":T,"o":ORIGIN}).scalar()
            self.check("only fifteen native stored anchors",n,15)
        await self.no_model()

async def extras(w,i):
    try:await w.memory_realization()
    finally:await w.halt()

def main():
    with patch.object(base,"PostgresWorld",World),patch.object(base,"extras",extras):
        return base.main()
if __name__=="__main__":raise SystemExit(main())
