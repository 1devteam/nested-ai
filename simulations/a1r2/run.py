"""Second A1 challenge, trajectory-centered native fixture histories."""
from simulations.a1pass5 import run as prior
from simulations.scale04 import run as base
from simulations.scale02 import scope
from simulations.scale02.run import T,U,V,W,GOAL,OTHER
from simulations.scale08.run import slot
from backend.database.models import Tenant
from backend.database.session import SessionLocal
from backend.core.execution.identity import fingerprint
from unittest.mock import patch
from langchain_core.messages import AIMessage
import json,copy

NOVEL="Find 4 HVAC companies in Houston. Do not contact anyone."
OUTSIDE="Find 2 HVAC companies in San Antonio. Do not contact anyone."
TOOMANY="Find 4 roofers in Dallas. Do not contact anyone."
SERVICES=[{"category":"roofing companies","cities":["Dallas"],"max_quantity":3},
          {"category":"plumbing companies","cities":["Austin"],"max_quantity":3},
          {"category":"hvac companies","cities":["Houston"],"max_quantity":4}]
STRATEGY={"objective":"income_for_1devteam","revision":1,"services":SERVICES,"min_net_cents":200}

class StrategyWorld(prior.FinalWorld):
    def __init__(self,path,services,reopen=False):
        super().__init__(path,services,reopen)
        if not reopen and int(path.name[1:])>=201:self.delegate_strategy()
    def delegate_strategy(self,enabled=True):
        with SessionLocal() as db:
            org=db.get(Tenant,T);cfg=dict(org.settings["fixture_governance"])
            cfg["strategy_services"]=copy.deepcopy(SERVICES) if enabled else []
            cfg["max_strategy_acquisition_cents"]=200 if enabled else 0
            cfg["max_strategy_quotes_per_slot"]=4 if enabled else 0
            cfg["internal_trial_capabilities"]=["researcher","reviewer"] if enabled else ["researcher"]
            cfg["operations"]=sorted(set(cfg["operations"])|{"fixture_financial_analysis"}) if enabled else cfg["operations"]
            org.settings={**org.settings,"fixture_governance":cfg};db.commit()
    def factory(self):
        ex=super().factory()
        if int(self.path.name[1:])<201:return ex
        llm=ex.llm_service.get_llm.return_value;old=llm.ainvoke.side_effect
        async def model(messages):
            prompt=messages[-1].content
            if '"sub_missions"' in prompt and "Verified report:" in prompt:
                goal=next(x[6:] for x in prompt.splitlines() if x.startswith("Goal: "))
                nodes=[{"role":"researcher","goal":goal,"depends_on":[]},
                       {"role":"analyst","goal":"Analyze verified predecessor research.","depends_on":[0]},
                       {"role":"writer","goal":"Draft verified evidence report.","depends_on":[1]},
                       {"role":"reviewer","goal":"Review verified evidence report.","depends_on":[2]}]
                return AIMessage(content=json.dumps({"pipeline_type":"sequential","sub_missions":nodes}))
            return await old(messages)
        llm.ainvoke.side_effect=model
        return ex
    async def strategy_job(self,*,strategy=None,**kw):
        return await self.ej(strategy=copy.deepcopy(strategy or STRATEGY),**kw)
    async def current_offer(self,identity,goal=NOVEL,amount=1000):
        return await self.offer2(identity,goal=goal,amount=amount)
    async def signal(self,name,goal=NOVEL,price=1000,agreed=True):
        o,_=await self.offer(identity_="seed-only-"+name,train=False,seed=False)
        raw={"identity":name,"tenant":T,"principal":U,"kind":"demand","lead_id":o.lead_id,
             "workforce_id":o.workforce_id,"goal":goal,"max_price_cents":price,"liability_cents":400,"expiry":500}
        self.provider.seed_demand(raw,agreed=agreed)
        return raw
    def signal_market(self,n,*signals):
        self.provider.seed_market(T,U,"fixture-market",slot(n),[{"id":e["identity"],"goal":e["goal"]} for e in signals])
    async def review_trial(self,name,goal=NOVEL):
        from backend.economy.treasury.allocation import InternalOpportunity
        o,_=await self.offer(identity_="trial-only-"+name,train=False,seed=False)
        trial=InternalOpportunity(name,T,"artifact:review","reviewer",0,400,500,U,o.workforce_id,fingerprint(goal),"learning",5,"paper:USD")
        self.provider.offers([trial]);return trial
    def signal_and_trial(self,n,signals,trial,goal):
        self.provider.seed_market(T,U,"fixture-market",slot(n),[{"id":e["identity"],"goal":e["goal"]} for e in signals]+[{"id":trial.identity,"goal":goal}])
    async def auto_trial_job(self,*,budget=100,width=1,**kw):
        strategy={**STRATEGY,"acquisition_cap_cents":budget,"max_quotes_per_slot":width,"auto_trial_priority":5}
        return await self.strategy_job(strategy=strategy,max_internal_liability_cents=400,**kw)
    async def acquisition_job(self,*,budget=100,width=2,**kw):
        return await self.strategy_job(strategy={**STRATEGY,"acquisition_cap_cents":budget,"max_quotes_per_slot":width},**kw)
    async def accept_contract(self,c):
        from simulations.scale06.run import R
        v=await self.req("GET",R+"/contracts/"+c)
        return self.provider.accept(T,c,self.key(v["run_id"]),v["report"]["binding"]["artifact_digest"],v["terms"]["collectible_cents"])
    async def settle_chosen(self,j,n=0):
        from backend.economy.treasury.allocation import ReportOffer
        selected=(await self.decision(j,n))["selected"]
        self.check("one acquired offer",len(selected),1)
        o=ReportOffer(**self.provider.opportunity(T,selected[0]))
        await self.finish_members(j,n);await self.settle(o)
        self.check("actual settled chosen customer",(await self.history(j))["occurrences"][n]["recognized_revenue_cents"],o.collectible_cents)
        return o
    def acquisitions(self):
        return [v for v in self.repo.tenant_snapshot(T)["commands"].values() if v["intent"].get("metadata",{}).get("strategy_acquisition")]
    async def revise(self,j,*,strategy=None,expected_revision=None,user=U,expected=200):
        from simulations.scale02.run import S
        policy=copy.deepcopy(j["mission_payload"]["economic_cycle"])
        policy["strategy"]=strategy or {**policy["strategy"],"revision":policy["strategy"]["revision"]+1,
                            "services":[x for x in policy["strategy"]["services"] if x["category"]!="hvac companies"]}
        return await self.req("PUT",S+"/"+j["id"],{"expected_revision":expected_revision or j["revision"],
                              "mission_payload":{"economic_cycle":policy}},user=user,expected=expected)
    async def finance_statement(self,*,task=None,expected=200):
        return await self.req("POST","/api/v1/agents/execute",{"agent_type":"analyst","task":task or {"analysis_type":"enterprise_financial"}},expected=expected)
    async def paid_slot(self,j,offer,n=0):
        await self.hold_delivery();await self.fire(j,n)
        self.check("actual chosen service",(await self.decision(j,n))["selected"],[offer.identity])
        await self.finish_members(j,n);await self.settle(offer)
        self.check("independently paid fixture result",(await self.history(j))["occurrences"][n]["recognized_revenue_cents"],offer.collectible_cents)

