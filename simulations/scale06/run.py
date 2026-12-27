"""Actual PG/JetStream commercial report and fixture publication/compensation probes."""
from simulations.scale02 import scope
import asyncio,json
from unittest.mock import patch
from backend.core.execution.identity import fingerprint,identity
from backend.economy.treasury.allocation import ReportOffer
from backend.core.execution.campaign_contract import BRIEF
from backend.core.execution.saga import Saga
from backend.agents.tools.tool_registry import WebSearchTool
from simulations.scale02.run import T,B,U,V,M,F,GOAL
from simulations.scale05 import run as prior
from simulations.scale04 import run as base

R="/api/v1/revenue"
C="/api/v1/campaigns"

class CommercialWorld(prior.ReportWorld):
    async def customer(self):
        import uuid
        from types import SimpleNamespace
        from backend.api.routes import revenue
        self._customer_sequence=getattr(self,"_customer_sequence",0)+1
        lead_uuid=uuid.uuid5(uuid.NAMESPACE_URL,"scale06:"+self.path.name+":"+str(self._customer_sequence))
        with patch.object(revenue,"uuid",SimpleNamespace(uuid4=lambda:lead_uuid)):
            return await self.req("POST",R+"/leads",{"company_name":"Synthetic Customer", "source":"manual"},expected=201)
    async def offer(self,*,identity_= "report-contract",amount=1000,liability=400,expiry=500,principal=U,tenant=T,
                    forged_goal=False,seed=True,train=True):
        if train:
            f,r=await self.report(single=True,token="training")
            await self.drain()
            self.check("training report complete",(await self.report_view(f,r))["status"],"completed")
        self.report_goals=(GOAL,)
        lead=await self.customer()
        # Dedicated deterministic scenario identity must not reuse training workforce id.
        import uuid
        from types import SimpleNamespace
        from backend.api.routes import workforces
        wid=uuid.uuid5(uuid.NAMESPACE_URL,"commercial:"+self.path.name+":"+identity_)
        with patch.object(workforces,"uuid",SimpleNamespace(uuid4=lambda:wid)):
            wf=await self.req("POST",F,{"name":"commercial team","roles":[{"role":r} for r in ("researcher","analyst","writer","reviewer")],"pipeline_type":"sequential"},expected=201)
        o=ReportOffer(identity_,tenant,"artifact:review","reviewer",amount,liability,expiry,
                      principal,lead["id"],wf["id"],fingerprint("wrong" if forged_goal else GOAL),"paper:USD")
        if seed:self.provider.offers([o])
        return o,{"lead_id":lead["id"],"agent_id":"agent-"+T,"value_proposition":"Verified internal research report",
                  "ideal_customer_profile":"Synthetic customer", "fixture_offer_id":identity_,"workforce_id":wf["id"],"goal":GOAL}
    async def deal(self,body,expected=202,token="deal",user=U):
        return await self.req("POST",R+"/run-deal-saga",body,token=token,user=user,expected=expected)
    async def contract(self,offer,user=U,expected=200):
        return await self.req("GET",R+"/contracts/"+offer.identity,user=user,expected=expected)
    async def reconcile(self,offer,payment=None,expected=200,user=U):
        return await self.req("POST",R+"/contracts/"+offer.identity+"/reconcile",
                              {"payment_receipt_id":payment},expected=expected,user=user)
    def accept_external(self,offer,view,*,artifact=None,amount=None):
        key=self.key(view["run_id"])
        return self.provider.accept(T,offer.identity,key,artifact or view["report"]["binding"]["artifact_digest"],
                                    amount if amount is not None else offer.collectible_cents)
    async def campaign(self,report,*,token="campaign",expected=201,**extra):
        body={"name":"Fixture aggregate","platform":"linkedin","brief":BRIEF,"agent_id":"agent-"+T,
              "report_run_id":report["run_id"],"content_mode":"aggregate_summary","total_posts":1}
        body.update(extra)
        return await self.req("POST",C,body,token=token,expected=expected)
    async def campaign_view(self,c,user=U,expected=200):
        return await self.req("GET",C+"/"+c["id"],user=user,expected=expected)
    async def publish(self,c,digest,*,fixture=True,expected=200,token="publish"):
        return await self.req("POST",C+"/"+c["id"]+"/run",{"approved_draft_digest":digest,"fixture_only":fixture},token=token,expected=expected)
    async def draft(self):
        f,r=await self.report(single=True)
        await self.drain();v=await self.report_view(f,r);self.check("source report accepted",v["status"],"completed")
        c=await self.campaign(r)
        await self.drain()
        return await self.campaign_view(c)

