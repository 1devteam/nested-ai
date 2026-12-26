"""SCALE-11 forecast witnesses through actual PostgreSQL, JetStream and native APIs."""
from simulations.scale02 import scope
from simulations.scale10 import run as prior
from simulations.scale04 import run as base
from simulations.scale02.run import T,B,U,V,W,GOAL,OTHER,COMBO,S,M
from simulations.scale08.run import slot,USER
from backend.core.execution.economic_cycle import EconomicCycle
from backend.core.execution.identity import fingerprint,identity
from backend.economy.treasury.paper import PaperTreasury
from backend.economy.treasury.allocation import Allocation
from backend.database.session import SessionLocal
from backend.database.models import Workforce as HostWorkforce,Tenant
from backend.database.governance_models import RiskTier
from backend.core.execution.commercial_application import CommercialApplication
from backend.core.execution.workforce import Workforce
from backend.agents.compliance.policy_engine import ActionType
from backend.agents.implementations.researcher_agent import ResearcherAgent
from dataclasses import replace
from fastapi import HTTPException
from unittest.mock import patch
import asyncio,os,json,sys,subprocess
from pathlib import Path

class PortfolioWorld(prior.UnifiedWorld):
    def __init__(self,path,services,reopen=False):
        if path.name=="H117" and not reopen:
            original=PaperTreasury.genesis
            with patch.object(PaperTreasury,"genesis",side_effect=lambda db,t,floor:original(db,t,49400 if t==T else floor)):
                super().__init__(path,services,reopen)
        else:super().__init__(path,services,reopen)
        if not reopen and path.name.startswith("H") and int(path.name[1:])>=112:
            self.delegate_portfolio()
    def delegate_portfolio(self,enabled=True):
        width=8 if self.path.name=="H132" else 2
        outstanding=8 if self.path.name=="H132" else 4
        amount=3200 if self.path.name=="H132" else 1200
        with SessionLocal() as db:
            org=db.get(Tenant,T);cfg=dict(org.settings["fixture_governance"])
            fields={"max_portfolio_members":width,"max_portfolio_outstanding_contracts":outstanding,
                    "max_portfolio_exposure_cents":amount}
            if enabled:cfg.update(fields)
            else:
                for key in fields:cfg.pop(key,None)
            if width==8:cfg["max_total_liability_cents"]=amount
            org.settings={**org.settings,"fixture_governance":cfg};db.commit()
    async def train(self):
        self.cycle_mode=True
        await self.boot()
        f,r=await self.report(single=True,token="portfolio-training")
        await self.drain()
        self.check("actual training report completes",(await self.report_view(f,r))["status"],"completed")
        self.check("verified reviewer capability retained",await self.wait_supported(T,"reviewer","artifact:review"),True)
    async def hold_delivery(self):
        self.wake.clear();await asyncio.sleep(.25)
    async def offer2(self,name,amount=1000,goal=GOAL,*,expiry=500,base_offer=None,liability=400):
        if base_offer is not None:
            o=replace(base_offer,identity=name,collectible_cents=amount,goal_digest=fingerprint(goal),expiry=expiry)
        else:
            o,_=await self.offer(identity_=name,amount=amount,liability=liability,train=False,seed=False,expiry=expiry)
            if liability==500:
                with SessionLocal() as db:
                    wf=db.get(HostWorkforce,o.workforce_id)
                    wf.roles=[{"role":"researcher"},{"role":"researcher"},{"role":"analyst"},{"role":"writer"},{"role":"reviewer"}]
                    wf.pipeline_type="mixed";db.commit()
            o=replace(o,goal_digest=fingerprint(goal))
        self.provider.offers([o]);return o
    async def pj(self,*,token="portfolio",market="fixture-market",cap=4,total=1200,per=400,
                 count=2,outstanding=4,exposure=1200,expected=201,goals=None,**overrides):
        self.cycle_mode=True
        policy=dict(fixture_only=True,market=market,goals=goals or [GOAL,OTHER],
                    max_offer_liability_cents=per,max_total_liability_cents=total,portfolio_version=2,
                    max_members_per_slot=count,max_outstanding_contracts=outstanding,max_outstanding_liability_cents=exposure)
        policy.update(overrides)
        return await self.req("POST",S,{"name":"Bounded ambiguous portfolio","agent_id":"agent-"+T,
               "trigger_type":"interval","interval_seconds":60,"max_runs":cap,"nominal_start":slot(0),
               "mission_payload":{"economic_cycle":policy}},token=token,expected=expected)
    async def fire(self,job,n=0,expected=None,**opts):
        try:
            r=await EconomicCycle(self.rt).fire(USER,job["id"],slot(n),slot(n),**opts)
        except HTTPException as e:
            if expected is None:raise
            self.check("expected actual nominal hold",e.status_code,expected);return None
        if expected is not None:raise AssertionError("expected nominal hold")
        return r
    async def tick_native(self,n):
        return await self.app.state.scheduler_service.tick_candidate(slot(n))
    async def finish_members(self,job,n=0):
        self.wake.set();await self.drain()
        h=await self.history(job);return h["occurrences"][n]["members"]
    def root_rows(self):
        return {k:r for k,r in self.repo.tenant_snapshot(T)["commands"].items() if r["intent"].get("metadata",{}).get("commercial_offer")}
    async def settle(self,offer,status="ACCEPTED",pay=True,wrong=False):
        a=await self.external_result(offer,status=status,pay=pay,wrong=wrong)
        await EconomicCycle(self.rt).reconcile_existing()
        return a
    async def decision(self,job,n=0):
        return (await self.history(job))["occurrences"][n]["decision"]
    async def kill_child(self,job,boundary):
        args=[sys.executable,"-m","simulations.scale11.interruptions","--path",str(self.path),
              "--job",job["id"],"--pgport",str(self.services.pgport),"--url",self.services.url,"--boundary",boundary]
        r=await asyncio.to_thread(subprocess.run,args,capture_output=True,text=True)
        (self.path/("interruption-"+boundary+".log")).write_text(r.stdout+r.stderr)
        self.check("actual child SIGKILL at "+boundary,r.returncode,-9)
        return json.loads((self.path/("interruption-"+boundary+".json")).read_text())