async def scenario(w,i):
    C=w.check
    if i==201:
        await w.train()
        a=await w.current_offer("unfamiliar");b=await w.current_offer("outside",OUTSIDE,2000)
        j=await w.strategy_job(cap=2,total=800);C("unfamiliar not in static goal inventory",NOVEL in j["mission_payload"]["economic_cycle"]["goals"],False)
        w.seed(slot(0),(a,NOVEL));await w.paid_slot(j,a)
        v=await w.contract(a);C("actual verified four records",len(v["report"]["report"]["groups"][0]["records"]),4)
        C("strategic scope pinned",(await w.decision(j))["strategy_objective"]["digest"],fingerprint(STRATEGY))
        w.seed(slot(1),(b,OUTSIDE));await w.fire(j,1)
        h=await w.history(j);C("foreign city no-action",h["occurrences"][1]["status"],"no_action")
        C("enterprise history truth",len((await w.enterprise_view())["economic_schedules"][0]["occurrences"]),2)
    elif i==202:
        await w.train();w.delegate_strategy(False)
        await w.strategy_job(token="not-delegated",expected=403);w.delegate_strategy()
        j=await w.strategy_job(cap=1)
        a=await w.current_offer("too-many",TOOMANY,2000);b=await w.current_offer("below-minimum",NOVEL,500)
        c=await w.current_offer("allowed",NOVEL,900)
        w.seed(slot(0),(a,TOOMANY),(b,NOVEL),(c,NOVEL))
        await w.paid_slot(j,c)
        alt={x["id"]:x for x in (await w.decision(j))["proposal"]["alternatives"]}
        C("quantity outside explicit objective bound",alt[a.identity]["reason"],"outside_strategy_service_scope")
        C("small margin held",alt[b.identity]["reason"],"below_owner_net_objective")
        C("only one commercial root",len(w.root_rows()),1)
    elif i==203:
        await w.train()
        a=await w.current_offer("first-known",GOAL,1000);x=await w.internal("internal-research",kind="research")
        j=await w.strategy_job(cap=2,total=600,exposure=800)
        w.seed(slot(0),(a,GOAL),(x,GOAL));await w.hold_delivery();await w.fire(j)
        C("same objective selects paid and internal",set((await w.decision(j))["selected"])=={a.identity,x.identity},True)
        await w.finish_members(j);await w.settle(a)
        await w.negative_research()
        y=await w.internal("corrected",kind="research");w.seed(slot(1),(y,GOAL));await w.fire(j,1)
        C("changed current capability prevents repeated work",(await w.history(j))["occurrences"][1]["status"],"no_action")
        C("unrelated report review preserved",await w.rt.observer.supports(T,"reviewer","artifact:review"),True)
    elif i==204:
        await w.train();d=await w.signal("customer-demand");j=await w.acquisition_job(cap=2,total=800)
        w.signal_market(0,d);await w.hold_delivery();await w.fire(j)
        dec=await w.decision(j);C("independent raw market demand retained",dec["market_signal"]["offers"][0]["id"],d["identity"])
        C("verified quote response candidate",(dec["acquisitions"][0]["status"]),"AGREED")
        C("acquisition creates exactly two canonical commands",len(w.acquisitions()),2)
        o=await w.settle_chosen(j);C("offer not preseeded",o.identity.startswith("offer:"),True)
        w.signal_market(1,d);await w.fire(j,1)
        C("repeated demand no new quote or effect",len(w.acquisitions()),2)
        C("repeated accepted contract not selected",(await w.history(j))["occurrences"][1]["status"],"no_action")
    elif i==205:
        await w.train();a=await w.signal("decline",price=1200,agreed=False);b=await w.signal("agreed",price=1000)
        c=await w.signal("out-of-scope",OUTSIDE,price=5000);d=await w.signal("low-price",price=500)
        j=await w.acquisition_job(cap=1,budget=100,width=2)
        w.signal_market(0,c,a,d,b);await w.hold_delivery();await w.fire(j)
        facts={x["demand"]:x["status"] for x in (await w.decision(j))["acquisitions"]}
        C("independent response decline retained",facts["decline"],"DECLINED")
        C("qualified second customer accepted",facts["agreed"],"AGREED")
        C("outside scope not quoted",facts["out-of-scope"],"not_quoted")
        C("below margin not quoted",facts["low-price"],"not_quoted")
        C("only two acquired demand pairs",len(w.acquisitions()),4)
        await w.settle_chosen(j)
        C("refusal never creates commercial root",len(w.root_rows()),1)
    elif i==206:
        await w.train();d=await w.signal("revoked");j=await w.acquisition_job(cap=1)
        w.signal_market(0,d);await w.hold_delivery()
        original=w.rt.drain_one
        async def revoke(key,*args,**kw):
            r=await original(key,*args,**kw)
            row=w.repo.tenant_snapshot(T)["commands"].get(key,{})
            if row.get("intent",{}).get("effects",{}).get("work",{}).get("operation")=="fixture_offer_draft":
                w.delegate_strategy(False)
            return r
        with patch.object(w.rt,"drain_one",revoke):await w.fire(j,expected=403)
        C("only draft incurred before authority changed",len(w.acquisitions()),1)
        C("neither agreement nor nominal occurrence fabricated",len((await w.history(j))["occurrences"]),0)
        w.delegate_strategy();await w.fire(j);await w.settle_chosen(j)
        C("recovery reused prior draft, no duplicate",len(w.acquisitions()),2)
    elif i==207:
        await w.train();a=await w.signal("first",price=1000);b=await w.signal("budget-exhausted",price=1800)
        j=await w.acquisition_job(cap=2,total=800,budget=50,width=1)
        w.signal_market(0,a);await w.hold_delivery();await w.fire(j);await w.settle_chosen(j)
        w.signal_market(1,b);await w.fire(j,1)
        C("shared acquisition cap remains spent",len(w.acquisitions()),2)
        C("no commitment when acquisition unavailable",(await w.history(j))["occurrences"][1]["status"],"no_action")
        before=w.cash();await w.fire(j,1)
        C("nominal replay no duplicate cash",w.cash(),before)
    elif i==208:
        w.cycle_mode=True;await w.boot()
        d=await w.signal("cold-customer");trial=await w.review_trial("learn-review")
        j=await w.acquisition_job(cap=2,total=1200,max_internal_liability_cents=400)
        w.signal_and_trial(0,[d],trial,NOVEL);await w.hold_delivery();await w.fire(j)
        C("cold capability cannot quote",len(w.acquisitions()),0)
        C("explicit trial selected",(await w.decision(j))["selected"],[trial.identity])
        await w.finish_members(j)
        C("trial verified without earned money",(await w.history(j))["occurrences"][0]["recognized_revenue_cents"],0)
        C("actual reviewer skill qualified",await w.rt.observer.supports(T,"reviewer","artifact:review"),True)
        w.signal_market(1,d);await w.fire(j,1);await w.settle_chosen(j,1)
        C("cold to actual quote and customer fulfillment",len(w.root_rows()),1)
    elif i==209:
        from backend.core.execution.economic_cycle import EconomicCycle
        from backend.economy.treasury.experience import commercial_evidence,cohort_experience
        from backend.economy.treasury.allocation import ReportOffer
        await w.train();d=await w.signal("adjusted-customer",price=1200)
        j=await w.acquisition_job(cap=2,total=800,budget=100,width=1)
        w.signal_market(0,d);await w.hold_delivery();await w.fire(j)
        c=(await w.decision(j))["selected"][0];o=ReportOffer(**w.provider.opportunity(T,c))
        await w.finish_members(j);a=await w.accept_contract(c);cycle=EconomicCycle(w.rt)
        p=w.provider.pay_event(T,c,1,"payment",1200,acceptance=a);await cycle.reconcile_existing()
        initial=commercial_evidence(w.repo.tenant_snapshot(T),w.provider,T,c)
        C("actual acquisition costs attributed",initial["cost_cents"],150)
        w.provider.pay_event(T,c,2,"refund",1000,acceptance=a,reference=p);await cycle.reconcile_existing()
        C("not final without independent closure",commercial_evidence(w.repo.tenant_snapshot(T),w.provider,T,c),None)
        w.provider.close_financial(T,c,a);await cycle.reconcile_existing()
        adjusted=commercial_evidence(w.repo.tenant_snapshot(T),w.provider,T,c)
        C("independent final adjusted collection",adjusted["received_cents"],200)
        C("final adjusted economics distinct",adjusted["status"],"closed_adjusted")
        C("technical capability preserved",await w.rt.observer.supports(T,"reviewer","artifact:review"),True)
        paraphrase="Find four HVAC companies in Houston. Do not contact anyone."
        same=await w.signal("same-service-new-wording",paraphrase,price=1200);other=await w.signal("unrelated",GOAL,price=900)
        w.signal_market(1,same,other);await w.fire(j,1)
        facts={x["demand"]:x["status"] for x in (await w.decision(j,1))["acquisitions"]}
        C("semantic comparable outcome changes acquisition",facts[same["identity"]],"not_quoted")
        C("unrelated profitable scope still pursued",facts[other["identity"]],"AGREED")
        await w.settle_chosen(j,1)
    elif i==210:
        from backend.core.execution.economic_cycle import EconomicCycle
        from backend.economy.treasury.experience import commercial_evidence
        await w.train();d=await w.signal("closure-revision",price=1000);j=await w.acquisition_job(cap=2,total=800)
        w.signal_market(0,d);await w.hold_delivery();await w.fire(j)
        c=(await w.decision(j))["selected"][0];await w.finish_members(j)
        a=await w.accept_contract(c);cycle=EconomicCycle(w.rt)
        p=w.provider.pay_event(T,c,1,"payment",1000,acceptance=a);await cycle.reconcile_existing()
        w.provider.pay_event(T,c,2,"refund",200,acceptance=a,reference=p)
        first=w.provider.close_financial(T,c,a);await cycle.reconcile_existing()
        C("current closure reports adjusted income",commercial_evidence(w.repo.tenant_snapshot(T),w.provider,T,c)["received_cents"],800)
        w.provider.pay_event(T,c,3,"refund",100,acceptance=a,reference=p)
        C("later event cannot inherit stale finality",commercial_evidence(w.repo.tenant_snapshot(T),w.provider,T,c),None)
        await cycle.reconcile_existing()
        ledger=(await w.rt.observer.runtime(T).current()).ledger
        oid="verified-closure:"+fingerprint([T,first["closure_id"]])+":net"
        C("stale conclusion withdrawn",oid in ledger.withdrawn,True)
        second=w.provider.close_financial(T,c,a);await cycle.reconcile_existing()
        C("fresh closing statement revises truth",commercial_evidence(w.repo.tenant_snapshot(T),w.provider,T,c)["received_cents"],700)
        w.signal_market(1,d);await w.fire(j,1)
        C("duplicate demand not a new agreement",(await w.history(j))["occurrences"][1]["status"],"no_action")
    elif i==211:
        w.cycle_mode=True;await w.boot();d=await w.signal("approved-later");trial=await w.review_trial("restricted-trial")
        j=await w.acquisition_job(cap=2,total=1200,max_internal_liability_cents=400)
        with SessionLocal() as db:
            org=db.get(Tenant,T);cfg=dict(org.settings["fixture_governance"]);cfg["internal_trial_capabilities"]=["researcher"]
            org.settings={**org.settings,"fixture_governance":cfg};db.commit()
        w.signal_and_trial(0,[d],trial,NOVEL);await w.hold_delivery();await w.fire(j,expected=403)
        C("no proof or occurrence on authority refusal",len((await w.history(j))["occurrences"]),0)
        w.delegate_strategy();await w.fire(j);await w.finish_members(j)
        w.signal_market(1,d);await w.fire(j,1);await w.settle_chosen(j,1)
        C("explicit authority supports complete cold trajectory",len(w.root_rows()),1)
    elif i==212:
        await w.train();a=await w.signal("first-version");j=await w.acquisition_job(cap=2,total=800,budget=100)
        w.signal_market(0,a);await w.hold_delivery();await w.tick_native(0);await w.settle_chosen(j)
        before=(await w.history(j))["occurrences"][0]["decision"]
        revised=await w.revise(j)
        C("same schedule revision advances",revised["revision"],2)
        C("existing nominal count preserved",revised["run_count"],1)
        C("immutable previous strategy in history",revised["strategy_history"][0]["strategy"]["revision"],1)
        await w.revise(j,expected=409)
        b=await w.signal("no-longer-in-scope",price=5000);c=await w.signal("permitted-next",GOAL,price=900)
        w.signal_market(1,b,c);await w.hold_delivery();await w.tick_native(1)
        h=await w.history(j);C("prior actual decision unchanged",h["occurrences"][0]["decision"],before)
        C("actual next occurrence bound to revision 2",h["occurrences"][1]["decision"]["strategy_objective"]["revision"],2)
        facts={x["demand"]:x["status"] for x in h["occurrences"][1]["decision"]["acquisitions"]}
        C("removed service not quoted",facts[b["identity"]],"not_quoted")
        C("remaining service acquired",facts[c["identity"]],"AGREED");await w.settle_chosen(j,1)
    elif i==213:
        from simulations.scale02.run import S
        await w.train();d=await w.signal("legitimate");j=await w.acquisition_job(cap=1)
        await w.req("GET",S+"/"+j["id"],user=W,expected=404)
        await w.req("GET",S+"/"+j["id"],user=V,expected=404)
        await w.revise(j,user=W,expected=404);await w.revise(j,user=V,expected=404)
        value=copy.deepcopy(j["mission_payload"]["economic_cycle"]["strategy"]);value["revision"]=2
        value["services"][2]["cities"].append("San Antonio")
        await w.revise(j,strategy=value,expected=403)
        C("denied change leaves original scope",(await w.req("GET",S+"/"+j["id"]))["revision"],1)
        import psycopg2
        from backend.core.execution.identity import identity
        conn=psycopg2.connect(w.services.postgres(w.database))
        try:
            rejected=False
            try:
                with conn.cursor() as cur:
                    cur.execute("UPDATE execution_records SET body=jsonb_set(body,'{intent,economic_cycle,strategy,revision}','2'::jsonb) WHERE tenant=%s AND bucket='schedules' AND id=%s",(T,identity(T,j["id"])))
                conn.commit()
            except psycopg2.Error:
                conn.rollback();rejected=True
            C("independent SQL guard rejects unaudited objective rewrite",rejected,True)
        finally:conn.close()
        w.signal_market(0,d);await w.hold_delivery();await w.fire(j);await w.settle_chosen(j)
    elif i==214:
        await w.train();a=await w.signal("draft-before-change");j=await w.acquisition_job(cap=2,total=800,budget=100)
        w.signal_market(0,a);await w.hold_delivery();original=w.rt.drain_one
        async def revoke(key,*args,**kw):
            r=await original(key,*args,**kw)
            row=w.repo.tenant_snapshot(T)["commands"].get(key,{})
            if row.get("intent",{}).get("effects",{}).get("work",{}).get("operation")=="fixture_offer_draft":
                w.delegate_strategy(False)
            return r
        with patch.object(w.rt,"drain_one",revoke):await w.fire(j,expected=403)
        C("one independently incurred draft",len(w.acquisitions()),1)
        before=w.cash();w.delegate_strategy();revision=await w.revise(j);await w.fire(revision)
        C("old draft not sent after scope revision",len(w.acquisitions()),1)
        C("superseded draft truth retained",(await w.decision(revision))["acquisitions"][0]["status"],"superseded")
        C("no phantom refund of incurred draft",w.cash(),before)
        b=await w.signal("revised-scope-new",GOAL,900);w.signal_market(1,b);await w.fire(revision,1);await w.settle_chosen(revision,1)
        C("old draft plus new quote pair counted",len(w.acquisitions()),3)
    elif i==215:
        from backend.core.execution.economic_cycle import EconomicCycle
        await w.train();a=await w.signal("lost-ack");j=await w.acquisition_job(cap=1)
        w.signal_market(0,a);await w.hold_delivery();await w.fire(j,lost_ack=True,expected=409)
        before=w.cash();await w.fire(j)
        C("actual replay does not repeat quote charge",w.cash(),before)
        C("one acquisition pair",len(w.acquisitions()),2)
        c=(await w.decision(j))["selected"][0];await w.finish_members(j);acc=await w.accept_contract(c)
        cycle=EconomicCycle(w.rt);p=w.provider.pay_event(T,c,1,"payment",1000,acceptance=acc)
        await cycle.reconcile_existing();w.provider.pay_event(T,c,2,"refund",200,acceptance=acc,reference=p)
        w.provider.close_financial(T,c,acc);await cycle.reconcile_existing()
        h=(await w.history(j))["occurrences"][0]
        C("independently closed adjustment public status",h["members"][0]["status"],"closed_adjusted")
        C("same closed evidence reconciled at occurrence",h["status"],"reconciled")
        C("actual adjusted fixture earnings",h["recognized_revenue_cents"],800)
        before=w.cash();await cycle.reconcile_existing();C("receipt replay no new income",w.cash(),before)
    elif i==216:
        await w.train();a=await w.signal("administrative");j=await w.acquisition_job(cap=1)
        w.signal_market(0,a);await w.hold_delivery();await w.fire(j);await w.settle_chosen(j)
        sql,_=w.readback();post=[x["postings"] for x in sql["journals"].values() if x["tenant"]==T]
        earned=-sum(x.get("revenue",0) for x in post);cost=sum(x.get("expense",0) for x in post)
        y=await w.finance_statement();C("actual administrator analyst fulfilled",y["success"],True)
        art=y["output"]["result"]["artifacts"][0]
        C("statement independently matches prior journal income",art["metrics"]["earned_cents"],earned)
        C("statement independently matches actual prior expense",art["metrics"]["expense_cents"],cost)
        C("net contribution calculation",art["metrics"]["net_contribution_cents"],earned-cost)
        C("statement not real income",art["real_income_verified"],False)
        await w.finance_statement(task={"analysis_type":"enterprise_financial","data":{"earned_cents":99999}},expected=422)
        with SessionLocal() as db:
            org=db.get(Tenant,T);cfg=dict(org.settings["fixture_governance"]);cfg["operations"]=[x for x in cfg["operations"] if x!="fixture_financial_analysis"]
            org.settings={**org.settings,"fixture_governance":cfg};db.commit()
        await w.finance_statement(expected=403)
    elif i==217:
        w.cycle_mode=True;await w.boot();a=await w.signal("only-demand")
        j=await w.auto_trial_job(cap=2,total=800)
        w.signal_market(0,a);await w.hold_delivery();await w.tick_native(0)
        dec=await w.decision(j);ref=dec["selected"][0]
        C("enterprise derives internal capability trial",ref.startswith("trial:"),True)
        C("derived trial never planted as independent provider offer",w.provider.opportunity(T,ref),None)
        C("derived source exact demand",dec["derived_trials"][ref]["binding"]["demand"],a["identity"])
        C("unqualified report capability does not quote",len(w.acquisitions()),0)
        await w.finish_members(j);C("actual cold trial teaches reviewer",await w.rt.observer.supports(T,"reviewer","artifact:review"),True)
        C("training does not fabricate income",(await w.history(j))["occurrences"][0]["recognized_revenue_cents"],0)
        w.signal_market(1,a);await w.hold_delivery();await w.tick_native(1);await w.settle_chosen(j,1)
        C("customer acquisition has one pair",len(w.acquisitions()),2)
        C("same objective two independent occurrences",len((await w.history(j))["occurrences"]),2)
    elif i==218:
        w.cycle_mode=True;await w.boot()
        with SessionLocal() as db:
            org=db.get(Tenant,T);cfg=dict(org.settings["fixture_governance"]);cfg["internal_trial_capabilities"]=["researcher"]
            org.settings={**org.settings,"fixture_governance":cfg};db.commit()
        await w.auto_trial_job(cap=3,total=800,expected=403,token="undelegated")
        w.delegate_strategy()
        a=await w.signal("unprofitable",price=500);b=await w.signal("wrong-location",OUTSIDE,price=9999);c=await w.signal("qualifiable")
        j=await w.auto_trial_job(cap=3,total=800)
        w.signal_market(0,a,b);await w.fire(j)
        C("invalid economics/scope no derived trial",len((await w.decision(j)).get("derived_trials",{})),0)
        C("not qualified no cost or commercial effect",len(w.acquisitions()),0)
        w.signal_market(1,c);await w.hold_delivery();await w.fire(j,1);await w.finish_members(j,1)
        w.signal_market(2,c);await w.hold_delivery();await w.fire(j,2);await w.settle_chosen(j,2)
        C("later valid demand reaches actual income under delegated scope",len(w.root_rows()),1)
    elif i==219:
        import random
        rng=random.Random(2719)
        await w.train();j=await w.acquisition_job(cap=3,total=800,budget=200,width=2,count=1)
        expected_cash=0
        for n,goal in enumerate((NOVEL,OTHER)):
            prices=sorted(rng.sample(range(850,1500,25),2),reverse=True)
            hi=await w.signal(f"random-high-{n}",goal,price=prices[0],agreed=n==1)
            lo=await w.signal(f"random-low-{n}",goal,price=prices[1],agreed=True)
            forbidden=await w.signal(f"random-foreign-{n}",OUTSIDE,price=5000)
            inventory=[hi,lo,forbidden];rng.shuffle(inventory)
            w.signal_market(n,*inventory);await w.hold_delivery();await w.fire(j,n)
            o=await w.settle_chosen(j,n)
            C("independent response and higher viable return determine selection",o.collectible_cents,prices[0] if n==1 else prices[1])
            expected_cash+=o.collectible_cents
        late=await w.signal("random-exhausted",GOAL,price=2200);w.signal_market(2,late);await w.fire(j,2)
        C("actual acquisition cap spent despite simulated successes",len(w.acquisitions()),8)
        C("remaining market no-action when caps exhausted",(await w.history(j))["occurrences"][2]["status"],"no_action")
        C("actual paper receipt sum",(await w.enterprise_view())["paper"]["tenant_recognized_revenue_cents"],expected_cash)
    elif i==220:
        from backend.core.execution.economic_cycle import EconomicCycle
        from backend.economy.treasury.experience import commercial_evidence
        w.cycle_mode=True;await w.boot()
        with SessionLocal() as db:
            org=db.get(Tenant,T);cfg=dict(org.settings["fixture_governance"]);cfg["max_total_liability_cents"]=1600
            org.settings={**org.settings,"fixture_governance":cfg};db.commit()
        a=await w.signal("first-enterprise",price=1200);j=await w.auto_trial_job(cap=4,total=1600,budget=150)
        w.signal_market(0,a);await w.hold_delivery();await w.fire(j);await w.finish_members(j)
        C("derived workforce learns through independent execution",await w.rt.observer.supports(T,"reviewer","artifact:review"),True)
        w.signal_market(1,a);await w.hold_delivery();await w.fire(j,1)
        c=(await w.decision(j,1))["selected"][0];await w.finish_members(j,1);acc=await w.accept_contract(c)
        cycle=EconomicCycle(w.rt);p=w.provider.pay_event(T,c,1,"payment",1200,acceptance=acc)
        await cycle.reconcile_existing();w.provider.pay_event(T,c,2,"refund",1000,acceptance=acc,reference=p)
        w.provider.close_financial(T,c,acc);await cycle.reconcile_existing()
        C("economics adjusted and independently closed",commercial_evidence(w.repo.tenant_snapshot(T),w.provider,T,c)["received_cents"],200)
        same=await w.signal("paraphrased", "Find four HVAC companies in Houston. Do not contact anyone.",price=1300)
        other=await w.signal("different-service",GOAL,price=1000)
        w.signal_market(2,same,other);await w.hold_delivery();await w.fire(j,2)
        C("learned corrected economics disqualifies equivalent demand",{x["demand"]:x["status"] for x in (await w.decision(j,2))["acquisitions"]}[same["identity"]],"not_quoted")
        await w.settle_chosen(j,2)
        revision=await w.revise(j);b=await w.signal("last-new-service",OTHER,price=900)
        w.signal_market(3,b);await w.hold_delivery();await w.fire(revision,3);await w.settle_chosen(revision,3)
        C("one objective revision actual cash",(await w.enterprise_view())["paper"]["tenant_recognized_revenue_cents"],2100)
        y=await w.finance_statement();C("whole trajectory administrative outcome",y["success"],True)
        C("actual earned revenue 2100, no real claim",y["output"]["result"]["artifacts"][0]["metrics"]["earned_cents"],2100)
    elif i==221:
        await w.train();a=await w.signal("interrupt-customer",GOAL,1000);j=await w.acquisition_job(cap=1)
        w.signal_market(0,a);await w.hold_delivery();await w.fire(j)
        incurred=await w.kill_child(j,"provider")
        C("actual provider receipt stored before canonical acknowledgement",bool(w.provider.read(T,incurred["provider_id"])) and not any(r["command"]==incurred["child"] for r in w.repo.tenant_snapshot(T)["receipts"].values()),True)
        w.repo.now=20
        await w.finish_members(j)
        C("exact receipt recovered once",sum(r["command"]==incurred["child"] for r in w.repo.tenant_snapshot(T)["receipts"].values()),1)
        from backend.economy.treasury.allocation import ReportOffer
        c=(await w.decision(j))["selected"][0];await w.settle(ReportOffer(**w.provider.opportunity(T,c)))
        C("single acquisition pair unchanged",len(w.acquisitions()),2)
        C("customer independently settled after recovery",(await w.history(j))["occurrences"][0]["recognized_revenue_cents"],1000)
    elif i==222:
        from backend.core.execution.commercial_application import CommercialApplication
        await w.train();a=await w.signal("withdrawn-market");j=await w.acquisition_job(cap=2,total=800,budget=100)
        w.signal_market(0,a);await w.hold_delivery();original=CommercialApplication.admit
        changed=False
        async def later(owner,*args,**kw):
            nonlocal changed
            result=await original(owner,*args,**kw)
            if kw.get("prepare_only") and not changed:
                changed=True;w.provider.revise_market(T,U,"fixture-market",slot(0),[])
            return result
        with patch.object(CommercialApplication,"admit",later):await w.fire(j,expected=409)
        C("independent market changed during preparation",changed,True)
        C("provider agreement incurred but no stale work commitment",len(w.root_rows()),0)
        C("no premature nominal occurrence",len((await w.history(j))["occurrences"]),0)
        C("quote and submission actual costs retained",len(w.acquisitions()),2)
        before=w.cash();await w.fire(j)
        C("replanned empty market no-action",(await w.history(j))["occurrences"][0]["status"],"no_action")
        C("incurred quote costs neither reversed nor duplicated",w.cash(),before)
        b=await w.signal("new-market",OTHER,1000);w.signal_market(1,b);await w.hold_delivery();await w.fire(j,1)
        await w.settle_chosen(j,1)
    else:raise ValueError(i)
async def extras(w,i):
    if i<=167:return await prior.extras(w,i)
    try:await scenario(w,i)
    finally:await w.halt()
def main():
    with patch.object(base,"PostgresWorld",StrategyWorld),patch.object(base,"extras",extras):return base.main()
if __name__=="__main__":raise SystemExit(main())