async def extras(w,i):
    if i<=65:return await prior.extras(w,i)
    ck=w.check
    if i==66:
        o,body=await w.offer()
        cash=w.cash()
        admitted=await w.deal(body);ck("admission is not commercial success",admitted["status"],"fulfillment_pending")
        replay=await w.deal(body,token="other-header")
        ck("one offer one run",replay["run_id"],admitted["run_id"])
        await w.drain()
        v=await w.contract(o);ck("fulfilled awaiting independent acceptance",v["status"],"awaiting_customer")
        ck("no revenue before acceptance",v["recognized_revenue_cents"],0)
        await w.reconcile(o,expected=409)
        a=w.accept_external(o,v);accepted=await w.reconcile(o)
        ck("accepted not paid",accepted["status"],"accepted_unpaid")
        ck("no cash from acceptance",w.cash(),cash-100)
        rid=w.provider.pay(T,o.identity,a,o.collectible_cents)
        paid=await w.reconcile(o,rid);ck("settled",paid["status"],"settled")
        ck("recognized revenue",paid["recognized_revenue_cents"],1000)
        ck("realized fixture net",w.cash(),cash-100+1000)
        ck("payment retry no mint",(await w.reconcile(o,rid))["payment_receipt"],paid["payment_receipt"])
        ck("one cash credit",w.cash(),cash+900)
        ck("learned commercial settlement",await w.rt.observer.supports(T,"reviewer","commercial:report"),True)
        dash=await w.req("GET",R+"/paper-dashboard")
        ck("paper dashboard realized only",dash["tenant_recognized_revenue_cents"],1000)
        ck("no live revenue", (await w.req("GET",R+"/dashboard"))["total_revenue"],0.0)
        ck("no actual legacy Deal row",len(await w.req("GET",R+"/deals")),0)
    elif i==67:
        o,b=await w.offer(train=False)
        await w.deal(b,expected=409)
        ck("cold offer no work",w.count(),0);ck("no reserve",w.reserved(),0)
    elif i==68:
        o,b=await w.offer(amount=300)
        old=w.cash();await w.deal(b,expected=409);ck("unprofitable preserves balance",w.cash(),old)
        o2,b2=await w.offer(identity_="wrong-goal",forged_goal=True,train=False)
        await w.deal(b2,expected=422)
        ck("no commercial contract projection",len((await w.req("GET",R+"/paper-dashboard"))["contracts"]),0)
    elif i==69:
        o,b=await w.offer()
        await w.deal(b);await w.drain();v=await w.contract(o)
        # Customer claiming a different content hash is not a qualifying acceptance.
        w.accept_external(o,v,artifact="wrong-artifact")
        await w.reconcile(o,expected=409)
        ck("forged acceptance zero revenue",(await w.contract(o))["recognized_revenue_cents"],0)
    elif i==70:
        o,b=await w.offer()
        await w.deal(b);await w.drain();v=await w.contract(o)
        a=w.accept_external(o,v);await w.reconcile(o)
        forged=w.provider.pay(T,o.identity,a,o.collectible_cents+1)
        await w.reconcile(o,forged,expected=409)
        ck("wrong payment cannot credit",(await w.contract(o))["recognized_revenue_cents"],0)
        await w.contract(o,user=V,expected=404)
        await w.reconcile(o,forged,user=V,expected=404)
    elif i==71:
        o,b=await w.offer()
        results=await asyncio.gather(*[w.deal(b,token="parallel-"+str(n)) for n in range(4)])
        ck("competing deal admissions one command",len({x["run_id"] for x in results}),1)
        await w.drain();v=await w.contract(o);a=w.accept_external(o,v);await w.reconcile(o)
        rid=w.provider.pay(T,o.identity,a,o.collectible_cents)
        results=await asyncio.gather(*[w.reconcile(o,rid) for _ in range(4)])
        ck("competing reconciles settle once",len({x["payment_receipt"]["provider_id"] for x in results}),1)
        ck("one payment journal",len(w.repo.tenant_snapshot(T)["payment_receipts"]),1)
    elif i==72:
        # Valid learned capability does not authorize foreign or expired offers.
        o,b=await w.offer(expiry=1)
        w.restart(2)
        await w.deal(b,expected=409)
        o,b=await w.offer(identity_="foreign-principal",principal="user-a2",train=False)
        await w.deal(b,expected=422)
        o,b=await w.offer(identity_="unseeded",seed=False,train=False)
        await w.deal(b,expected=422)
    elif i==73:
        c=await w.draft()
        ck("draft approval required",c["status"],"awaiting_fixture_approval")
        ck("not actually published",c["posts_published"],0)
        ck("no source IDs in redacted content","tenant-a-" in c["draft"]["artifact"]["text"],False)
        ck("redacted count","verified 2 supplied records" in c["draft"]["artifact"]["text"],True)
        digest=c["draft"]["binding"]["artifact_digest"]
        await w.publish(c,digest,fixture=False,expected=422)
        await w.publish(c,"wrong-digest",expected=409)
        p=await w.publish(c,digest);ck("queued not fake success",p["success"],False)
        duplicate=await w.publish(c,digest,token="retry")
        ck("one fixture publication command",duplicate["publication_command"],p["publication_command"])
        await w.drain()
        v=await w.campaign_view(c)
        ck("fixture publication accepted",v["status"],"fixture_published")
        ck("actual external posts zero",v["posts_published"],0)
        ck("fixture post count",v["fixture_posts_published"],1)
        ck("independent fixture post exists",w.provider.fixture_post(T,v["fixture_publication"]["post_id"]),v["fixture_publication"])
        ck("no external tool",v["fixture_publication"]["external"],False)
        ck("only one source search",len(w.calls),1)
        ck("no live financial effect",w.cash(),49850)
        await w.campaign_view(c,user=V,expected=404)
    elif i==74:
        f,r=await w.report(single=True)
        await w.campaign(r,expected=409)
        await w.drain()
        await w.campaign(r,token="multi",expected=422,total_posts=2)
        await w.campaign(r,token="auto",expected=422,auto_schedule=True)
        await w.campaign(r,token="arbitrary",expected=422,brief="Publish the names of these companies now.")
        ck("no admitted campaign",await w.req("GET",C),[])
    elif i==75:
        c=await w.draft();d=c["draft"]["binding"]["artifact_digest"]
        p=await w.publish(c,d)
        key=w.key(p["publication_command"])
        await w.rt.drain_one(key,T,"worker",fault="after_provider")
        ck("known provider effect before ack",w.repo.tenant_snapshot(T)["commands"][key]["state"],"executing")
        w.restart(10);await w.drain()
        v=await w.campaign_view(c);ck("known post recovered once",v["status"],"fixture_published")
        ck("one fixture charge",w.cash(),49850)
    elif i==76:
        c=await w.draft();p=await w.publish(c,c["draft"]["binding"]["artifact_digest"])
        key=w.key(p["publication_command"])
        await w.rt.drain_one(key,T,"worker",fault="after_intent")
        w.restart(10);await w.drain()
        v=await w.campaign_view(c);ck("unknown effect held",v["status"],"fixture_reconciliation_required")
        ck("no fixture post claimed",v["fixture_posts_published"],0)
        ck("unknown liability retained",w.reserved(),100)
        await w.req("POST",C+"/"+c["id"]+"/compensate",{"fixture_only":True},expected=409)
    elif i==77:
        c=await w.draft();p=await w.publish(c,c["draft"]["binding"]["artifact_digest"])
        key=w.key(p["publication_command"])
        await w.rt.drain_one(key,T,"worker",fault="after_provider")
        await w.req("POST",C+"/"+c["id"]+"/cancel")
        w.restart(10);await w.drain()
        ck("known cancelled effect awaits compensation",w.repo.tenant_snapshot(T)["commands"][key]["state"],"reconciliation_required")
        await w.req("POST",C+"/"+c["id"]+"/compensate",{"fixture_only":False},expected=422)
        undo=await w.req("POST",C+"/"+c["id"]+"/compensate",{"fixture_only":True})
        await w.drain()
        v=await w.campaign_view(c)
        ck("fixture removal verified",v["status"],"fixture_removed")
        ck("no active fixture post",v["fixture_posts_published"],0)
        ck("canonical cancelled",w.repo.tenant_snapshot(T)["commands"][key]["state"],"cancelled")
        ck("no refund of actual work",w.cash(),49850);ck("released hold",w.reserved(),0)
        again=await w.req("POST",C+"/"+c["id"]+"/compensate",{"fixture_only":True})
        ck("compensation idempotent",again["compensation_command"],undo["compensation_command"])
    elif i==78:
        c=await w.draft();p=await w.publish(c,c["draft"]["binding"]["artifact_digest"])
        # Independent provider affirmative marker absent despite host claiming a result.
        key=w.key(p["publication_command"])
        original=w.provider.publish_fixture
        def forged(t,principal,command,generation,payload,text):
            from backend.core.execution.campaign_contract import expected_post
            return w.provider.issue(t,principal,command,generation,"work",payload,expected_post(payload,text,t),25)
        with patch.object(w.provider,"publish_fixture",forged):
            await w.rt.drain_one(key,T,"worker")
        v=await w.campaign_view(c)
        ck("receipt alone cannot prove publication",v["status"],"fixture_failed")
        ck("no fixture post counted",v["fixture_posts_published"],0)
    elif i==79:
        a,body_a=await w.offer(amount=800,identity_="first")
        b,body_b=await w.offer(amount=1200,identity_="best",train=False)
        start=w.cash()
        compare=await w.req("POST",R+"/offers/compare",{"offer_ids":[a.identity,b.identity]})
        ck("learned proposal selects greatest conservative net",compare["selected"],b.identity)
        ck("proposal does not reserve",w.reserved(),0)
        ck("no new work from proposal",w.count(),5)
        for o,body in ((b,body_b),(a,body_a)):
            await w.deal(body);await w.drain()
            v=await w.contract(o);accept=w.accept_external(o,v)
            await w.reconcile(o,w.provider.pay(T,o.identity,accept,o.collectible_cents))
        ck("two independent profitable paper cycles",w.cash(),start+1800)
        again=await w.req("POST",R+"/offers/compare",{"offer_ids":[a.identity,b.identity]})
        ck("completed offers not selected again",again["selected"],"no_action")
        dash=await w.req("GET",R+"/paper-dashboard")
        ck("two paid independent settlements",dash["tenant_recognized_revenue_cents"],2000)
        ck("training and two fulfillment costs",dash["tenant_expense_cents"],300)
    elif i==80:
        from backend.economy.treasury.commercial import CommercialSettlement
        o,body=await w.offer()
        await w.deal(body);await w.drain();v=await w.contract(o);a=w.accept_external(o,v)
        await w.reconcile(o)
        rid=w.provider.pay(T,o.identity,a,o.collectible_cents)
        old=w.cash()
        ck("actual PostgreSQL settlement rollback",CommercialSettlement(w.repo).settle(T,U,o.identity,rid,fault=True),False)
        ck("rollback no mint",w.cash(),old)
        w.restart(10)
        paid=await w.reconcile(o,rid);ck("settlement recovered",paid["status"],"settled")
        ck("one credit",w.cash(),old+1000)
    else:raise ValueError(i)

def main():
    # Previous test adapter remains the same owner; add new bounded histories.
    with patch.object(base,"PostgresWorld",CommercialWorld),patch.object(base,"extras",extras):
        return base.main()
if __name__=="__main__":raise SystemExit(main())
