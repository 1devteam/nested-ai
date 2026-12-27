"""Native economic experience decisions through the existing commercial API."""
from simulations.scale02 import scope
from simulations.scale06 import run as prior
from simulations.scale04 import run as base
from simulations.scale02.run import T,B,U,V,GOAL,OTHER
from backend.core.execution.identity import fingerprint,identity
from backend.economy.treasury.commercial import CommercialSettlement
from dataclasses import replace
from unittest.mock import patch

R=prior.R

class EconomicWorld(prior.CommercialWorld):
    async def economic_offer(self,oid,amount=1000,goal=GOAL,train=False,expiry=500):
        offer,body=await self.offer(identity_=oid,amount=amount,train=train,seed=False,expiry=expiry)
        offer=replace(offer,goal_digest=fingerprint(goal))
        body["goal"]=goal
        self.report_goals=(goal,)
        self.provider.offers([offer])
        return offer,body

    async def execute_offer(self,offer,body,status="ACCEPTED",pay=True):
        self.report_goals=(body["goal"],)
        await self.deal(body);await self.drain()
        v=await self.contract(offer)
        self.check("verified report before customer decision",v["status"],"awaiting_customer")
        a=self.provider.accept(T,offer.identity,self.key(v["run_id"]),
                               v["report"]["binding"]["artifact_digest"],offer.collectible_cents,status=status)
        result=await self.reconcile(offer)
        if status=="ACCEPTED" and pay:
            result=await self.reconcile(offer,self.provider.pay(T,offer.identity,a,offer.collectible_cents))
        return result,a

    async def compare(self,*offers,user=U):
        return await self.req("POST",R+"/offers/compare",{"offer_ids":[o.identity for o in offers]},user=user)

def alt(result,o):
    return next(a for a in result["alternatives"] if a["id"]==o.identity)

