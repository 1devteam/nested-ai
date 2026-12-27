"""A1 pass 5: converged enterprise histories and independently acquired cash."""
from simulations.a1pass4 import run as prior
from simulations.scale04 import run as base
from simulations.scale02 import scope
from simulations.scale02.run import T,U,V,GOAL,OTHER
from simulations.scale06.run import R
from simulations.scale08.run import slot
from backend.economy.treasury.paper import PaperTreasury
from unittest.mock import patch

class FinalWorld(prior.WorkWorld):
    async def enterprise_view(self,user=U):
        return (await self.req("GET",R+"/dashboard",user=user))["enterprise"]

async def scenario(w,i):
    C=w.check
    if i==163:
        c=await w.known_contract();a=await w.accept_contract(c)
        await w.req("POST",R+"/contracts/"+c+"/reconcile",{})
        d,v=await w.register_financial(c,1,"advance",300)
        C("late advance recognized after bound acceptance",v["recognized_revenue_cents"],300)
        p,v=await w.register_financial(c,2,"payment",700,acceptance=a)
        C("only independently collected earned money",v["recognized_revenue_cents"],1000)
        C("completed customer outcome taught",await w.rt.observer.supports(T,"reviewer","commercial:report"),True)
        _,v=await w.register_financial(c,3,"refund",100,acceptance=a,reference=p)
        C("refunded proceeds corrected",v["recognized_revenue_cents"],900)
        C("outcome correction reaches learning",await w.rt.observer.supports(T,"reviewer","commercial:report"),False)
        j=await w.ej(cap=1);w.seed(slot(0));await w.hold_delivery();await w.fire(j)
        C("no available opportunity truth",(await w.history(j))["occurrences"][0]["status"],"no_action")
        e=await w.enterprise_view()
        C("explicit economic purpose",e["purpose"],"Generate income for 1DevTeam LLC")
        C("projection not real income",e["real_income_verified"],False)
        C("enterprise readback contains actual paper result",e["paper"]["tenant_recognized_revenue_cents"],900)
        C("canonical schedule history",e["economic_schedules"][0]["occurrences"][0]["status"],"no_action")
    elif i==164:
        c=await w.known_contract();a=await w.accept_contract(c)
        await w.req("POST",R+"/contracts/"+c+"/reconcile",{})
        before=w.cash()
        d,v=await w.register_financial(c,1,"advance",500)
        f,v=await w.register_financial(c,2,"refund",200,reference=d)
        C("late independent refund and recognition",v["recognized_revenue_cents"],300)
        C("net cash exact",w.cash(),before+300)
        state=w.repo.tenant_snapshot(T)
        C("no outstanding unearned liability",-sum(j["postings"].get("unearned",0) for j in state["journals"].values()),0)
        floor=next(v["floor"] for v in state["books"].values() if v["tenant"]==T)
        C("spendable protects existing operating floor",PaperTreasury.balance(state,T)-PaperTreasury.spendable(state,T),w.reserved()+floor)
        for r in (d,f):await w.req("POST",R+"/contracts/"+c+"/reconcile",{"payment_receipt_id":r})
        C("replayed events not duplicated",w.cash(),before+300)
        await w.register_financial(c,3,"refund",400,reference=d,expected=409)
        C("over-refund rejected without cash effect",w.cash(),before+300)
    elif i==165:
        await w.train()
        a=await w.offer2("paid",amount=1000);x=await w.internal("research",kind="research")
        j=await w.ej(cap=3,total=600,exposure=800)
        w.seed(slot(0),(a,GOAL),(x,GOAL));await w.hold_delivery();await w.fire(j)
        C("same occurrence two kinds",(await w.decision(j))["selected"],["paid","research"])
        await w.finish_members(j);await w.settle(a)
        y=await w.analyze({"cost":100,"income":1000},token="enterprise-analysis")
        C("typed analysis in same enterprise",y["success"],True)
        C("arithmetic outcome",y["output"]["result"]["artifacts"][0]["calculations"]["mean"],550.0)
        await w.negative_research()
        C("other technical capability preserved",await w.rt.observer.supports(T,"reviewer","artifact:review"),True)
        w.seed(slot(1),(x,GOAL));await w.fire(j,1)
        C("corrected capability does not select research",(await w.history(j))["occurrences"][1]["status"],"no_action")
        await w.fire(j,1)
        C("replay same nominal occurrence",len((await w.history(j))["occurrences"]),2)
        e=await w.enterprise_view()
        C("economic decision is actual canonical readback",len(e["economic_schedules"][0]["occurrences"]),2)
    elif i==166:
        await w.train();j=await w.ej(cap=1);w.seed(slot(0));await w.fire(j)
        y=await w.analyze(token="tenant-private")
        own=await w.enterprise_view();other=await w.enterprise_view(V)
        C("owner sees canonical schedule",len(own["economic_schedules"]),1)
        C("foreign principal sees no private schedule",other["economic_schedules"],[])
        C("foreign principal no private root states",other["principal_root_states"],{})
        C("explicit real income unknown",other["real_income_verified"],False)
        await w.req("GET","/api/v1/missions/"+y["output"]["id"],user=V,expected=404)
    elif i==167:
        from backend.core.execution.economic_cycle import EconomicCycle
        from backend.economy.treasury.experience import commercial_evidence
        await w.train();a=await w.offer2("automatic-financial",amount=1000)
        j=await w.ej(cap=1);w.seed(slot(0),(a,GOAL));await w.hold_delivery();await w.fire(j)
        cycle=EconomicCycle(w.rt)
        d=w.provider.pay_event(T,a.identity,1,"advance",300)
        await cycle.reconcile_existing()
        C("automatic deposit retained before fulfillment",(await w.contract(a))["recognized_revenue_cents"],0)
        C("automatic deposit journal exists",any(v.get("provider_id")==d for v in w.repo.tenant_snapshot(T)["payment_receipts"].values()),True)
        await w.finish_members(j);a1=await w.accept_contract(a.identity)
        p=w.provider.pay_event(T,a.identity,2,"payment",700,acceptance=a1)
        await cycle.reconcile_existing()
        C("auto scan reconciles full earned proceeds",(await w.contract(a))["recognized_revenue_cents"],1000)
        C("commercial capability learned",await w.rt.observer.supports(T,"reviewer","commercial:report"),True)
        w.provider.pay_event(T,a.identity,3,"refund",100,acceptance=a1,reference=p)
        C("unreconciled actual refund makes earlier learned outcome unsafe",commercial_evidence(w.repo.tenant_snapshot(T),w.provider,T,a.identity),None)
        await cycle.reconcile_existing()
        C("automatic scan revises prior settled outcome",(await w.contract(a))["recognized_revenue_cents"],900)
        C("auto scan withdraws commercial support",await w.rt.observer.supports(T,"reviewer","commercial:report"),False)
        before=w.cash();await cycle.reconcile_existing()
        C("auto scan replay no duplicate financial effect",w.cash(),before)
    else:raise ValueError(i)

async def extras(w,i):
    # Scale09 runner starts at H99 and has no delegation to earlier case families.
    # Replay pre-SCALE09 with its real original scenario implementation.
    if 45<=i<=98:
        from simulations.scale08 import run as early
        return await early.extras(w,i)
    if i<=162:return await prior.extras(w,i)
    try:await scenario(w,i)
    finally:await w.halt()
def main():
    with patch.object(base,"PostgresWorld",FinalWorld),patch.object(base,"extras",extras):return base.main()
if __name__=="__main__":raise SystemExit(main())
