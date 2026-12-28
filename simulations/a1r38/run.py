"""R38 independent recurring customer trajectory across ordinary configured API."""
from simulations.scale02 import scope
import asyncio
from datetime import datetime,timedelta,timezone
from unittest.mock import patch
from simulations.a1r14.run import World as PriorWorld
from simulations.a1r2.run import STRATEGY,NOVEL,OUTSIDE
from simulations.scale02.run import T,U,V,S,GOAL,OTHER
from simulations.scale06.run import R
from simulations.scale04 import run as base
from backend.economy.treasury.allocation import ReportOffer
from backend.economy.treasury.experience import commercial_evidence
from backend.core.execution.identity import fingerprint

class World(PriorWorld):
    async def next_slot(self,job,n):
        await self.wait_until(lambda:len(self.repo.tenant_snapshot(T)["occurrences"])>=n+1,timeout=110)
        await self.actual_idle()
        h=await self.history(job)
        self.check(f"nominal occurrence {n}",len(h["occurrences"]),n+1)
        return h["occurrences"][n]
    async def verify_delivery(self,offer,category,city,quantity):
        view=await self.contract(offer)
        self.check("buyer sees completed independent reviewed artifact",view["status"],"awaiting_customer")
        self.check("delivery not recognized as revenue",view["recognized_revenue_cents"],0)
        artifact=view["report"]["report"]
        group,=artifact["groups"]
        rows=group["records"]
        actual_set={r["id"] for r in rows}
        allowed={r["id"]:r for r in self.provider.records(T) if r["category"]==category and r["city"]==city}
        self.check("buyer exact requested count and distinct records",len(rows),quantity)
        self.check("buyer exact unique identities",len(actual_set),quantity)
        self.check("buyer correct independently inventoried scope",actual_set <= allowed.keys(),True)
        for r in rows:
            self.check("independent record exact "+r["id"],r,allowed[r["id"]])
            self.check("customer report reproduces evidence "+r["id"],r["evidence"] in artifact["text"],True)
            self.check("customer report reproduces name "+r["id"],r["name"] in artifact["text"],True)
        self.check("customer report not publicly published",artifact["published"],False)
        self.record_result("buyer-delivery-"+category.split()[0],view)
        return view

    def demand(self,name,template,goal,price,agreed):
        raw={"identity":name,"tenant":T,"principal":U,"kind":"demand",
             "lead_id":template["lead_id"],"workforce_id":template["workforce_id"],
             "goal":goal,"max_price_cents":price,"liability_cents":400,"expiry":500}
        self.provider.seed_demand(raw,agreed=agreed)
        return raw

    async def recurring(self):
        await self.boot()
        initial=self.cash()
        await self.actual_training()
        self.check("training is a cost not income",self.cash(),initial-100)
        first=await self.signal("buyer-first",NOVEL,1200)
        declined=await self.signal("higher-declines",NOVEL,1600,agreed=False)
        outside=await self.signal("outside-delegation",OUTSIDE,5000)
        low=await self.signal("below-margin",GOAL,500)
        # Same customer and workforce. New independent demand and distinct service.
        repeat=self.demand("buyer-return",first,OTHER,1600,True)
        extra=await self.signal("budget-exhausted",GOAL,2300)
        start=(datetime.now(timezone.utc)+timedelta(seconds=8)).replace(microsecond=0)
        interval=60
        for n,raw in enumerate(((outside,declined,low,first),(repeat,),(first,repeat,extra))):
            slot=(start+timedelta(seconds=interval*n)).isoformat()
            self.provider.seed_market(T,U,"fixture-market",slot,[{"id":q["identity"],"goal":q["goal"]} for q in raw])
        policy={"fixture_only":True,"market":"fixture-market","goals":[GOAL,OTHER],
                "max_offer_liability_cents":400,"max_total_liability_cents":800,
                "portfolio_version":3,"max_members_per_slot":1,
                "max_outstanding_contracts":1,"max_outstanding_liability_cents":400,
                "internal_goals":[GOAL,OTHER],"max_internal_liability_cents":400,
                "strategy":{**STRATEGY,"acquisition_cap_cents":150,"max_quotes_per_slot":2}}
        self.record_result("sealed-market",{"policy":policy,"demand":[first,declined,outside,low,repeat,extra],
                                             "first_slot":start.isoformat(),"interval":interval})
        job=await self.req("POST",S,{"name":"Recurring customer value","agent_id":"agent-"+T,
            "trigger_type":"interval","interval_seconds":interval,"max_runs":3,
            "nominal_start":start.isoformat(),"mission_payload":{"economic_cycle":policy}},
            token="r38-recurring",expected=201)
        occ=await self.next_slot(job,0)
        d=occ["decision"]
        facts={x["demand"]:x["status"] for x in d["acquisitions"]}
        self.check("independent acquisition outcome",facts,{"outside-delegation":"not_quoted","higher-declines":"DECLINED","below-margin":"not_quoted","buyer-first":"AGREED"})
        self.check("one selected independent offer",len(d["selected"]),1)
        o1=ReportOffer(**self.provider.opportunity(T,d["selected"][0]))
        self.check("first offer was not preseeded",o1.identity.startswith("offer:"),True)
        self.check("first offer terms", (o1.lead_id,o1.collectible_cents,o1.goal_digest),(first["lead_id"],1200,fingerprint(NOVEL)))
        v1=await self.verify_delivery(o1,"hvac companies","Houston",4)
        a1=self.provider.accept(T,o1.identity,self.key(v1["run_id"]),v1["report"]["binding"]["artifact_digest"],1200)
        accepted=await self.reconcile(o1)
        self.check("acceptance alone earns no cash",accepted["recognized_revenue_cents"],0)
        p1=self.provider.pay_event(T,o1.identity,1,"payment",500,acceptance=a1)
        await self.reconcile(o1,p1)
        part=await self.contract(o1)
        self.check("first customer partial settlement",part["status"],"partially_settled")
        self.check("partial receipt not full payment",part["recognized_revenue_cents"],500)
        p2=self.provider.pay_event(T,o1.identity,2,"payment",700,acceptance=a1)
        await self.reconcile(o1,p2)
        self.check("first customer full actual paper settlement",(await self.contract(o1))["status"],"settled")
        e1=commercial_evidence(self.repo.tenant_snapshot(T),self.provider,T,o1.identity)
        self.check("first independently established income and cost",(e1["received_cents"],e1["cost_cents"]),(1200,150))
        # Restart the actual application before the same customer returns; the native timer
        # is responsible for resuming the same schedule, not a direct fire/tick call.
        await self.stop_api()
        await self.start_api()
        occ=await self.next_slot(job,1)
        d=occ["decision"]
        self.check("returning customer independently agreed",{x["demand"]:x["status"] for x in d["acquisitions"]},{"buyer-return":"AGREED"})
        self.check("new independent contract selected",len(d["selected"]),1)
        o2=ReportOffer(**self.provider.opportunity(T,d["selected"][0]))
        self.check("same buyer and same workforce new scope",(o2.lead_id,o2.workforce_id,o2.goal_digest),(o1.lead_id,o1.workforce_id,fingerprint(OTHER)))
        self.check("distinct contract identity",o1.identity!=o2.identity,True)
        v2=await self.verify_delivery(o2,"plumbing companies","Austin",3)
        self.check("new deliverable distinct from first",v2["report"]["binding"]["artifact_digest"]!=v1["report"]["binding"]["artifact_digest"],True)
        a2=self.provider.accept(T,o2.identity,self.key(v2["run_id"]),v2["report"]["binding"]["artifact_digest"],1600)
        p3=self.provider.pay_event(T,o2.identity,1,"payment",1600,acceptance=a2)
        await self.reconcile(o2,p3)
        self.check("returning customer paper settlement",(await self.contract(o2))["recognized_revenue_cents"],1600)
        refund=self.provider.pay_event(T,o2.identity,2,"refund",100,acceptance=a2,reference=p3)
        await self.reconcile(o2,refund)
        self.check("refund invalidates old final outcome",commercial_evidence(self.repo.tenant_snapshot(T),self.provider,T,o2.identity),None)
        self.provider.close_financial(T,o2.identity,a2)
        await self.reconcile(o2)
        e2=commercial_evidence(self.repo.tenant_snapshot(T),self.provider,T,o2.identity)
        self.check("new independent adjusted net receipt and cost",(e2["received_cents"],e2["cost_cents"]),(1500,150))
        occ=await self.next_slot(job,2)
        self.check("old demand and exhausted acquisition cap produce no action",occ["status"],"no_action")
        facts={x["demand"]:x["status"] for x in occ["decision"]["acquisitions"]}
        self.check("no purchase of quote outside remaining budget",facts["budget-exhausted"],"not_quoted")
        state=self.repo.tenant_snapshot(T)
        quotes=[r for r in state["commands"].values() if r["intent"].get("metadata",{}).get("strategy_acquisition")]
        self.check("three quote pairs, no duplicate past quote",len(quotes),6)
        self.check("only two admitted customer contracts",len(self.root_rows()),2)
        self.check("no outstanding reserved balance",self.reserved(),0)
        dash=await self.req("GET",R+"/paper-dashboard")
        self.check("all independent paper receipts net of refund",dash["tenant_recognized_revenue_cents"],2700)
        self.check("whole enterprise actual costs incl training and declined quote",dash["tenant_expense_cents"],450)
        self.check("actual paper net contribution",dash["tenant_net_contribution_cents"],2250)
        self.check("paper ending cash",self.cash(),initial+2250)
        self.check("real income remains unverified",dash["real_income_verified"],False)
        self.check("no real revenue claims",(await self.req("GET",R+"/dashboard"))["total_revenue"],0.0)
        self.check("no synthetic deal claims in live list",len(await self.req("GET",R+"/deals")),0)
        self.check("scope denies cross-tenant buyer report",(await self.observe_http("GET",R+"/contracts/"+o1.identity,user=V))[0],403)
        await self.stop_api();await self.start_api()
        self.check("restart keeps complete book",await self.req("GET",R+"/paper-dashboard"),dash)
        self.check("restart keeps two distinct customer outcomes",[(await self.contract(o))["recognized_revenue_cents"] for o in (o1,o2)],[1200,1500])
        self.record_result("qualified-trajectory",{"customer":o1.lead_id,"contracts":[o1.identity,o2.identity],"paper":dash,"history":await self.history(job),"receipt_ids":[p1,p2,p3,refund]})
        await self.no_model()

async def extras(w,i):
    try:
        if i!=309: raise ValueError(i)
        await w.recurring()
    finally: await w.halt()
def main():
    with patch.object(base,"PostgresWorld",World),patch.object(base,"extras",extras):
        return base.main()
if __name__=="__main__":raise SystemExit(main())
