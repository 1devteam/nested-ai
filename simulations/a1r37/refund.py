"""Independent v2 payment/refund/closure witness through ordinary configured ASGI."""
from simulations.scale02 import scope
from unittest.mock import patch
from simulations.scale02.run import T,OTHER
from simulations.a1r14.run import World as PriorWorld
from simulations.scale04 import run as base
from backend.core.execution.identity import fingerprint
from backend.economy.treasury.experience import commercial_evidence

class World(PriorWorld):
    async def financial_corrections(self):
        await self.boot()
        await self.actual_training()
        offer=await self.make_offer("r37-v2-customer",OTHER,1200)
        self.provider.offers([offer])
        d=await self.run_slot([offer],"r37-v2-work",OTHER)
        self.check("actual scheduled v2 work selected",d["selected"],[offer.identity])
        view=await self.contract(offer)
        self.check("actual independently fulfilled report awaits buyer",view["status"],"awaiting_customer")
        accepted=self.provider.accept(T,offer.identity,self.key(view["run_id"]),view["report"]["binding"]["artifact_digest"],1200)
        initial=self.provider.pay_event(T,offer.identity,1,"payment",1200,acceptance=accepted)
        await self.reconcile(offer,initial)
        def evidence():return commercial_evidence(self.repo.tenant_snapshot(T),self.provider,T,offer.identity)
        self.check("v2 actual full settled evidence",evidence()["received_cents"],1200)
        self.check("v2 initial status",evidence()["status"],"settled")
        # Observation may catch up asynchronously; explicitly observe the
        # original gateway-bound result and preserve it before a refund.
        original="verified-payment:"+fingerprint([T,initial])+":ability"
        import asyncio
        for _ in range(200):
            snap=await self.rt.observer.runtime(T).current()
            if any(r.identity==original for r in snap.ledger.observations):break
            await asyncio.sleep(.075)
        self.check("initial independent payment observation",any(r.identity==original for r in snap.ledger.observations),True)
        refund=self.provider.pay_event(T,offer.identity,2,"refund",200,acceptance=accepted,reference=initial)
        await self.reconcile(offer,refund)
        self.check("new refund invalidates full settled inference",evidence(),None)
        self.check("initial payment observation withdrawn",original in (await self.rt.observer.runtime(T).current()).ledger.withdrawn,True)
        closure=self.provider.close_financial(T,offer.identity,accepted)
        await self.reconcile(offer)
        self.check("new independently closed collection",evidence()["received_cents"],1000)
        self.check("adjusted outcome distinct",evidence()["status"],"closed_adjusted")
        old="verified-closure:"+fingerprint([T,closure["closure_id"]])+":net"
        self.check("actual adjusted observation",any(r.identity==old for r in (await self.rt.observer.runtime(T).current()).ledger.observations),True)
        # Independent later event cannot use obsolete inventory/closure.
        refund2=self.provider.pay_event(T,offer.identity,3,"refund",100,acceptance=accepted,reference=initial)
        self.check("unreconciled later event invalidates previous closure",evidence(),None)
        await self.reconcile(offer,refund2)
        self.check("obsolete closure withdrawn",old in (await self.rt.observer.runtime(T).current()).ledger.withdrawn,True)
        new=self.provider.close_financial(T,offer.identity,accepted)
        await self.reconcile(offer)
        self.check("second independently closed net",evidence()["received_cents"],900)
        self.check("technical competence unaffected",await self.rt.observer.supports(T,"reviewer","artifact:review"),True)
        final=self.cash()
        await self.stop_api();await self.start_api()
        self.check("new financial truth retained through restart",evidence()["received_cents"],900)
        self.check("no duplicate settlement after restart",self.cash(),final)
        self.record_result("v2-closures",{"original":initial,"first":closure,"second":new,"net":900,"paper_cash":final})
        await self.no_model()

async def extras(w,i):
    try:await w.financial_corrections()
    finally:await w.halt()

def main():
    with patch.object(base,"PostgresWorld",World),patch.object(base,"extras",extras):
        return base.main()
if __name__=="__main__":raise SystemExit(main())