async def scenario(w,i):
    C=w.check
    if i==112:
        await w.boot()
        for n,extra in enumerate(({"portfolio_version":3},{"bad_field":True},{"max_members_per_slot":9},
            {"max_outstanding_contracts":1},{"max_outstanding_liability_cents":-1})):
            await w.pj(token="invalid"+str(n),expected=422,**extra)
        j=await w.pj()
        await w.req("POST",S+"/"+j["id"]+"/trigger",expected=409,token="manual")
        C("one valid explicit policy persisted",len(w.repo.tenant_snapshot(T)["schedules"]),1)
        C("invalid requests create no occurrence",len(w.repo.tenant_snapshot(T)["occurrences"]),0)
    elif i==113:
        await w.train()
        a=await w.offer2("A",1000,COMBO,liability=500);b=await w.offer2("B",800);c=await w.offer2("C",800,OTHER)
        j=await w.pj(total=800,per=500,exposure=800,goals=[GOAL,OTHER,COMBO])
        w.seed(slot(0),(a,COMBO),(c,OTHER),(b,GOAL))
        await w.hold_delivery();before=w.cash()
        await w.fire(j);d=await w.decision(j)
        C("native non-greedy subset exact",d["selected"],["B","C"])
        C("all native selected liability",w.reserved(),800)
        C("cash not minted by proposal",w.cash(),before)
        C("native member count",len(w.root_rows()),2)
        await w.finish_members(j)
        C("two actual selected reports",(await w.history(j))["occurrences"][0]["status"],"pending")
    elif i==114:
        await w.train();good=await w.offer2("good");expired=await w.offer2("expired",5000,expiry=1)
        wrong=await w.offer2("wrong-goal",5000,OTHER);foreign=replace(good,identity="foreign",principal=W,
                    lead_id="foreign-private-lead",workforce_id="foreign-private-workforce")
        w.provider.offers([foreign]);w.repo.now=2
        j=await w.pj(cap=2,total=800)
        w.seed(slot(0),(good,GOAL),(expired,GOAL),(wrong,GOAL),(foreign,GOAL))
        await w.fire(j)
        C("foreign expired and changed goal excluded",(await w.decision(j))["selected"],["good"])
        public=json.dumps(await w.history(j))
        C("other principal customer and workforce terms not exposed",any(x in public for x in
                ("foreign-private-lead","foreign-private-workforce","busy_workforces","busy_workforce_digests")),False)
        await w.fire(j,1,expected=409)
        C("missing source never consumes cursor",len((await w.history(j))["occurrences"]),1)
        await w.finish_members(j)
    elif i==115:
        await w.train();a=await w.offer2("a");b=await w.offer2("b",1000,OTHER)
        j=await w.pj(cap=1,total=800);w.seed(slot(0),(a,GOAL),(b,OTHER));await w.hold_delivery()
        before=w.repo.tenant_snapshot(T);orig=Workforce.stage_plan;hits=[]
        def fail_second(owner,*args,**kwargs):
            hits.append(1)
            return None if len(hits)==2 else orig(owner,*args,**kwargs)
        with patch.object(Workforce,"stage_plan",fail_second):
            await w.fire(j,expected=409)
        C("first member staged before later rejection",len(hits),2)
        C("atomic transaction rolls all staged roots/reserves/cursor",w.repo.tenant_snapshot(T),before)
        await w.fire(j,fault=True,expected=409)
        C("injected post-stage rollback all",w.repo.tenant_snapshot(T),before)
        await w.fire(j)
        C("one occurrence",len((await w.history(j))["occurrences"]),1)
        C("two root reserves",w.reserved(),800)
        C("one cursor",(await w.req("GET",S+"/"+j["id"]))["run_count"],1)
        await w.finish_members(j)
    elif i==116:
        await w.train();a=await w.offer2("a");b=await w.offer2("b",1000,OTHER)
        j=await w.pj(cap=1,total=800);w.seed(slot(0),(a,GOAL),(b,OTHER));await w.hold_delivery()
        await w.fire(j,lost_ack=True,expected=409)
        first=await w.decision(j)
        replay=await w.fire(j)
        C("lost ack exact selected mission ids",replay["mission_ids"],[w.rt.public(x["command"]) for x in first["members"]])
        C("identical durable occurrence",await w.decision(j),first)
        await w.delivery.publish_pending(stop_after_broker=True);await w.delivery.publish_pending()
        C("actual JetStream duplicate observed",any(x.get("duplicate") for x in w.delivery.observed),True)
        await w.finish_members(j)
        C("two distinct commercial roots",len(w.root_rows()),2)
        C("training and two actual search calls",len(w.calls),3)
    elif i==117:
        await w.train();a=await w.offer2("a");b=await w.offer2("b",1000,OTHER)
        j=await w.pj(token="a",market="ma",cap=1,total=400,count=1);k=await w.pj(token="b",market="mb",cap=1,total=400,count=1)
        w.seed(slot(0),(a,GOAL),market="ma");w.seed(slot(0),(b,OTHER),market="mb");await w.hold_delivery()
        C("cash floor makes only one offer feasible",PaperTreasury.spendable(w.repo.tenant_snapshot(T),T),500)
        async def compete(job):
            try:return await w.fire(job)
            except HTTPException as e:return {"held":e.status_code}
        results=await asyncio.gather(compete(j),compete(k))
        C("one cash-feasible committed root",len(w.root_rows()),1)
        C("single liability",w.reserved(),400)
        C("spendable not negative",PaperTreasury.spendable(w.repo.tenant_snapshot(T),T),100)
        C("two simultaneous callers returned",len(results),2)
        w.wake.set();await w.drain()
    elif i==118:
        await w.train();a=await w.offer2("a");b=await w.offer2("same-worker",2000,base_offer=a)
        c=await w.offer2("other-worker",1000,OTHER)
        j=await w.pj(cap=3,total=1200,exposure=1200)
        w.seed(slot(0),(a,GOAL));w.seed(slot(1),(b,GOAL),(c,OTHER));w.seed(slot(2),(b,GOAL))
        await w.hold_delivery();await w.fire(j);await w.fire(j,1)
        C("busy workforce excluded while other selected",(await w.decision(j,1))["selected"],["other-worker"])
        await w.finish_members(j)
        await w.fire(j,2)
        C("completed workforce available for later eligible work",(await w.decision(j,2))["selected"],["same-worker"])
        await w.finish_members(j,2)
    elif i==119:
        await w.train();a=await w.offer2("a");b=await w.offer2("b",1000,OTHER)
        j=await w.pj(cap=1,total=800);w.seed(slot(0),(a,GOAL),(b,OTHER));await w.hold_delivery()
        before=w.repo.tenant_snapshot(T);orig=w.rt.schedules.submit
        def revoke(*args,**kwargs):
            w.add_policy("portfolio-denied-between-preparation-and-commit",ActionType.DENY)
            return orig(*args,**kwargs)
        with patch.object(w.rt.schedules,"submit",revoke):
            await w.fire(j,expected=409)
        C("stale grants no root reserve cursor or effect",w.repo.tenant_snapshot(T),before)
        C("no new provider search",len(w.calls),1)
        w.deactivate("portfolio-denied-between-preparation-and-commit")
        await w.fire(j);await w.finish_members(j)
    elif i==120:
        await w.train();a=await w.offer2("a");b=await w.offer2("b",1000,OTHER)
        j=await w.pj(cap=1,total=800);w.seed(slot(0),(a,GOAL),(b,OTHER));await w.hold_delivery();await w.fire(j)
        roots=(await w.decision(j))["members"]
        await w.rt.drain_one(roots[0]["command"],T,"first-member")
        C("first member completed actual work",w.root_rows()[roots[0]["command"]]["state"],"succeeded")
        count=len(w.calls);injected=False
        original=ResearcherAgent._execute_tool_with_compliance
        async def revoke(agent,*args,**kwargs):
            nonlocal injected
            if not injected:
                injected=True
                w.add_policy("portfolio-revoked-at-sibling-tool-boundary",ActionType.DENY)
            return await original(agent,*args,**kwargs)
        with patch.object(ResearcherAgent,"_execute_tool_with_compliance",revoke):
            await w.rt.drain_one(roots[1]["command"],T,"denied-member")
        C("revocation injected at sibling actual tool invocation",injected,True)
        C("no revoked sibling search",len(w.calls),count)
        await w.settle(a)
        C("incurred first report still paid once",(await w.contract(a))["recognized_revenue_cents"],1000)
        await EconomicCycle(w.rt).reconcile_existing()
        C("no duplicate paid effect",len(w.repo.tenant_snapshot(T)["payment_receipts"]),1)
        C("sibling truthful nonfulfilled status",(await w.contract(b))["status"] in ("fulfillment_pending","failed"),True)
    elif i==121:
        await w.train();a=await w.offer2("unpaid");b=await w.offer2("other",1000,OTHER);c=await w.offer2("over-cap",2000)
        j=await w.pj(cap=3,total=1200,count=1,outstanding=2,exposure=800)
        w.seed(slot(0),(a,GOAL));w.seed(slot(1),(b,OTHER));w.seed(slot(2),(c,GOAL))
        await w.fire(j);await w.finish_members(j);cash=w.cash()
        await w.settle(a,pay=False)
        C("acceptance alone no new cash",w.cash(),cash)
        await w.fire(j,1);await w.finish_members(j,1)
        C("unrelated unaffected cohort admitted",(await w.decision(j,1))["selected"],["other"])
        await w.fire(j,2)
        C("outstanding exposure count prevents oversubscription",(await w.decision(j,2))["selected"],[])
        C("explicit accepted unpaid",(await w.contract(a))["status"],"accepted_unpaid")
        C("zero revenue until independent payment",len(w.repo.tenant_snapshot(T)["payment_receipts"]),0)
    elif i==122:
        await w.train();a=await w.offer2("older");b=await w.offer2("newer",1000,OTHER)
        j=await w.pj(cap=2,total=800,count=1);w.seed(slot(0),(a,GOAL));w.seed(slot(1),(b,OTHER))
        await w.fire(j);await w.finish_members(j);digest=await w.settle(a,pay=False)
        await w.fire(j,1);await w.finish_members(j,1);await w.settle(b)
        await w.req("POST",S+"/"+j["id"]+"/pause")
        before=w.cash();w.provider.pay(T,a.identity,digest,a.collectible_cents)
        await w.tick_native(2);await w.tick_native(2)
        C("old late payment reconciled after exhausted paused schedule",w.cash(),before+1000)
        C("two unique payments",len(w.repo.tenant_snapshot(T)["payment_receipts"]),2)
        C("older actual status",(await w.contract(a))["status"],"settled")
    elif i==123:
        await w.train();a=await w.offer2("declined");b=await w.offer2("bad-payment",1000,OTHER)
        j=await w.pj(cap=1,total=800);w.seed(slot(0),(a,GOAL),(b,OTHER));await w.fire(j);await w.finish_members(j)
        cash=w.cash();await w.settle(a,status="REJECTED");await w.settle(b,wrong=True)
        C("actual refusal terminal, not unresolved",(await w.contract(a))["status"],"customer_declined")
        C("mismatched provider payment leaves unpaid",(await w.contract(b))["status"],"accepted_unpaid")
        C("bad payment or refusal creates no money",w.cash(),cash)
        C("accepted/rejected status not fake cash",len(w.repo.tenant_snapshot(T)["payment_receipts"]),0)
    elif i==124:
        await w.train();a=await w.offer2("paid");b=await w.offer2("refused")
        high=await w.offer2("high",1400);other=await w.offer2("alternate",1100,OTHER)
        before=await w.compare(high,other)
        C("cold high quote selected",before["selected"],high.identity)
        j=await w.pj(cap=3,total=1200,count=1,exposure=1200);w.seed(slot(0),(a,GOAL));w.seed(slot(1),(b,GOAL));w.seed(slot(2),(high,GOAL),(other,OTHER))
        await w.fire(j);await w.finish_members(j)
        await w.fire(j,1);await w.finish_members(j,1)
        await w.settle(a);await w.settle(b,status="REJECTED")
        await w.fire(j,2);d=await w.decision(j,2)
        C("held-out portfolio changed selection after evidenced learning",d["selected"],["alternate"])
        exp=next(x["experience"] for x in d["proposal"]["alternatives"] if x["id"]=="high")
        C("exact independent cohort collection fraction",exp["collection_fraction"],{"numerator":1000,"denominator":2000})
        C("unrelated cohort remains cold",next(x["experience"]["samples"] for x in d["proposal"]["alternatives"] if x["id"]=="alternate"),[])
        await w.finish_members(j,2);await w.settle(other)
        C("actual paper trajectory",w.cash(),51700)
    elif i==125:
        await w.train();a=await w.offer2("bad-refusal");b=await w.offer2("affected",3000);c=await w.offer2("unaffected",1000,OTHER)
        j=await w.pj(cap=2,total=800,count=1);w.seed(slot(0),(a,GOAL));w.seed(slot(1),(b,GOAL),(c,OTHER))
        await w.fire(j);await w.finish_members(j);v=await w.contract(a)
        w.provider.accept(T,a.identity,w.key(v["run_id"]),"wrong-artifact",a.collectible_cents,status="REJECTED")
        await EconomicCycle(w.rt).reconcile_existing();await w.fire(j,1)
        d=await w.decision(j,1);C("scope-specific unresolved refusal holds affected only",d["selected"],["unaffected"])
        exp=next(x["experience"] for x in d["proposal"]["alternatives"] if x["id"]=="affected")
        C("no fabricated adverse sample",exp["samples"],[]);C("explicit unresolved source",exp["unresolved"],["bad-refusal"])
        await w.finish_members(j,1)
    elif i==126:
        await w.boot();j=await w.pj(cap=1,total=400,count=1)
        w.seed(slot(0));await w.req("POST",S+"/"+j["id"]+"/pause");await w.fire(j,expected=409)
        await w.req("POST",S+"/"+j["id"]+"/resume");await w.fire(j)
        C("empty market is explicit no action",(await w.history(j))["occurrences"][0]["status"],"no_action")
        await w.fire(j,1,expected=409)
        C("no fabricated commands or expense",w.count(),0);C("genesis unchanged",w.cash(),50000)
    elif i==127:
        await w.train();a=await w.offer2("a");b=await w.offer2("b",1000,OTHER)
        j=await w.pj(cap=1,total=800);w.seed(slot(0),(a,GOAL),(b,OTHER));await w.hold_delivery();await w.fire(j)
        view=await w.req("GET",S+"/"+j["id"]);C("native singular id absent",view["last_run_mission_id"],None)
        C("aggregate incomplete not false completed",view["last_run_status"],"portfolio_pending")
        h=await w.history(j);C("two scoped member projections",len(h["occurrences"][0]["members"]),2)
        await w.history(j,user=V,expected=404);await w.history(j,user=W,expected=404)
        await w.finish_members(j);await w.settle(a);await w.settle(b)
        C("all members independently reconciled",(await w.history(j))["occurrences"][0]["status"],"reconciled")
        legacy=await w.econ_job(start=slot(0),token="legacy",market="legacy",cap=1,total=400)
        w.seed(slot(0),market="legacy");await w.tick_native(0)
        C("legacy no-action representation retained",(await w.history(legacy))["occurrences"][0]["decision"]["selected"],"no_action")
    elif i==128:
        await w.train();a=await w.offer2("a");b=await w.offer2("b",1000,OTHER)
        j=await w.pj(cap=1,total=800);w.seed(slot(0),(a,GOAL),(b,OTHER));await w.hold_delivery()
        evidence=await w.kill_child(j,"admission")
        replay=await w.fire(j)
        C("durable replay same member identities",replay["mission_ids"],evidence["mission_ids"])
        C("two roots durable no partial",len(w.root_rows()),2)
        incurred=await w.kill_child(j,"provider")
        C("provider receipt persisted without canonical acknowledgement",
          bool(w.provider.read(T,incurred["provider_id"])) and not any(r["command"]==incurred["child"]
            for r in w.repo.tenant_snapshot(T)["receipts"].values()),True)
        w.repo.now=20
        await w.finish_members(j)
        C("parent process performed only remaining search besides training",len(w.calls),2)
        C("recovered exact prior provider receipt once",sum(r["command"]==incurred["child"]
                for r in w.repo.tenant_snapshot(T)["receipts"].values()),1)
        await w.settle(a);await w.settle(b)
        C("one payment per contract",len(w.repo.tenant_snapshot(T)["payment_receipts"]),2)
    elif i==129:
        await w.train()
        a=await w.offer2("first");b=await w.offer2("decline",1000,OTHER);c=await w.offer2("third",1100)
        d=await w.offer2("repeat-a",1400,base_offer=a);e=await w.offer2("repeat-b",2000,OTHER,base_offer=b)
        j=await w.pj(token="main",market="main",cap=4,total=1200,count=1,exposure=1200)
        k=await w.pj(token="side",market="side",cap=2,total=800,count=1,exposure=1200)
        for n,offers in enumerate([((a,GOAL),),((c,GOAL),),((d,GOAL),(e,OTHER)),()]):
            w.seed(slot(n),*offers,market="main")
        foreign=replace(b,identity="unauthorized-side",principal=W,collectible_cents=9000)
        w.provider.offers([foreign])
        w.seed(slot(0),(b,OTHER),(foreign,OTHER),market="side");w.seed(slot(1),market="side")
        await w.hold_delivery()
        first=await w.kill_child(j,"admission")
        C("full cycle recovered exact batch after interruption",(await w.fire(j))["mission_ids"],first["mission_ids"])
        await w.tick_native(0);w.wake.set();await w.drain()
        C("unauthorized side offer excluded",(await w.decision(k))["selected"],["decline"])
        C("two independent schedules each accepted work",len(w.root_rows()),2)
        old=await w.settle(a,pay=False);await w.settle(b,status="REJECTED")
        await w.fire(j,1);await w.finish_members(j,1);await w.settle(c)
        # Recovery of an older payment does not create new work or duplicate costs.
        w.provider.pay(T,a.identity,old,a.collectible_cents)
        await w.tick_native(1)
        C("old delayed payment independently reconciled",(await w.contract(a))["status"],"settled")
        await w.fire(j,2);C("declined unrelated cohort not favored despite higher quote",(await w.decision(j,2))["selected"],["repeat-a"])
        await w.finish_members(j,2);await w.settle(d)
        await w.fire(j,3)
        h=await w.history(j);side=await w.history(k)
        C("six explicit nominal occurrences",len(h["occurrences"])+len(side["occurrences"]),6)
        C("bounded no action when cap exhausted",h["occurrences"][-1]["status"],"no_action")
        C("four commercial roots",len(w.root_rows()),4)
        C("true final paper cash",w.cash(),53000)
    elif i==130:
        await w.train()
        a=await w.offer2("a");b=await w.offer2("b",1000,OTHER)
        w.delegate_portfolio(False)
        await w.pj(token="not-delegated",expected=403)
        C("portfolio request without explicit delegation denied",not w.repo.tenant_snapshot(T)["schedules"],True)
        w.delegate_portfolio();j=await w.pj(cap=1,total=800);w.seed(slot(0),(a,GOAL),(b,OTHER))
        await w.hold_delivery();w.set_risk(RiskTier.HIGH);before=w.repo.tenant_snapshot(T)
        approvals=[];unchanged=True
        for _ in range(5):
            try:
                admitted=await EconomicCycle(w.rt).fire(USER,j["id"],slot(0),slot(0))
                break
            except HTTPException as exc:
                if exc.status_code!=409 or not isinstance(exc.detail,dict):raise
                g=exc.detail["governance"];aid=g["approval_id"]
                if aid in approvals:raise AssertionError("approval not uniquely bound")
                approvals.append(aid)
                unchanged &= w.repo.tenant_snapshot(T)==before
                await w.req("POST","/api/v1/approval/requests/"+aid+"/approve",{"approved_by":W},user=W)
        else:raise AssertionError("bounded exact approvals did not admit")
        C("three exact reviewed operation approvals",len(approvals),3)
        C("no partial admission before approvals",unchanged,True)
        C("two roots admitted after exact approvals",len(w.root_rows()),2)
        C("held approval workload no provider effect",len(w.calls),1)
        C("each root and occurrence binds distinct approved scope",len({r["authorization"]["approval_id"] for r in w.root_rows().values()}|
             {r["authorization"]["approval_id"] for r in w.repo.tenant_snapshot(T)["occurrences"].values()}),3)
    elif i==131:
        await w.train();a=await w.offer2("a");b=await w.offer2("b",1000,OTHER);c=await w.offer2("c")
        j=await w.pj(token="j",market="main",cap=2,total=800,count=1,outstanding=2,exposure=800)
        k=await w.pj(token="k",market="side",cap=1,total=400,count=1,outstanding=2,exposure=800)
        unrelated=await w.econ_job(start=slot(0),token="unrelated",market="other",cap=1,total=400)
        w.seed(slot(0),(a,GOAL),market="main");w.seed(slot(1),(c,GOAL),market="main")
        w.seed(slot(0),(b,OTHER),market="side");await w.hold_delivery()
        orig=CommercialApplication.admit
        async def pause_after_preparing(owner,*args,**kwargs):
            out=await orig(owner,*args,**kwargs)
            await w.req("POST",S+"/"+unrelated["id"]+"/pause")
            return out
        with patch.object(CommercialApplication,"admit",pause_after_preparing):
            await w.fire(j)
        C("unrelated pause does not invalidate economic basis",(await w.decision(j))["selected"],["a"])
        injected=False
        async def reserve_after_preparing(owner,*args,**kwargs):
            nonlocal injected
            out=await orig(owner,*args,**kwargs)
            if not injected:
                injected=True
                await w.fire(k)
            return out
        with patch.object(CommercialApplication,"admit",reserve_after_preparing):
            await w.fire(j,1,expected=409)
        C("relevant competing reserve rolled back attempted slot",(await w.req("GET",S+"/"+j["id"]))["run_count"]-1,0)
        await w.fire(j,1)
        C("replanned exposure holds new work",(await w.decision(j,1))["selected"],[])
        C("one competing root only in second market",len(w.root_rows()),2)
        await w.finish_members(j)
    elif i==132:
        await w.train()
        offers=[await w.offer2(f"full-{i}",900+i*20) for i in range(9)]
        j=await w.pj(cap=1,total=3200,count=8,outstanding=8,exposure=3200)
        w.seed(slot(0),*((o,GOAL) for o in offers));await w.hold_delivery()
        await w.fire(j)
        C("eight native selected members",len((await w.decision(j))["selected"]),8)
        C("atomic full-width liability",w.reserved(),3200)
        # Use the actual canonical durable delivery recovery owner to complete
        # the eight-root stress case; no arbitrary asynchronous polling deadline.
        await w.delivery.recover()
        C("all full-width roots completed",all(r["state"]=="succeeded" for r in w.root_rows().values()),True)
        C("actual eight-root search effects plus training",len(w.calls),9)
        C("actual full-width expense",w.cash(),49100)
        w.wake.set();await w.drain()
    else:raise ValueError(i)

async def extras(w,i):
    if i<=111:return await prior.extras(w,i)
    try:await scenario(w,i)
    finally:await w.halt()

def main():
    with patch.object(base,"PostgresWorld",PortfolioWorld),patch.object(base,"extras",extras):return base.main()
if __name__=="__main__":raise SystemExit(main())