async def extras(w,i):
    if i<=80:return await prior.extras(w,i)
    ck=w.check
    if i==81:
        # Both were admitted before outcomes: no hindsight in the learning sequence.
        a,ba=await w.economic_offer("paid-first",1000,train=True)
        b,bb=await w.economic_offer("declined-second",1000)
        candidate,bc=await w.economic_offer("high-face",1400)
        alternate,bd=await w.economic_offer("alternate-goal",1100,OTHER)
        pre=await w.compare(candidate,alternate)
        ck("before evidence highest face wins",pre["selected"],candidate.identity)
        w.report_goals=(GOAL,)
        await w.deal(ba);await w.deal(bb);await w.drain()
        for o,status in ((a,"ACCEPTED"),(b,"REJECTED")):
            v=await w.contract(o)
            ev=w.provider.accept(T,o.identity,w.key(v["run_id"]),v["report"]["binding"]["artifact_digest"],
                                 o.collectible_cents,status=status)
            await w.reconcile(o,w.provider.pay(T,o.identity,ev,o.collectible_cents) if status=="ACCEPTED" else None)
        result=await w.compare(candidate,alternate)
        known=alt(result,candidate);new=alt(result,alternate)
        ck("experience reverses ranking",result["selected"],alternate.identity)
        ck("half face collected empirically",known["experience"]["collection_fraction"],{"numerator":1000,"denominator":2000})
        ck("verified actual costs",known["experience"]["verified_cost_cents"],200)
        ck("loss not ignored",known["experience"]["realized_net_cents"],800)
        ck("hard cap retained in projection",known["net"],300)
        ck("cold unrelated cohort not trained with first outcome",new["experience"]["samples"],[])
        ck("actual book not projected income",w.cash(),50700)
        await w.execute_offer(alternate,bd)
        ck("third actual cycle paid separately",w.cash(),51700)
        w.restart(10)
        ck("persisted decision after restart",(await w.compare(candidate))["selected"],candidate.identity)
        ck("compare not spend",w.reserved(),0)
    elif i==82:
        a,ba=await w.economic_offer("decline",1000,train=True)
        v,a_digest=await w.execute_offer(a,ba,status="REJECTED")
        ck("independent refusal terminal commercial status",v["status"],"customer_declined")
        ck("refusal no income",v["recognized_revenue_cents"],0)
        ck("expense retained",w.cash(),49800)
        future,b=await w.economic_offer("next-same",5000)
        old=w.count()
        proposal=await w.compare(future)
        ck("known noncollection holds even high quote",proposal["selected"],"no_action")
        ck("zero collection forecast",alt(proposal,future)["projected_collection_cents"],0)
        await w.deal(b,expected=409)
        ck("no new command on rejected economics",w.count(),old)
        wrong=w.provider.pay(T,a.identity,a_digest,a.collectible_cents)
        await w.reconcile(a,wrong,expected=409)
        ck("cannot settle rejected customer",w.cash(),49800)
        ck("technical reviewer learning preserved",await w.rt.observer.supports(T,"reviewer","artifact:review"),True)
        ck("no positive payment learned",await w.rt.observer.supports(T,"reviewer","commercial:report"),False)
        await w.reconcile(a)
        ck("customer replay no funds",w.cash(),49800)
    elif i==83:
        a,ba=await w.economic_offer("unpaid",1000,train=True)
        v,_=await w.execute_offer(a,ba,pay=False)
        ck("accepted is not cash",v["status"],"accepted_unpaid")
        future,b=await w.economic_offer("next",800)
        w.restart(1000)
        # New offer must be current even while old offer expired.
        fresh,b=await w.economic_offer("fresh",800,expiry=2000)
        result=await w.compare(future,fresh)
        row=alt(result,fresh)
        ck("unpaid not fabricated negative",row["experience"]["samples"],[])
        ck("unpaid remains visible",row["experience"]["pending"][0]["contract"],a.identity)
        ck("cold remains explicit",row["reason"],"bounded_cold_opportunity")
        ck("expired excluded",alt(result,future)["eligible"],False)
        ck("no revenue from unpaid commitment",w.cash(),49800)
    elif i==84:
        a,ba=await w.economic_offer("pending-observation",1000,train=True)
        await w.deal(ba);await w.drain();v=await w.contract(a)
        ev=w.accept_external(a,v)
        rid=w.provider.pay(T,a.identity,ev,a.collectible_cents)
        future,b=await w.economic_offer("next",1000)
        async def lost(*args,**kwargs):raise RuntimeError("simulated ILE unavailable")
        with patch.object(w.rt.observer,"observe_commercial",lost):
            await w.reconcile(a,rid)
        ck("settled cash despite observer interruption",w.cash(),50800)
        result=await w.compare(future)
        ck("missing learned evidence is not cold",result["selected"],"no_action")
        ck("explicit unresolved receipt",alt(result,future)["experience"]["unresolved"],[a.identity])
        w.restart(10)
        await (await w.transport()).recover()
        result=await w.compare(future)
        ck("durable scan heals learning",result["selected"],future.identity)
        ck("one real cash credit",w.cash(),50800)
        ck("exactly one commercial sample",len(alt(result,future)["experience"]["samples"]),1)
    elif i==85:
        a,ba=await w.economic_offer("bad-decline",1000,train=True)
        await w.deal(ba);await w.drain();v=await w.contract(a)
        w.provider.accept(T,a.identity,w.key(v["run_id"]),"wrong-artifact",a.collectible_cents,status="REJECTED")
        await w.reconcile(a,expected=409)
        next_offer,b=await w.economic_offer("fresh",1000)
        p=await w.compare(next_offer)
        ck("unreconciled external refusal holds",p["selected"],"no_action")
        ck("no false adverse learning",alt(p,next_offer)["experience"]["samples"],[])
        ck("no booking of false negative",len(w.repo.tenant_snapshot(T)["acceptances"]),0)
        ck("not fabricated income",w.cash(),49800)
    elif i==86:
        a,ba=await w.economic_offer("paid",1000,train=True)
        await w.execute_offer(a,ba)
        next_offer,b=await w.economic_offer("other",1000)
        # An inaccessible current source cannot be transformed into a pricing signal.
        original=w.provider.payment
        with patch.object(w.provider,"payment",lambda tenant,rid:None):
            result=await w.compare(next_offer)
            ck("provider proof unavailable holds",result["selected"],"no_action")
            ck("no verified samples from inaccessible payment",alt(result,next_offer)["experience"]["samples"],[])
            await w.deal(b,expected=409)
        ck("proof recovery restores same observation",(await w.compare(next_offer))["selected"],next_offer.identity)
        ck("foreign tenant cannot consume principal history",(await w.compare(next_offer,user=V))["selected"],"no_action")
        ck("balance unchanged",w.cash(),50800)
    elif i==87:
        a,ba=await w.economic_offer("partial-decline",1000,train=True)
        await w.deal(ba);await w.drain();v=await w.contract(a)
        w.provider.accept(T,a.identity,w.key(v["run_id"]),v["report"]["binding"]["artifact_digest"],1000,status="REJECTED")
        future,b=await w.economic_offer("future",1000)
        ck("unrecorded independent decline does not count as learning",(await w.compare(future))["selected"],"no_action")
        await w.reconcile(a)
        w.restart(10)
        p=await w.compare(future)
        ck("negative outcome retained after restart",p["selected"],"no_action")
        ck("retained independently verified cost",alt(p,future)["experience"]["verified_cost_cents"],100)
        ck("negative outcome cash loss",alt(p,future)["experience"]["realized_net_cents"],-100)
    else:raise ValueError(i)

def main():
    with patch.object(base,"PostgresWorld",EconomicWorld),patch.object(base,"extras",extras):
        return base.main()
if __name__=="__main__":raise SystemExit(main())
