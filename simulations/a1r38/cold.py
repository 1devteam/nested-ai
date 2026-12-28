"""Demand-derived autonomous learning and settlement; fresh isolated database."""
from simulations.scale02 import scope
from datetime import datetime,timedelta,timezone
from unittest.mock import patch
from simulations.a1r38.run import World as PriorWorld
from simulations.a1r2.run import STRATEGY,NOVEL
from simulations.scale02.run import T,U,S
from simulations.scale06.run import R
from simulations.scale04 import run as base
from backend.economy.treasury.allocation import ReportOffer
from backend.economy.treasury.experience import commercial_evidence
from backend.core.execution.identity import identity

class World(PriorWorld):
    async def cold(self):
        await self.boot()
        start_cash=self.cash()
        self.check("no previous observations or learned answer",len((await self.rt.observer.runtime(T).current()).ledger.observations),0)
        self.check("cold reviewer genuinely unqualified",await self.rt.observer.supports(T,"reviewer","artifact:review"),False)
        raw=await self.signal("cold-raw-demand",NOVEL,1200)
        start=(datetime.now(timezone.utc)+timedelta(seconds=8)).replace(microsecond=0)
        interval=45
        for n in range(2):
            self.provider.seed_market(T,U,"fixture-market",(start+timedelta(seconds=n*interval)).isoformat(),[{"id":raw["identity"],"goal":NOVEL}])
        policy={"fixture_only":True,"market":"fixture-market","goals":[NOVEL],
                "max_offer_liability_cents":400,"max_total_liability_cents":800,
                "portfolio_version":3,"max_members_per_slot":1,
                "max_outstanding_contracts":1,"max_outstanding_liability_cents":400,
                "internal_goals":[NOVEL],"max_internal_liability_cents":400,
                "strategy":{**STRATEGY,"acquisition_cap_cents":50,"max_quotes_per_slot":1,"auto_trial_priority":5}}
        self.record_result("cold-market",{"demand":raw,"policy":policy,"start":start.isoformat(),"interval":interval})
        job=await self.req("POST",S,{"name":"Cold native enterprise learns for demand","agent_id":"agent-"+T,
            "trigger_type":"interval","interval_seconds":interval,"max_runs":2,"nominal_start":start.isoformat(),
            "mission_payload":{"economic_cycle":policy}},token="r38-cold",expected=201)
        occ=await self.next_slot(job,0)
        d=occ["decision"]
        self.check("native autonomous internal trial selected",len(d["selected"]),1)
        self.check("derived not a preseeded trial",d["selected"][0].startswith("trial:"),True)
        self.check("cold system does not promise paid work",len(self.root_rows()),0)
        self.check("still zero acquisition commands",len([r for r in self.repo.tenant_snapshot(T)["commands"].values() if r["intent"].get("metadata",{}).get("strategy_acquisition")]),0)
        self.check("trial incurs only independently proven expense",self.cash(),start_cash-100)
        self.check("trial earns no income",occ["recognized_revenue_cents"],0)
        self.check("autonomous learning from actual independent delivery",await self.wait_supported(T,"reviewer","artifact:review"),True)
        await self.stop_api();await self.start_api()
        self.check("qualification survived actual restart",await self.rt.observer.supports(T,"reviewer","artifact:review"),True)
        occ=await self.next_slot(job,1)
        d=occ["decision"]
        self.check("same independently observed demand now agreed",{x["demand"]:x["status"] for x in d["acquisitions"]},{"cold-raw-demand":"AGREED"})
        self.check("one paid-work commitment",len(d["selected"]),1)
        o=ReportOffer(**self.provider.opportunity(T,d["selected"][0]))
        self.check("contract derived from demand",o.identity.startswith("offer:"),True)
        v=await self.verify_delivery(o,"hvac companies","Houston",4)
        a=self.provider.accept(T,o.identity,self.key(v["run_id"]),v["report"]["binding"]["artifact_digest"],1200)
        rid=self.provider.pay(T,o.identity,a,1200)
        # No API POST reconcile or manual scheduler tick. External provider records only.
        await self.wait_until(lambda:identity(T,rid) in self.repo.tenant_snapshot(T)["payment_receipts"],timeout=80)
        self.check("ordinary scheduler booked independent paper payment",(await self.contract(o))["recognized_revenue_cents"],1200)
        e=commercial_evidence(self.repo.tenant_snapshot(T),self.provider,T,o.identity)
        self.check("independently verified cost and collection",(e["received_cents"],e["cost_cents"]),(1200,150))
        self.check("paper enterprise net incl trial and acquisition",self.cash(),start_cash+950)
        self.check("successful settlement becomes available for ILE",await self.wait_supported(T,"reviewer","commercial:report"),True)
        before=self.cash()
        await self.stop_api();await self.start_api()
        self.check("no duplicate payment through restart",self.cash(),before)
        self.check("no actual legacy income",(await self.req("GET",R+"/dashboard"))["total_revenue"],0.0)
        self.check("no explicit reconciliation invoked",any(x["method"]=="POST" and x["url"].endswith("/reconcile") for x in self.http),False)
        self.record_result("cold-qualified-trajectory",{"paper":await self.req("GET",R+"/paper-dashboard"),"history":await self.history(job),"source":raw,"receipt":rid,"evidence":e})
        await self.no_model()

async def extras(w,i):
    try:
        if i!=310:raise ValueError(i)
        await w.cold()
    finally:await w.halt()
def main():
    with patch.object(base,"PostgresWorld",World),patch.object(base,"extras",extras):
        return base.main()
if __name__=="__main__":raise SystemExit(main())
