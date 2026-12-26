"""A1 pass 2 — demand to scoped fixture offer, accepted work and classified cash."""
from simulations.scale02 import scope
from simulations.a1pass1 import run as prior
from simulations.scale04 import run as base
from simulations.scale02.run import T,U,W,GOAL
from simulations.scale06.run import R
from backend.database.models import Tenant
from backend.database.session import SessionLocal
from backend.core.execution.identity import fingerprint
from backend.economy.treasury.paper import PaperTreasury
from backend.economy.treasury.commercial import event_summary
from unittest.mock import patch

class RevenueWorld(prior.EnterpriseWorld):
    def __init__(self,path,services,reopen=False):
        super().__init__(path,services,reopen)
        if not reopen and int(path.name[1:])>=143:
            with SessionLocal() as db:
                org=db.get(Tenant,T);cfg=dict(org.settings["fixture_governance"])
                cfg["operations"]=list(set(cfg["operations"])|{"fixture_offer_draft","fixture_offer_submit"})
                org.settings={**org.settings,"fixture_governance":cfg};db.commit()
    async def demand(self,*,agreed=True):
        self.cycle_mode=True
        o,body=await self.offer(identity_="unused-terms",train=False,seed=False)
        raw=dict(identity="demand-1",tenant=T,principal=U,kind="demand",lead_id=o.lead_id,
                 workforce_id=o.workforce_id,goal=GOAL,max_price_cents=1300,liability_cents=400,expiry=500)
        self.provider.seed_demand(raw,agreed=agreed)
        return raw,body
    async def quote(self,raw,*,expected=202):
        return await self.req("POST",R+"/quotes",{"demand_id":raw["identity"],"price_cents":1000,
                       "agent_id":"agent-"+T},token="quote",expected=expected)
    async def quote_view(self,q):
        return await self.req("GET",R+"/quotes/"+q["quote_id"])
    async def send_quote(self,q,*,digest=None,fixture=True,expected=202):
        return await self.req("POST",R+"/quotes/"+q["quote_id"]+"/submit",
             {"draft_digest":digest or q["draft_digest"],"fixture_only":fixture},token="quote-submit",expected=expected)
    async def accepted_offer(self,agreed=True):
        await self.train();raw,body=await self.demand(agreed=agreed)
        q=await self.quote(raw);await self.drain();q=await self.quote_view(q)
        self.check("canonical quote has independent accepted artifact",bool(q["draft_digest"]),True)
        await self.send_quote(q);await self.drain();v=await self.quote_view(q)
        self.check("independent fixture customer response",v["response"]["status"],"AGREED" if agreed else "DECLINED")
        return v,body
    async def register_financial(self,contract,seq,kind,amount,*,acceptance=None,reference=None,payee="1devteam-fixture",expected=200):
        rid=self.provider.pay_event(T,contract,seq,kind,amount,acceptance=acceptance,reference=reference,payee=payee)
        result=await self.req("POST",R+"/contracts/"+contract+"/reconcile",{"payment_receipt_id":rid},expected=expected)
        return rid,result
    async def known_contract(self,*,complete=True):
        v,body=await self.accepted_offer()
        contract=v["response"]["offer"]
        body["fixture_offer_id"]=contract
        await self.hold_delivery();await self.deal(body)
        if complete:self.wake.set();await self.drain()
        return contract
    async def accept_contract(self,contract):
        v=await self.req("GET",R+"/contracts/"+contract)
        return self.provider.accept(T,contract,self.key(v["run_id"]),v["report"]["binding"]["artifact_digest"],1000)

