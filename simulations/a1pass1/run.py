"""A1 pass 1: actual native mixed enterprise selection and capacity."""
from simulations.scale02 import scope
from simulations.scale04 import run as base
from simulations.scale11 import run as prior
from simulations.scale02.run import T,U,W,GOAL,OTHER,F,S
from simulations.scale08.run import slot,USER
from backend.database.models import Tenant
from backend.database.session import SessionLocal
from backend.core.execution.economic_cycle import EconomicCycle
from backend.core.execution.identity import fingerprint
from backend.core.execution.workforce import Workforce
from backend.economy.treasury.allocation import Allocation,InternalOpportunity
from unittest.mock import patch
from dataclasses import replace
from langchain_core.messages import AIMessage
import json

class EnterpriseWorld(prior.PortfolioWorld):
    def __init__(self,path,services,reopen=False):
        super().__init__(path,services,reopen)
        if not reopen and int(path.name[1:])>=133 and path.name!="H133":
            self.delegate_enterprise()
    def delegate_enterprise(self):
        with SessionLocal() as db:
            org=db.get(Tenant,T)
            cfg=dict(org.settings["fixture_governance"])
            cfg.update(max_internal_liability_cents=800,max_internal_priority=10,
                       internal_work_kinds=["research","learning","improvement"])
            org.settings={**org.settings,"fixture_governance":cfg};db.commit()
    def factory(self):
        ex=super().factory()
        llm=ex.llm_service.get_llm.return_value
        old=llm.ainvoke.side_effect
        async def one_researcher(messages):
            prompt=messages[-1].content
            if '"sub_missions"' in prompt and "Available agent roles: researcher\n" in prompt:
                goal=next((x[6:] for x in prompt.splitlines() if x.startswith("Goal: ")),None)
                return AIMessage(content=json.dumps({"pipeline_type":"sequential",
                          "sub_missions":[{"role":"researcher","goal":goal,"depends_on":[]}]}))
            return await old(messages)
        llm.ainvoke.side_effect=one_researcher
        return ex
    async def internal(self,name="learn",goal=GOAL,kind="learning",priority=3,wf=None,expiry=500,principal=U):
        import uuid
        from types import SimpleNamespace
        from backend.api.routes import workforces
        if wf is None:
            with patch.object(workforces,"uuid",SimpleNamespace(uuid4=lambda:uuid.uuid5(uuid.NAMESPACE_URL,"internal:"+self.path.name+":"+name))):
                wf=await self.req("POST",F,{"name":"internal knowledge workforce","roles":[{"role":"researcher"}],"pipeline_type":"sequential"},expected=201)
        category="roofing companies" if goal==GOAL else "plumbing companies"
        o=InternalOpportunity(name,T,category,"researcher",0,100,expiry,principal,wf["id"],
                              fingerprint(goal),kind,priority,"paper:USD")
        self.provider.offers([o]);return o
    async def ej(self,**kw):
        kw.setdefault("total",1200);kw.setdefault("per",400);kw.setdefault("count",2)
        kw.setdefault("internal_goals",[GOAL,OTHER]);kw.setdefault("max_internal_liability_cents",300)
        kw.setdefault("portfolio_version",3)
        return await self.pj(**kw)

