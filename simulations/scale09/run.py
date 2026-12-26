"""Native lifespan, actual durable governance, reciprocal decisions. Fixture only."""
from simulations.scale02 import scope
import asyncio,json,os,traceback
from pathlib import Path
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
os.environ["RATE_LIMIT_ENABLED"]="false"
from simulations.scale08.run import CycleWorld,USER
from simulations.scale04 import run as base
from simulations.scale02.run import T,B,U,V,W,GOAL,OTHER,M,S
from simulations.scale06.run import C as CAMPAIGNS,R
from backend.database.session import SessionLocal
from backend.database.models import Tenant
from backend.database.governance_models import (
    GovernanceAsset,GovernanceApproval,GovernanceAuditEvent,GovernancePolicy,
    AssetType,AssetStatus,ComplianceStatus,RiskTier,PolicyStatus as DBStatus,
)
from backend.database.repositories.policy_repository import PolicyRepository
from backend.agents.compliance.policy_engine import (
    Policy, PolicyStatus, PolicyAction, ActionType, PolicyCondition,ConditionType,ConditionOperator,
)
from backend.core.execution.lifecycle import Grant
from backend.core.execution.identity import fingerprint

AP="/api/v1/approval/requests/"
OPS=["fixture_read_only","coordinate","economic_cycle","campaign_draft","fixture_publish","compensate"]

class NativeWorld(CycleWorld):
    def __init__(self,path,services,reopen=False):
        super().__init__(path,services,reopen)
        self.lifespan_context=None
        self.booted=False
        if not reopen:
            with SessionLocal() as db:
                for t in (T,B):
                    org=db.get(Tenant,t)
                    org.settings={"fixture_governance":{"mode":"fixture","actor":"agent-"+t,
                        "authorities":{U:2,W:4} if t==T else {V:2},
                        "operations":OPS,"max_offer_liability_cents":1000,"max_total_liability_cents":1200}}
                    db.add(GovernanceAsset(id="agent-"+t,name="Scoped fixture work actor",asset_type=AssetType.AGENT,
                        status=AssetStatus.ACTIVE,owner_id=U if t==T else V,tenant_id=t,
                        risk_tier=RiskTier.LIMITED,risk_score=0.2,compliance_status=ComplianceStatus.COMPLIANT,
                        version="fixture-v1"))
                db.commit()
            for t in (T,B):
                self.add_policy(t+"-core",ActionType.ALLOW,tenant=t)

    def add_policy(self,pid,action,*,tenant=T,condition=None,parameters=None):
        pol=Policy(pid,pid,pid,PolicyStatus.ACTIVE,
                   [condition or PolicyCondition(ConditionType.ASSET_TYPE,ConditionOperator.EQUALS,"asset_type","agent")],
                   [PolicyAction(action,parameters or {})],applies_to=["agent"])
        with SessionLocal() as db:
            PolicyRepository(db).create_policy(pid,pid,tenant,U,pol.to_dict(),status=DBStatus.ACTIVE,applies_to=["agent"])

    def set_risk(self,risk):
        with SessionLocal() as db:
            db.get(GovernanceAsset,"agent-"+T).risk_tier=risk
            db.commit()

    def deactivate(self,pid):
        with SessionLocal() as db:
            PolicyRepository(db).deactivate_policy(pid)

    async def boot(self,*,held=False):
        from backend.main import create_application
        delivery=await self.transport()
        self.wake=asyncio.Event()
        if not held:self.wake.set()
        original=delivery.tick
        async def gated():
            await self.wake.wait()
            return await original()
        delivery.tick=gated
        self.app=create_application(candidate=self.rt,delivery=delivery)
        self.lifespan_context=self.app.router.lifespan_context(self.app)
        await self.lifespan_context.__aenter__()
        self.booted=True
        self.check("actual native lifespan ready",(await self.req("GET","/health",user=None))["mode"],"fixture")

    async def wait_until(self,predicate,timeout=28):
        async def wait():
            while not predicate():await asyncio.sleep(.075)
        return await asyncio.wait_for(wait(),timeout)

    async def wait_supported(self,tenant,capability,category):
        # A terminal result commits before ILE's independent observation; use
        # the expected asynchronous convergence, not an instantaneous assertion.
        async def wait():
            while not await self.rt.observer.supports(tenant,capability,category):
                await asyncio.sleep(.075)
        await asyncio.wait_for(wait(),15)
        return True

    async def drain(self):
        await self.wait_until(lambda: not any(r["state"] in ("queued","executing")
                for r in self.repo.snapshot()["commands"].values()))

    async def halt(self):
        if self.lifespan_context is not None:
            await self.lifespan_context.__aexit__(None,None,None)
            self.lifespan_context=None

    async def close(self):
        await self.halt()
        await super().close()

    def decision_inventory(self):
        with SessionLocal() as db:
            return [r.event_data for r in db.query(GovernanceAuditEvent).filter_by(event_type="scoped_execution_decision").all()]

    def readback(self):
        state,proof=super().readback()
        # Read independent native SQL decision/approval records. Compare all
        # canonical bindings, not a report provided by the grant constructor.
        decisions=self.decision_inventory()
        by={d["decision_id"]:d for d in decisions}
        bound=[]
        for command,row in state["commands"].items():
            d=row.get("authorization")
            if d:
                assert by[d["decision_id"]]==d
                assert d["scope"]["intent_digest"]==fingerprint(row["intent"])
                assert (d["scope"]["tenant"],d["scope"]["principal"])==(row["tenant"],row["principal"])
                bound.append(command)
        for oid,row in state["occurrences"].items():
            if d:=row.get("authorization"):assert by[d["decision_id"]]==d
        with SessionLocal() as db:
            proof["approvals"]=[{"id":r.id,"status":r.status.value,"context":r.context,"approved_by":r.approved_by}
                for r in db.query(GovernanceApproval).all()]
        from backend.core.event_sourcing.event_store_impl import EventRecord
        with SessionLocal() as db:
            events=[dict(event_id=r.event_id,version=r.version,data=json.loads(r.data),event_type=r.event_type)
                    for r in db.query(EventRecord).all()]
        if self.booted:
            ep={e["data"].get("canonical_event_id"):e for e in events}
            assert len(ep)==len(events)==len(state["events"])
            for eid,e in state["events"].items():
                assert ep[eid]["version"]==e["version"] and ep[eid]["data"]["canonical_command"]==e["command"]
        proof["native_event_projection"]=events
        proof["governance_decisions"]=decisions
        proof["scoped_commands"]=bound
        return state,proof