async def scenario(w,i):
    C=w.check
    if i==143:
        await w.train();raw,_=await w.demand();q=await w.quote(raw);await w.drain();q=await w.quote_view(q)
        C("verified proposal actual demand",q["draft"]["demand"],raw["identity"])
        C("draft has no customer response",q["response"],None)
        C("no commercial commitment from draft",len(w.root_rows()),0)
    elif i==144:
        await w.train();raw,_=await w.demand();q=await w.quote(raw);await w.drain();q=await w.quote_view(q)
        await w.send_quote(q,digest="forged",expected=409)
        await w.send_quote(q,fixture=False,expected=422)
        C("wrong digest and no authority create no response",(await w.quote_view(q))["response"],None)
    elif i==145:
        c=await w.known_contract()
        v=await w.req("GET",R+"/contracts/"+c)
        C("accepted sourced offer executes native report",v["status"],"awaiting_customer")
        C("submission not payment",v["recognized_revenue_cents"],0)
    elif i==146:
        v,_=await w.accepted_offer(agreed=False)
        C("declined offer creates no contract terms",v["response"]["offer"],None)
        C("declined offer no promise of income",len(w.root_rows()),0)
    elif i==147:
        c=await w.known_contract(complete=False);available=PaperTreasury.spendable(w.repo.tenant_snapshot(T),T)
        before=w.cash();_,v=await w.register_financial(c,1,"advance",300)
        C("advance cash independently accounted",w.cash(),before+300)
        C("advance is not earned revenue",v["recognized_revenue_cents"],0)
        C("unearned deposit cannot finance work",PaperTreasury.spendable(w.repo.tenant_snapshot(T),T),available)
        w.wake.set();await w.drain()
    elif i==148:
        c=await w.known_contract(complete=False)
        r1,_=await w.register_financial(c,1,"advance",300)
        w.wake.set();await w.drain();a=await w.accept_contract(c)
        v=await w.req("POST",R+"/contracts/"+c+"/reconcile",{})
        C("accepted advance recognized separately",v["recognized_revenue_cents"],300)
        r2,v=await w.register_financial(c,2,"payment",400,acceptance=a)
        C("partial actual cash earns only paid part",v["recognized_revenue_cents"],700)
        await w.req("POST",R+"/contracts/"+c+"/reconcile",{"payment_receipt_id":r2})
        r3,v=await w.register_financial(c,3,"payment",300,acceptance=a)
        C("full classified payment settled",v["status"],"settled")
        C("net earned 1000 no duplicates",v["recognized_revenue_cents"],1000)
    elif i==149:
        c=await w.known_contract();a=await w.accept_contract(c)
        await w.req("POST",R+"/contracts/"+c+"/reconcile",{})
        r1,v=await w.register_financial(c,1,"payment",1000,acceptance=a)
        r2,v=await w.register_financial(c,2,"refund",200,acceptance=a,reference=r1)
        C("verified refund reverses earned revenue",v["recognized_revenue_cents"],800)
        C("adjusted contract not silently settled",v["status"],"adjusted")
        await w.req("POST",R+"/contracts/"+c+"/reconcile",{"payment_receipt_id":r2})
        before=w.repo.tenant_snapshot(T)
        await w.register_financial(c,4,"refund",100,acceptance=a,reference=r1,expected=409)
        C("out of order financial effect held",w.repo.tenant_snapshot(T),before)
    elif i==150:
        c=await w.known_contract(complete=False)
        r1,_=await w.register_financial(c,1,"advance",300)
        w.wake.set();await w.drain();a=await w.accept_contract(c)
        await w.req("POST",R+"/contracts/"+c+"/reconcile",{})
        r2,v=await w.register_financial(c,2,"payment",700,acceptance=a)
        _,v=await w.register_financial(c,3,"refund",100,acceptance=a,reference=r2)
        C("end to end independent net earned",v["financial_summary"]["earned_cents"],900)
        C("simulated beneficiary explicit",v["financial_summary"]["payee"],"1devteam-fixture")
        C("simulated receipts not actual income",v["financial_summary"]["real_income_verified"],False)
        p=await w.req("GET",R+"/paper-dashboard")
        C("canonical dashboard same net earned",p["tenant_recognized_revenue_cents"],900)
    else:raise ValueError(i)

async def extras(w,i):
    if i<=141:return await prior.extras(w,i)
    try:await scenario(w,i)
    finally:await w.halt()
def main():
    with patch.object(base,"PostgresWorld",RevenueWorld),patch.object(base,"extras",extras):return base.main()
if __name__=="__main__":raise SystemExit(main())