async def scenario(w,i):
    C=w.check
    if i==133:
        await w.boot()
        await w.ej(expected=403,token="not-delegated")
        C("enterprise grant required",len(w.repo.tenant_snapshot(T)["schedules"]),0)
        w.delegate_enterprise()
        await w.ej(expected=422,token="invalid",max_internal_liability_cents=0)
        j=await w.ej(token="valid")
        C("explicit enterprise schedule",len(w.repo.tenant_snapshot(T)["schedules"]),1)
        C("enterprise schedule never auto fires",len(w.repo.tenant_snapshot(T)["occurrences"]),0)
    elif i==134:
        await w.train()
        a=await w.offer2("paid",amount=1000)
        x=await w.internal(kind="research")
        j=await w.ej(cap=1,total=500,exposure=800)
        w.seed(slot(0),(a,GOAL),(x,GOAL))
        await w.hold_delivery();before=w.cash();await w.fire(j)
        d=await w.decision(j)
        C("commercial and internal same allocator",d["selected"],["learn","paid"])
        C("noncash utility separately represented",d["selection"]["internal_priority"],3)
        C("two native root liabilities",w.reserved(),500)
        C("no income before effect",w.cash(),before)
        await w.finish_members(j)
        h=(await w.history(j))["occurrences"][0]["members"]
        C("actual internal work succeeded",[m["status"] for m in h if m["kind"]=="internal"],["succeeded"])
        C("internal produces zero revenue",[m["recognized_revenue_cents"] for m in h if m["kind"]=="internal"],[0])
        await w.settle(a)
        C("actual simulated contract payment recognized",(await w.history(j))["occurrences"][0]["recognized_revenue_cents"],1000)
    elif i==135:
        await w.train()
        a=await w.offer2("commercial")
        j=await w.ej(cap=2,total=800)
        w.seed(slot(0),(a,GOAL));w.seed(slot(1),(a,GOAL));await w.hold_delivery()
        wf={"id":a.workforce_id}
        _,direct=await w.report(single=True,token="internal-report",wf=wf)
        await w.fire(j)
        C("direct internal capacity excludes paid contender",(await w.decision(j))["selected"],[])
        C("only existing internal liability",w.reserved(),400)
        w.wake.set();await w.drain();await w.fire(j,1);await w.drain()
        C("completed internal work frees actual capacity",(await w.decision(j,1))["selected"],["commercial"])
    elif i==136:
        await w.train();good=await w.internal("good",kind="research")
        foreign=replace(good,identity="foreign",principal=W);expired=replace(good,identity="expired",expiry=1)
        w.provider.offers([foreign,expired]);w.repo.now=2
        j=await w.ej(cap=1)
        w.seed(slot(0),(foreign,GOAL),(expired,GOAL),(good,GOAL))
        await w.hold_delivery();await w.fire(j)
        C("foreign and expired internal excluded",(await w.decision(j))["selected"],["good"])
        await w.finish_members(j)
    elif i==137:
        await w.train();a=await w.offer2("paid");x=await w.internal()
        j=await w.ej(cap=1,total=500);w.seed(slot(0),(a,GOAL),(x,GOAL));await w.hold_delivery()
        before=w.repo.tenant_snapshot(T);original=Workforce.stage_plan;hits=[]
        def fail(owner,*args,**kw):
            hits.append(1)
            return None if len(hits)==2 else original(owner,*args,**kw)
        with patch.object(Workforce,"stage_plan",fail):await w.fire(j,expected=409)
        C("second staged member rejected",len(hits),2)
        C("mixed portfolio rollback exact",w.repo.tenant_snapshot(T),before)
        await w.fire(j);await w.finish_members(j)
    elif i==138:
        w.cycle_mode=True;await w.boot()
        trial=await w.internal("trial",kind="learning");unqualified=await w.internal("unlearned",kind="research")
        j=await w.ej(cap=1);w.seed(slot(0),(trial,GOAL),(unqualified,GOAL));await w.hold_delivery()
        C("cold capability not qualified",await w.rt.observer.supports(T,"researcher","roofing companies"),False)
        await w.fire(j)
        C("authorized trial not unqualified production",(await w.decision(j))["selected"],["trial"])
        await w.finish_members(j)
        C("trial independently qualifies ability",await w.wait_supported(T,"researcher","roofing companies"),True)
    elif i==139:
        await w.train();a=await w.offer2("paid");x=await w.internal()
        j=await w.ej(cap=1,total=500);w.seed(slot(0),(a,GOAL),(x,GOAL));await w.hold_delivery()
        await w.fire(j,lost_ack=True,expected=409);first=await w.decision(j)
        await w.fire(j);C("mixed replay restores exact decision",await w.decision(j),first)
        await w.delivery.publish_pending(stop_after_broker=True);await w.delivery.publish_pending()
        C("actual mixed JetStream duplicate",any(r.get("duplicate") for r in w.delivery.observed),True)
        await w.finish_members(j);C("training and each mixed effect once",len(w.calls),3)
    elif i==140:
        await w.train();a=await w.offer2("paid");x=await w.internal()
        j=await w.ej(cap=1,total=500);w.seed(slot(0),(a,GOAL),(x,GOAL));await w.hold_delivery()
        before=w.repo.tenant_snapshot(T)
        await w.fire(j,fault=True,expected=409)
        C("no partial root or occurrence after fault",w.repo.tenant_snapshot(T),before)
        await w.fire(j);await w.finish_members(j)
    elif i==141:
        await w.boot()
        alternatives=[{"id":"a","eligible":True,"net":400},{"id":"b","eligible":True,"net":-100,"priority":9},{"id":"c","eligible":True,"net":-100,"priority":2}]
        terms={"a":{"liability_cents":400,"workforce_id":"one"},"b":{"liability_cents":100,"workforce_id":"two","kind":"learning"},"c":{"liability_cents":100,"workforce_id":"three","kind":"research"}}
        q=Allocation.select_portfolio(alternatives,terms,capacity=500,max_members=2,internal_capacity=100)
        C("paid choice and internal preference",q["selected"],["a","b"])
        C("net includes internal expense",q["net_cents"],300)
        C("priority not money",q["internal_priority"],9)
        C("selection invariant to input order",Allocation.select_portfolio(alternatives[::-1],terms,capacity=500,max_members=2,internal_capacity=100),q)
    else:raise ValueError(i)

async def extras(w,i):
    if i<=132:return await prior.extras(w,i)
    try:await scenario(w,i)
    finally:await w.halt()

def main():
    with patch.object(base,"PostgresWorld",EnterpriseWorld),patch.object(base,"extras",extras):return base.main()
if __name__=="__main__":raise SystemExit(main())