async def scenario(w,i):
    ck=w.check
    if i==96:
        await w.boot()
        a=await w.submit()
        await w.drain();await w.completed(a["id"])
        ck("one independent provider search",len(w.calls),1)
        ck("ILE consumes actual accepted outcome",await w.wait_supported(T,"researcher","roofing companies"),True)
        row=w.repo.tenant_snapshot(T)["commands"][w.key(a["id"])]
        ck("native decision binds exact intent",row["authorization"]["scope"]["intent_digest"],fingerprint(row["intent"]))
        projected=await w.app.state.mission_read_model.get_by_id(a["id"])
        ck("existing CQRS consumes canonical terminal event",projected["status"],"completed")
        ck("projection same canonical public ID",projected["id"],a["id"])
        ck("projection terminal receipt identity",projected["result"]["terminal_receipt"],row["terminal_receipt"])
        ck("no legacy Mission row",len((await w.req("GET",M))),1)
        from backend.database.models import Mission,ScheduledJob
        with SessionLocal() as db:
            ck("selected legacy mission mutation absent",db.query(Mission).count(),0)
            ck("selected legacy scheduled job writer absent",db.query(ScheduledJob).count(),0)
        await w.req("POST",R+"/leads/anything/qualify",{},expected=503)
        await w.req("POST","/api/v1/risk/approvals/anything/approve",{"approver_id":U},expected=403)
        await w.req("POST","/api/v1/meta-learning/record-outcome",{},expected=503)
        # A hand-built hash no longer permits an internal admission.
        bad=Grant(T,U,fingerprint(row["intent"]),100000)
        ck("local hash without existing approval decision rejected",w.rt.admit.submit(T,U,"forged",row["intent"],bad),None)
    elif i==97:
        w.set_risk(RiskTier.HIGH)
        await w.boot()
        a=await w.submit(expected=409)
        d=a["detail"]["governance"];ck("pending native decision",d["status"],"pending")
        aid=d["approval_id"];ck("pending creates no command",w.count(),0)
        await w.req("GET",AP+aid,user=V,expected=403)
        await w.req("POST",AP+aid+"/approve",{"approved_by":W},user=U,expected=403)
        await w.req("POST",AP+aid+"/approve",{"approved_by":U},user=U,expected=403)
        approval=await w.req("POST",AP+aid+"/approve",{"approved_by":W},user=W)
        ck("actual approved by independent scoped principal",approval["approved_by"],W)
        b=await w.submit()
        await w.drain();await w.completed(b["id"])
        ck("approved scope one provider search",len(w.calls),1)
        different=await w.submit(OTHER,token="changed",expected=409)
        ck("different intent cannot reuse asset approval",different["detail"]["governance"]["approval_id"]!=aid,True)
        repeated=await w.submit(GOAL,token="distinct-operation",expected=409)
        ck("same goal new operation cannot reuse approval",repeated["detail"]["governance"]["approval_id"]!=aid,True)
        ck("no second command before approval",w.count(),1)
    elif i==98:
        await w.boot(held=True)
        a=await w.submit()
        w.add_policy("deny-liability",ActionType.DENY,condition=PolicyCondition(
            ConditionType.METADATA_FIELD,ConditionOperator.GREATER_EQUAL,"operation.liability",100),
            parameters={"reason":"fixture liability suspended"})
        w.wake.set()
        await w.wait_until(lambda:bool(w.rt.trace))
        ck("revoked policy held queued command",w.repo.tenant_snapshot(T)["commands"][w.key(a["id"])]["state"],"queued")
        ck("no provider effect after changed policy",len(w.calls),0)
        ck("same principal/asset/operation re-evaluated",(await w.submit(token="denied",expected=403))["detail"]["governance"]["reason"],"fixture liability suspended")
        await w.req("POST",M+"/"+a["id"]+"/cancel")
        w.deactivate("deny-liability")
        b=await w.submit(OTHER,token="revised")
        await w.drain();await w.completed(b["id"])
        ck("corrected proposal executed once",len(w.calls),1)
        ck("verified new work learned",await w.wait_supported(T,"researcher","plumbing companies"),True)
        ck("no unsupported learning from denied research",await w.rt.observer.supports(T,"researcher","roofing companies"),False)
    elif i==99:
        await w.boot()
        # Same three-report trajectory plus independently empty action budget as SCALE-08;
        # actual native scheduler wakes and worker reconciles, not manual tick.
        a,_=await w.economic_offer("first",1000,train=True)
        b,_=await w.economic_offer("second",1000)
        hi,_=await w.economic_offer("high",1400)
        other,_=await w.economic_offer("other",1100,OTHER)
        fourth,_=await w.economic_offer("fourth",3000,OTHER)
        start=datetime.now(timezone.utc)-timedelta(minutes=4)
        slots=[(start+timedelta(minutes=j)).isoformat() for j in range(4)]
        w.seed(slots[0],(a,GOAL));w.seed(slots[1],(b,GOAL));w.seed(slots[2],(hi,GOAL),(other,OTHER));w.seed(slots[3],(fourth,OTHER))
        job=await w.econ_job(start=slots[0])
        for offer,status in ((a,"ACCEPTED"),(b,"REJECTED"),(other,"ACCEPTED")):
            await w.wait_until(lambda: any(r.get("intent",{}).get("commercial",{}).get("contract")==offer.identity
                                           and r["state"]=="succeeded" for r in w.repo.snapshot()["commands"].values()),timeout=40)
            await w.external_result(offer,status=status)
        await w.wait_until(lambda: len(w.repo.tenant_snapshot(T)["occurrences"])==4,timeout=35)
        h=await w.history(job)
        ck("actual native nominal cycle selections",[r["decision"]["selected"] for r in h["occurrences"]],[a.identity,b.identity,other.identity,"no_action"])
        ck("same economic behavior $517 paper",w.cash(),51700)
        ck("same cumulative liability",h["committed_liability_cents"],1200)
        ck("no action no mission",h["occurrences"][-1]["run_id"],None)
        ck("scheduler used existing instance",w.app.state.scheduler_service._candidate is w.rt,True)
    elif i==100:
        await w.boot()
        draft=await w.draft()
        ck("native reviewed artifact draft ready",draft["status"],"awaiting_fixture_approval")
        # The historical exact artifact approval remains required; native governance
        # additionally restricts external-effect kind.
        digest=draft["draft"]["binding"]["artifact_digest"] if draft.get("draft") else None
        if digest is None:
            digest=draft["draft_artifact_digest"]
        w.add_policy("deny-publish",ActionType.DENY,condition=PolicyCondition(
            ConditionType.METADATA_FIELD,ConditionOperator.EQUALS,"operation.operation","fixture_publish"),
            parameters={"reason":"publication outside current authority"})
        await w.publish(draft,digest,expected=403)
        w.deactivate("deny-publish")
        await w.publish(draft,digest)
        await w.drain()
        v=await w.campaign_view(draft)
        ck("independent fixture publication retained",v["status"],"fixture_published")
        ck("no actual live posts",v["posts_published"],0)
    elif i==101:
        # Strongest approval across two matched rules; refusal to trust a
        # weaker prior grant or self-issued scope. Explicit missing policy held.
        w.add_policy("requires-officer",ActionType.REQUIRE_APPROVAL,parameters={"min_authority_level":4})
        w.add_policy("requires-operator",ActionType.REQUIRE_APPROVAL,parameters={"min_authority_level":2})
        await w.boot()
        pending=(await w.submit(expected=409))["detail"]["governance"]
        approval=await w.req("GET",AP+pending["approval_id"])
        ck("strictest matching approval preserved",approval["metadata"]["required_authority"],4)
        await w.req("POST",AP+pending["approval_id"]+"/approve",{"approved_by":W},user=W)
        w.deactivate("requires-officer");w.deactivate("requires-operator");w.deactivate(T+"-core")
        denied=await w.submit(expected=403)
        ck("missing durable policy unavailable",denied["detail"]["governance"]["status"],"unavailable")
        ck("no command or provider effect",w.count(),0)
    elif i==102:
        await w.boot(held=True)
        a=await w.submit()
        b=await w.submit()
        ck("admission idempotent across same decision binding",a["id"],b["id"])
        state=w.repo.tenant_snapshot(T)
        event_count=len(state["events"])
        before=state
        # Fault uses actual PostgreSQL transaction, no event projection on rollback.
        def rollback(db):
            w.repo.event(db,w.key(a["id"]),"test_aborted")
            return True
        ck("aborted transition rejected",w.repo.transact(rollback,True,scope=("paper",T)),None)
        ck("aborted canonical state unchanged",w.repo.tenant_snapshot(T),before)
        from backend.core.event_sourcing.event_store_impl import EventRecord
        with SessionLocal() as db:
            ck("no extra EventStore projection after abort",db.query(EventRecord).count(),event_count)
        await w.lifespan_context.__aexit__(None,None,None)
        w.lifespan_context=None
        w.delivery=None;w.bus=None
        w.restart(0)
        await w.boot()
        await w.drain();await w.completed(a["id"])
        ck("native restart executes exactly once",len(w.calls),1)
        ck("native restart retains original decision",
           w.repo.tenant_snapshot(T)["commands"][w.key(a["id"])]["authorization"],
           before["commands"][w.key(a["id"])]["authorization"])
        projected=await w.app.state.mission_read_model.get_by_id(a["id"])
        ck("event projection rebuild after restart",projected["status"],"completed")
    else:raise ValueError(i)

async def extras(w,i):
    try:
        await scenario(w,i)
    finally:
        await w.halt()

def main():
    with patch.object(base,"PostgresWorld",NativeWorld),patch.object(base,"extras",extras):
        return base.main()
if __name__=="__main__":raise SystemExit(main())
