"""Actual ordinary configured runtime qualification of reciprocal use and focus."""
import asyncio
from urllib.parse import urlencode
from unittest.mock import patch
from simulations.a1r7.run import World as R7World
from simulations.a1r11.run import QualificationWorld
from simulations.a1r11.economic_ablation import AblationWorld
from simulations.scale04 import run as base
from simulations.scale02.run import T,U,V
from backend.ile_engine.ile import Observation,Relation
from backend.ile_engine.sql_store import SQLAlchemyObservationStore

class World(R7World):
    async def use_loop(self):
        await self.native_economy()
        rel = Relation("capability:reviewer",("produces","matches","contributed_to"),"category:commercial:report")
        qrel = Relation("capability:reviewer",("produces","matches"),"category:artifact:review")
        query = "/api/v1/meta-learning/relationship?"+urlencode({"subject":rel.subject,"path":rel.path,"object":rel.object},doseq=True)
        baseq="/api/v1/meta-learning/relationship?"+urlencode({"subject":qrel.subject,"path":qrel.path,"object":qrel.object},doseq=True)
        for _ in range(200):
            snapshot=await self.ledger()
            uses=[o for o in snapshot.ledger.observations if o.kind=="utilization"]
            if uses:break
            await asyncio.sleep(.1)
        self.check("actual host-produced utilization exactly once",len(uses),1)
        use=uses[0]
        self.check("exact used relation",(use.subject,use.relationship,use.object),(qrel.subject,qrel.predicate,qrel.object))
        state=self.repo.tenant_snapshot(T)
        command=state["commands"][use.context[0]]
        q=command["intent"]["metadata"]["qualification"]
        self.check("use binds actual committed prerequisite",sorted(use.dependencies),sorted(q["dependencies"]))
        self.check("independent acceptance context",use.context[1],state["acceptances"][next(k for k,v in state["acceptances"].items() if v["command"]==use.context[0])]["digest"])
        # A hypothetical removal only for component comparison from the *actual*
        # committed ledger. The host subsequently exercises the trusted withdrawal.
        from backend.ile_engine.ile import induce_relations
        self.check("two independent real proof groups",len(snapshot.induction.find(qrel).support.evidence_groups)>=2,True)
        self.check("deeper relation contains use dependency",use.identity in snapshot.induction.find(rel).dependencies,True)
        self.check("no deep inference without actual utilization",induce_relations(snapshot.ledger.withdraw(use.identity),focus=rel).find(rel),None)
        status,r=await self.observe_http("GET",query)
        self.check("actual authenticated recall of deeper relationship",(status,r["status"]),(200,"supported"))
        self.check("deep recall includes actual utilization",use.identity in r["dependencies"] and use.identity in r["premise_utilizations"],True)
        status,recalled=await self.observe_http("GET",baseq)
        self.check("base recall shows actual utilization group",use.evidence_group in recalled["successful_utilization_groups"],True)
        status,_=await self.observe_http("GET",query,user=V)
        self.check("cross-tenant recall denied",status,403)
        cash=self.cash();count=self.count()
        await self.stop_api();await self.start_api();await self.no_model()
        status,again=await self.observe_http("GET",query)
        self.check("durable deeper recall after actual restart",(status,again["status"],again["dependencies"]),(200,"supported",r["dependencies"]))
        snap=await self.ledger()
        self.check("restart/scan no duplicate actual use",len([o for o in snap.ledger.observations if o.kind=="utilization"]),1)
        await self.rt.observer.runtime(T).withdraw(use.identity)
        status,after=await self.observe_http("GET",query)
        self.check("trusted use withdrawal removes only deeper inference",(status,after["status"]),(200,"unsupported"))
        status,baseafter=await self.observe_http("GET",baseq)
        self.check("unaffected learned competence remains",(status,baseafter["status"]),(200,"supported"))
        await self.stop_api();await self.start_api()
        await asyncio.sleep(1)
        status,final=await self.observe_http("GET",query)
        self.check("receipt replay cannot resurrect use",(status,final["status"]),(200,"unsupported"))
        self.check("actual cash and command count unchanged",(self.cash(),self.count()),(cash,count))
        after_snap=await self.ledger()
        self.check("use history and withdrawal retained",(len([o for o in after_snap.ledger.observations if o.kind=="utilization"]),use.identity in after_snap.ledger.withdrawn),(1,True))
        self.record_result("reciprocal-use",{"actual_use":use.as_dict(),"actual_qualification":q,"recall":r,"withdrawn":after,"restart":final,"cash":cash})
        await self.no_model()

    async def refusal(self):
        from datetime import datetime,timedelta,timezone
        from simulations.a1r2.run import NOVEL,STRATEGY
        from simulations.scale02.run import S,GOAL,OTHER
        from backend.economy.treasury.allocation import ReportOffer
        await self.boot()
        await self.actual_training()
        raw=await self.signal("no-model-refusal",NOVEL,1200)
        start=(datetime.now(timezone.utc)+timedelta(seconds=10)).replace(microsecond=0).isoformat()
        self.provider.seed_market(T,U,"fixture-market",start,[{"id":raw["identity"],"goal":raw["goal"]}])
        policy={"fixture_only":True,"market":"fixture-market","goals":[GOAL,OTHER],"max_offer_liability_cents":400,
                "max_total_liability_cents":800,"portfolio_version":3,"max_members_per_slot":1,
                "max_outstanding_contracts":2,"max_outstanding_liability_cents":800,
                "internal_goals":[GOAL,OTHER],"max_internal_liability_cents":400,
                "strategy":{**STRATEGY,"acquisition_cap_cents":100,"max_quotes_per_slot":1}}
        j=await self.req("POST",S,{"name":"Native rejected outcome","agent_id":"agent-"+T,"trigger_type":"interval",
             "interval_seconds":60,"max_runs":1,"nominal_start":start,"mission_payload":{"economic_cycle":policy}},token="refusal",expected=201)
        await self.wait_until(lambda:bool(self.repo.tenant_snapshot(T)["occurrences"]),timeout=70)
        await self.actual_idle()
        chosen=(await self.history(j))["occurrences"][0]["decision"]["selected"]
        self.check("qualified actual opportunity selected",len(chosen),1)
        offer=ReportOffer(**self.provider.opportunity(T,chosen[0]))
        view=await self.contract(offer)
        self.check("actual report awaiting external outcome",view["status"],"awaiting_customer")
        self.check("no success utilization from mere report completion",sum(o.kind=="utilization" for o in (await self.ledger()).ledger.observations),0)
        self.provider.accept(T,offer.identity,self.key(view["run_id"]),view["report"]["binding"]["artifact_digest"],offer.collectible_cents,status="REJECTED")
        await self.reconcile(offer)
        await self.actual_idle()
        snapshot=await self.ledger()
        self.check("no fabricated successful use from actual refusal",sum(o.kind=="utilization" for o in snapshot.ledger.observations),0)
        self.check("verified refusal reflected independently",any(o.origin=="independent-fixture-customer-decline" for o in snapshot.ledger.observations),True)
        self.check("reviewer technical competence remains",await self.rt.observer.supports(T,"reviewer","artifact:review"),True)
        self.check("zero paper revenue from refusal",(await self.enterprise_view())["paper"]["tenant_recognized_revenue_cents"],0)
        self.check("actual report and quote expenses retained",self.cash(),49750)
        await self.stop_api();await self.start_api()
        self.check("restart does not mislabel refusal as use",sum(o.kind=="utilization" for o in (await self.ledger()).ledger.observations),0)
        await self.no_model()

    async def focus(self):
        await self.boot()
        status,response=await self.query("Find 2 roofers in Austin. Do not contact anyone.","actual-training")
        self.check("actual initial work",status,201)
        await self.terminal(response["id"]);await self.wait_observation(response["id"])
        url="/api/v1/meta-learning/qualification?capability=researcher&category=roofing%20companies"
        status,q=await self.observe_http("GET",url)
        self.check("actual initial qualification",(status,q["mode"]),(200,"qualified"))
        cash=self.cash();count=self.count()
        store=SQLAlchemyObservationStore(self.sessions,T)
        synthetic=tuple(Observation("pressure-"+str(i),"density","density-"+str(i),"synthetic-density",
            "pressure-x"+str(i//2) if i%2==0 else "pressure-hub","edge",
            "pressure-hub" if i%2==0 else "pressure-x"+str(i//2),polarity="supports") for i in range(100))
        await store.append_frame(synthetic)
        full=await self.ledger()
        self.check("whole graph exceeds previous hypothesis budget",full.induction.truncated,True)
        status,focused=await self.observe_http("GET",url)
        self.check("same authentic proof remains qualified through unrelated pressure",(status,focused),(200,q))
        # A one-way branch is connected but cannot contribute a proof to this target.
        bridge=Observation("density-bridge","density-bridge","density-bridge","synthetic-density","capability:researcher","edge","pressure-hub",polarity="supports")
        await store.append_frame((bridge,))
        status,branch=await self.observe_http("GET",url)
        self.check("connected but irrelevant branch cannot exhaust target proof",(status,branch),(200,q))
        # Only a bridge into the actual target makes the dense graph relevant.
        exit_bridge=Observation("density-exit","density-exit","density-exit","synthetic-density","pressure-hub","edge","category:roofing companies",polarity="supports")
        await store.append_frame((exit_bridge,))
        status,connected=await self.observe_http("GET",url)
        self.check("relevant pressure returns indeterminate not cold",(status,connected["mode"],connected["dependencies"]),(200,"indeterminate",[]))
        self.check("same proof cannot authorize effect during incomplete reasoning",self.repo.verify_qualification(T,q),False)
        await store.withdraw(exit_bridge.identity)
        status,recovered=await self.observe_http("GET",url)
        self.check("withdraw connected stress preserves actual original proof",(status,recovered),(200,q))
        self.check("canonical transaction verifies original dependencies",self.repo.verify_qualification(T,q),True)
        await self.stop_api();await self.start_api()
        status,again=await self.observe_http("GET",url)
        self.check("focused result persists actual restart",(status,again),(200,q))
        self.check("no artificial commercial mutation",(self.cash(),self.count()),(cash,count))
        self.record_result("focus",{"baseline":q,"unrelated_pressure":focused,"one_way_branch":branch,"relevant_pressure":connected,"recovered":recovered,"full_hypotheses":len(full.induction.hypotheses),"ledger_rows":len(full.ledger.observations)})
        await self.no_model()

async def extras(w,i):
    try:
        if i==276:await w.use_loop()
        elif i==277:await w.focus()
        elif i==278:await w.refusal()
        else:raise ValueError(i)
    finally:await w.halt()
if __name__=="__main__":
    with patch.object(base,"PostgresWorld",World),patch.object(base,"extras",extras):
        raise SystemExit(base.main())
