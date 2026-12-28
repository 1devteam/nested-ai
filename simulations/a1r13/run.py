"""Decision proof is a first-class existing qualification, exercised in actual ASGI."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import urlencode
import asyncio
from simulations.a1r7.run import World as R7World
from simulations.scale04 import run as base
from simulations.scale02.run import T,U,V,S
from simulations.scale06.run import R
from simulations.a1r2.run import STRATEGY
from backend.core.execution.identity import fingerprint
from backend.ile_engine.ile import Relation, induce_relations
from backend.economy.treasury.allocation import opportunity_terms
from simulations.scale04.intelligence_evidence import checkpoint

REQUIREMENT={"path":["produces","matches","contributed_to"],"category":"commercial:report"}
GOAL_NEW="Find 3 plumbers in Austin. Do not contact anyone."
PREMIUM="premium-history-required"
STANDARD="ordinary-no-history-requirement"
UNKNOWN="unestablished-application-requirement"

class World(R7World):
    async def deep_relation(self):
        r=Relation("capability:reviewer",tuple(REQUIREMENT["path"]),"category:commercial:report")
        snap=await self.rt.observer.runtime(T).current(focus=r)
        return snap,r,snap.induction.find(r)

    async def await_use(self, n):
        for _ in range(220):
            current,r,h=await self.deep_relation()
            from backend.ile_engine.memory_index import Scope
            historic=await self.rt.observer.runtime(T).read(Scope(origins=("independent-fixture-qualified-fulfillment",)))
            uses=[o for o in historic.ledger.observations if o.kind=="utilization"]
            if len(uses)>=n:return replace(current,ledger=historic.ledger),uses
            await asyncio.sleep(.10)
        raise AssertionError("actual utilization catch-up missing")

    async def offer_pair(self):
        premium,_=await self.offer(identity_=PREMIUM,amount=1800,train=False,seed=False)
        ordinary,_=await self.offer(identity_=STANDARD,amount=1000,train=False,seed=False)
        premium=replace(premium,goal_digest=fingerprint(GOAL_NEW),required_proof=REQUIREMENT)
        ordinary=replace(ordinary,goal_digest=fingerprint(GOAL_NEW))
        unknown,_=await self.offer(identity_=UNKNOWN,amount=2200,train=False,seed=False)
        unknown=replace(unknown,goal_digest=fingerprint(GOAL_NEW),
                        required_proof={"path":["produces","matches","independently_audited"],"category":"external-audit"})
        self.provider.offers([premium,ordinary,unknown])
        return premium,ordinary,unknown

    async def compare(self,*offers):
        return await self.req("POST",R+"/offers/compare",{"offer_ids":[o.identity for o in offers]})

    async def run_slot(self,offers,label):
        slot=(datetime.now(timezone.utc)+timedelta(seconds=8)).replace(microsecond=0).isoformat()
        self.provider.seed_market(T,U,"fixture-market",slot,[{"id":o.identity,"goal":GOAL_NEW} for o in offers])
        policy={"fixture_only":True,"market":"fixture-market","goals":[GOAL_NEW],"max_offer_liability_cents":400,
              "max_total_liability_cents":400,"portfolio_version":3,"max_members_per_slot":1,"max_outstanding_contracts":2,
              "max_outstanding_liability_cents":400,"internal_goals":[GOAL_NEW],"max_internal_liability_cents":400,
              "strategy":STRATEGY}
        count=len(self.repo.tenant_snapshot(T)["occurrences"])
        j=await self.req("POST",S,{"name":"Independent experienced offer "+label,"agent_id":"agent-"+T,"trigger_type":"interval",
          "interval_seconds":60,"max_runs":1,"nominal_start":slot,"mission_payload":{"economic_cycle":policy}},token=label,expected=201)
        await self.wait_until(lambda:len(self.repo.tenant_snapshot(T)["occurrences"])>count,timeout=70)
        await self.actual_idle()
        h=await self.history(j)
        self.record_result("nominal-"+label,{"policy":h["policy"],"source":self.provider.market_slot(T,"fixture-market",slot)})
        return h["occurrences"][0]["decision"]

    async def settle_offer(self,offer):
        view=await self.contract(offer)
        self.check("actual report awaiting independent customer "+offer.identity,view["status"],"awaiting_customer")
        digest=self.provider.accept(T,offer.identity,self.key(view["run_id"]),view["report"]["binding"]["artifact_digest"],offer.collectible_cents)
        pay=self.provider.pay(T,offer.identity,digest,offer.collectible_cents)
        await self.reconcile(offer,pay)
        self.check("actual independent settlement "+offer.identity,(await self.contract(offer))["recognized_revenue_cents"],offer.collectible_cents)
        return self.key(view["run_id"])

    async def milestone(self,ablate):
        await self.native_economy()
        previous,uses=await self.await_use(1)
        current,deep,h=await self.deep_relation()
        self.check("R12 actual deeper premise exists",bool(h),True)
        first=uses[0]
        self.check("R12 initial use exact lineage",first.identity in h.dependencies,True)
        base_q=await self.rt.observer.qualification(T,"reviewer","artifact:review")
        q=await self.rt.observer.qualification(T,"reviewer","artifact:review",required_proof=REQUIREMENT)
        self.check("both proof requirements current",q["mode"],"qualified")
        self.check("actual deeper proof binding includes R12 use",first.identity in q["required_proof"]["dependencies"],True)
        self.check("warm book identical before intervention",self.cash(),50950)
        checkpoint(self,"before",T)
        if ablate:
            await self.rt.observer.runtime(T).withdraw(first.identity)
            self.check("only new understanding removed",(await self.rt.observer.qualification(T,"reviewer","artifact:review"))["mode"],"qualified")
            self.check("old deeper qualification is now stale",self.repo.verify_qualification(T,q),False)
            self.check("same original technical proof still valid",self.repo.verify_qualification(T,base_q),True)
        checkpoint(self,"after",T)
        premium,ordinary,unknown=await self.offer_pair()
        self.record_result("source-terms",[self.provider.opportunity(T,o.identity) for o in (premium,ordinary,unknown)])
        self.check("original scenario goal differs from new independent offer",premium.goal_digest!=fingerprint("Find 4 HVAC companies in Houston. Do not contact anyone."),True)
        self.check("prior money untouched by reasoning intervention",self.cash(),50950)
        self.check("same exact source offer requirements",self.provider.opportunity(T,premium.identity),opportunity_terms(premium))
        comparison=await self.compare(premium,ordinary,unknown)
        expected=STANDARD if ablate else PREMIUM
        alt=next(x for x in comparison["alternatives"] if x["id"]==PREMIUM)
        self.check("actual proposal chooses based on new knowledge",comparison["selected"],expected)
        self.check("proof criterion evaluated, not just price",alt["qualification"]["mode"],"unqualified" if ablate else "qualified")
        unseen=next(x for x in comparison["alternatives"] if x["id"]==UNKNOWN)
        self.check("even higher offer with unfamiliar unmet criterion is not selected",(unseen["eligible"],unseen["qualification"]["mode"]),(False,"unqualified"))
        cross=await self.observe_http("POST",R+"/offers/compare",{"offer_ids":[premium.identity,ordinary.identity]},user=V)
        # A foreign configured principal cannot read or consume this tenant's offer.
        self.check("cross-tenant compare denied",cross[0],403)
        # A forged or absent binding cannot be admitted to the real canonical owner.
        from backend.observation.verified_outcome import requirement_matches
        self.check("cannot drop independent proof requirement",requirement_matches(base_q,opportunity_terms(premium)),False)
        outcome=await self.run_slot([premium,ordinary,unknown],"heldout-"+("ablated" if ablate else "warm"))
        self.check("actual scheduled decision changed",outcome["selected"],[expected])
        selected=premium if expected==PREMIUM else ordinary
        key=await self.settle_offer(selected)
        state=self.repo.tenant_snapshot(T)
        b=state["commands"][key]["intent"]["metadata"]["qualification"]
        if not ablate:
            self.check("committed premium exact relational requirement",
                       {k:b["required_proof"][k] for k in ("path","category")},REQUIREMENT)
            self.check("committed premium proof used initial use",first.identity in b["required_proof"]["dependencies"],True)
            snapshot,all_uses=await self.await_use(3)
            deeper_use=[o for o in all_uses if o.subject==deep.subject and o.relationship==deep.predicate]
            self.check("actual deeper premise utilized once",len(deeper_use),1)
            use=deeper_use[0]
            self.check("actual deeper use binds exact committed dependency",list(use.dependencies),sorted(b["required_proof"]["dependencies"]))
            base_use=[o for o in all_uses if o.event==use.event and o.identity.endswith(":use")]
            self.check("two aspects share one independent event",len(base_use),1)
            fourth=Relation(deep.subject,deep.path+("contributed_to_contract",),"commercial:contract:"+fingerprint(premium.identity))
            query="/api/v1/meta-learning/relationship?"+urlencode({"subject":fourth.subject,"path":fourth.path,"object":fourth.object},doseq=True)
            status,result=await self.observe_http("GET",query)
            self.check("actual further derived relation from novel consequential use",(status,result["status"]),(200,"supported"))
            self.check("further proof includes exact new deeper use",use.identity in result["premise_utilizations"],True)
            await self.stop_api();await self.start_api()
            status,again=await self.observe_http("GET",query)
            self.check("further proof retained after restart",(status,again["status"],again["dependencies"]),(200,"supported",result["dependencies"]))
            await self.rt.observer.runtime(T).withdraw(use.identity)
            status,after=await self.observe_http("GET",query)
            self.check("deeper use correction removes further proof",(status,after["status"]),(200,"unsupported"))
            self.check("original new understanding survives independent proof correction",(await self.deep_relation())[2] is not None,True)
            self.record_result("further-proof",{"deep_use":use.as_dict(),"proof":result,"withdrawn":after})
        else:
            snapshot,all_uses=await self.await_use(2)
            self.check("ordinary fallback has no required deeper premise", "required_proof" in b,False)
            self.check("no fabricated use of absent deeper premise",sum(o.identity.endswith(":required-use") for o in all_uses),0)
            self.check("fresh independent fallback application restores deeper relation",(await self.deep_relation())[2] is not None,True)
            self.check("initial withdrawn use not resurrected",first.identity in snapshot.ledger.withdrawn,True)
            again=await self.compare(premium,ordinary,unknown)
            self.check("same previously unavailable offer becomes selected following actual relearning",again["selected"],PREMIUM)
            self.record_result("relearned-comparison",again)
        self.check("economic paper cash matches selected verified outcome",self.cash(),50950+selected.collectible_cents-100)
        checkpoint(self,"matched-outcome",T)
        self.record_result("milestone",{"ablation":ablate,"initial_use":first.as_dict(),"prior_binding":q,"proposal":comparison,"decision":outcome,"committed_qualification":b,"selected":expected,"cash":self.cash(),"terms":[opportunity_terms(premium),opportunity_terms(ordinary),opportunity_terms(unknown)]})
        if ablate:
            # After the paired comparison point, exercise the recovered actual
            # decision, not just proposal. Identical premium offer is still open.
            later=await self.run_slot([premium,unknown],"relearned-actual")
            self.check("reacquired knowledge selects actual previously unavailable opportunity",later["selected"],[PREMIUM])
            second_key=await self.settle_offer(premium)
            snap,reused=await self.await_use(4)
            latest=[x for x in reused if x.identity.endswith(":required-use")]
            self.check("corrected actual use records one deeper premise",len(latest),1)
            binding=self.repo.tenant_snapshot(T)["commands"][second_key]["intent"]["metadata"]["qualification"]
            self.check("new qualified proof did not use withdrawn first application",first.identity not in binding["required_proof"]["dependencies"],True)
            self.check("relearned binding and actual utilization agree",list(latest[0].dependencies),sorted(binding["required_proof"]["dependencies"]))
            self.check("relearned premium exact paper cash",self.cash(),53550)
            checkpoint(self,"relearned-outcome",T)
            self.record_result("relearned-actual",{"decision":later,"binding":binding,"use":latest[0].as_dict(),"cash":self.cash()})
        await self.no_model()

async def extras(w,i):
    try:await w.milestone(i==280)
    finally:await w.halt()
if __name__=="__main__":
    with patch.object(base,"PostgresWorld",World),patch.object(base,"extras",extras):
        raise SystemExit(base.main())
