"""Matched H262 setup, change only reviewer evidence before ordinary scheduler."""
from unittest.mock import patch
from datetime import datetime,timedelta,timezone
from simulations.a1r7.run import World,extras as prior
from simulations.scale04 import run as base
from simulations.scale02.run import T,U,S,GOAL,OTHER
from simulations.a1r2.run import NOVEL,STRATEGY
class AblationWorld(World):
    async def ablation(self):
        await self.boot()
        await self.actual_training()
        learned=await self.rt.observer.qualification(T,"reviewer","artifact:review")
        self.check("same H262 initial qualification",learned["mode"],"qualified")
        cash=self.cash()
        self.check("same H262 trained paper cash",cash,49900)
        rt=self.rt.observer.runtime(T)
        for oid in learned["dependencies"]:await rt.withdraw(oid)
        q=await self.rt.observer.qualification(T,"reviewer","artifact:review")
        self.check("only reviewer support removed",q["mode"],"unqualified")
        self.check("unrelated analyst competence stays",await self.rt.observer.supports(T,"analyst","artifact:analysis"),True)
        self.check("ablation has no economic effect",self.cash(),cash)
        raw=await self.signal("no-model-customer",NOVEL,1200)
        start=(datetime.now(timezone.utc)+timedelta(seconds=10)).replace(microsecond=0).isoformat()
        self.provider.seed_market(T,U,"fixture-market",start,[{"id":raw["identity"],"goal":raw["goal"]}])
        policy={"fixture_only":True,"market":"fixture-market","goals":[GOAL,OTHER],"max_offer_liability_cents":400,
                "max_total_liability_cents":800,"portfolio_version":3,"max_members_per_slot":1,
                "max_outstanding_contracts":2,"max_outstanding_liability_cents":800,
                "internal_goals":[GOAL,OTHER],"max_internal_liability_cents":400,
                "strategy":{**STRATEGY,"acquisition_cap_cents":100,"max_quotes_per_slot":1}}
        j=await self.req("POST",S,{"name":"Native model-free timer","agent_id":"agent-"+T,"trigger_type":"interval",
             "interval_seconds":60,"max_runs":1,"nominal_start":start,"mission_payload":{"economic_cycle":policy}},token="no-model-timer",expected=201)
        await self.wait_until(lambda:bool(self.repo.tenant_snapshot(T)["occurrences"]),timeout=70)
        await self.actual_idle()
        history=await self.history(j)
        occurrence=history["occurrences"][0]
        self.check("unqualified opportunity not selected",occurrence["decision"]["selected"],[])
        self.check("no quote submitted",any(x["method"]=="submit_fixture_offer" and x["status"]==200 for x in self.calls_of("gateway")),False)
        self.check("no new paper expense",self.cash(),cash)
        self.check("no revenue",(await self.enterprise_view())["paper"]["tenant_recognized_revenue_cents"],0)
        self.record_result("economic-ablation",{"initial_qualification":learned,"after":q,"demand":raw,"decision":occurrence["decision"],"paper_cash":cash,"withdrawn":learned["dependencies"]})
        await self.no_model()
async def extras(w,i):
    if i!=275:return await prior(w,i)
    try:await w.ablation()
    finally:await w.halt()
if __name__=="__main__":
    with patch.object(base,"PostgresWorld",AblationWorld),patch.object(base,"extras",extras):
        raise SystemExit(base.main())
