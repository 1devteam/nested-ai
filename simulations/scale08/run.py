"""Actual canonical nominal market cycle through native scheduler and commercial API."""
from simulations.scale02 import scope
from simulations.scale07 import run as prior
from simulations.scale04 import run as base
from simulations.scale02.run import T,B,U,V,W,GOAL,OTHER,S
from backend.core.execution.economic_cycle import EconomicCycle
from backend.core.execution.identity import identity
from datetime import datetime,timezone,timedelta
from fastapi import HTTPException
from unittest.mock import patch
import asyncio,json

START="2026-12-27T16:00:00+00:00"
def slot(n):
    return (datetime.fromisoformat(START)+timedelta(minutes=n)).isoformat()
USER={"tenant_id":T,"user_id":U}

class CycleWorld(prior.EconomicWorld):
    cycle_mode=False
    def factory(self):
        ex=super().factory()
        if not self.cycle_mode:return ex
        model=ex.llm_service.get_llm.return_value
        original=model.ainvoke.side_effect
        async def bound_model(messages):
            prompt=messages[-1].content
            if '"sub_missions"' in prompt and 'Verified report:' in prompt:
                goal=next((line.removeprefix("Goal: ") for line in prompt.splitlines() if line.startswith("Goal: ")),None)
                if goal in (GOAL,OTHER):
                    old=self.report_goals;self.report_goals=(goal,)
                    try:return await original(messages)
                    finally:self.report_goals=old
            return await original(messages)
        model.ainvoke.side_effect=bound_model
        return ex

    async def econ_job(self,*,start=START,cap=4,total=1200,per=400,market="fixture-market",goals=None,
                       token="economic",expected=201,fixture=True,user=U):
        self.cycle_mode=True
        return await self.req("POST",S,{"name":"Bounded market opportunity","agent_id":"agent-"+(B if user==V else T),
            "trigger_type":"interval","interval_seconds":60,"max_runs":cap,"nominal_start":start,
            "mission_payload":{"economic_cycle":{"fixture_only":fixture,"market":market,"goals":goals or [GOAL,OTHER],
                "max_offer_liability_cents":per,"max_total_liability_cents":total}}},
                token=token,user=user,expected=expected)

    def seed(self,slot_,*offers,market="fixture-market",principal=U):
        self.provider.seed_market(T,principal,market,slot_,[{"id":o.identity,"goal":g} for o,g in offers])

    async def history(self,job,user=U,expected=200):
        return await self.req("GET",S+"/"+job["id"]+"/economic-history",user=user,expected=expected)

    async def external_result(self,offer,*,status="ACCEPTED",pay=True,wrong=False):
        v=await self.contract(offer)
        self.check("actual report awaits external decision",v["status"],"awaiting_customer")
        digest=self.provider.accept(T,offer.identity,self.key(v["run_id"]),v["report"]["binding"]["artifact_digest"],
                                    offer.collectible_cents,status=status)
        if pay and status=="ACCEPTED":self.provider.pay(T,offer.identity,digest,offer.collectible_cents+int(wrong))
        return digest

    async def tick(self,at=slot(4)):
        return await self.timer().tick_candidate(at)

async def extras(w,i):
    if i<=87:return await prior.extras(w,i)
    C=w.check
    if i==88:
        a,_=await w.economic_offer("first",1000,train=True)
        b,_=await w.economic_offer("second",1000)
        high,_=await w.economic_offer("high",1400)
        other,_=await w.economic_offer("other",1100,OTHER)
        fourth,_=await w.economic_offer("fourth",3000,OTHER)
        for time,offers in ((slot(0),[(a,GOAL)]),(slot(1),[(b,GOAL)]),(slot(2),[(high,GOAL),(other,OTHER)]),(slot(3),[(fourth,OTHER)])):
            w.seed(time,*offers)
        job=await w.econ_job()
        await w.tick()
        h=await w.history(job);C("exact first occurrence only",len(h["occurrences"]),1)
        C("selected first independent offer",h["occurrences"][0]["decision"]["selected"],a.identity)
        C("no money before execution",w.cash(),49900);C("maximum liability",w.reserved(),400)
        await w.drain();await w.tick()
        C("unpaid prior blocks catchup",len((await w.history(job))["occurrences"]),1)
        await w.external_result(a)
        await w.tick()
        h=await w.history(job);C("automatically reconciled paid first",h["occurrences"][0]["status"],"settled")
        C("second admitted on next slot",h["occurrences"][1]["decision"]["selected"],b.identity)
        await w.drain();await w.external_result(b,status="REJECTED")
        await w.tick()
        h=await w.history(job)
        C("automatically recorded refusal",h["occurrences"][1]["status"],"customer_declined")
        d=h["occurrences"][2]["decision"];C("actual learning changed third selection",d["selected"],other.identity)
        C("market decision uses half collection",next(x for x in d["proposal"]["alternatives"] if x["id"]==high.identity)["experience"]["collection_fraction"],
          {"numerator":1000,"denominator":2000})
        await w.drain();await w.external_result(other)
        await w.tick()
        h=await w.history(job);C("fourth cap consumed as no action not command",h["occurrences"][3]["status"],"no_action")
        C("three distinct report commands",len([x for x in h["occurrences"] if x["run_id"]]),3)
        C("total worst liability cap",h["committed_liability_cents"],1200)
        C("paper capital after autonomous reconciliation",w.cash(),51700)
        C("nominal cursor exhausted",(await w.req("GET",S+"/"+job["id"]))["next_run_at"],None)
        C("no-action projected as no mission",(await w.req("GET",S+"/"+job["id"]))["last_run_mission_id"],None)
        w.restart(20);await w.tick();C("restarts no duplicate credit",w.cash(),51700)
    elif i==89:
        job=await w.econ_job(cap=2,total=400)
        await w.tick();C("missing source holds cursor",len((await w.history(job))["occurrences"]),0)
        w.seed(slot(0))
        await w.req("POST",S+"/"+job["id"]+"/pause");await w.tick()
        C("pause holds even known empty market",len((await w.history(job))["occurrences"]),0)
        await w.req("POST",S+"/"+job["id"]+"/resume");await w.tick()
        C("verified empty market produces no action",(await w.history(job))["occurrences"][0]["status"],"no_action")
        await w.req("POST",S+"/"+job["id"]+"/trigger",expected=409,token="manual-denied")
        w.seed(slot(1),principal=W);await w.tick()
        C("foreign principal market source holds",len((await w.history(job))["occurrences"]),1)
        C("no fake commands or costs",w.count(),0);C("cash unchanged",w.cash(),50000)
        await w.history(job,user=W,expected=404);await w.history(job,user=V,expected=404)
    elif i==90:
        a,_=await w.economic_offer("atomic",1000,train=True)
        job=await w.econ_job(cap=1,total=400);w.seed(slot(0),(a,GOAL))
        cycle=EconomicCycle(w.rt);before=w.repo.snapshot()
        for kwargs in ({"fault":True},{"lost_ack":True}):
            try:await cycle.fire(USER,job["id"],slot(0),slot(0),**kwargs)
            except HTTPException as exc:C("actual transaction interruption",exc.status_code,409)
            else:raise AssertionError("fault must hold acknowledgement")
            if "fault" in kwargs:C("atomic rollback of cursor reserve and plan",w.repo.snapshot(),before)
        C("lost acknowledgement retains exact one occurrence",len((await w.history(job))["occurrences"]),1)
        v=await cycle.fire(USER,job["id"],slot(0),slot(0))
        C("replay uses same actual mission",v["mission_id"],(await w.history(job))["occurrences"][0]["run_id"])
        C("one maximum liability",w.reserved(),400)
        await w.drain();await w.external_result(a);await w.tick()
        C("exhausted schedule still reconciles committed work",w.cash(),50800)
        C("one contract payment",(await w.history(job))["occurrences"][0]["status"],"settled")
    elif i==91:
        a,_=await w.economic_offer("concurrent",1000,train=True)
        job=await w.econ_job(cap=1,total=400);w.seed(slot(0),(a,GOAL))
        async def run():
            try:return await EconomicCycle(w.rt).fire(USER,job["id"],slot(0),slot(0))
            except HTTPException as exc:return {"held":exc.status_code}
        out=await asyncio.gather(*[run() for _ in range(6)])
        C("competing scheduler calls one run",len({x["mission_id"] for x in out if "mission_id" in x}),1)
        C("one occurrence",len((await w.history(job))["occurrences"]),1)
        C("one full liability",w.reserved(),400)
        await w.drain();await w.external_result(a);await w.tick()
        C("one credit",w.cash(),50800)
    elif i==92:
        a,_=await w.economic_offer("bad-payment",1000,train=True)
        b,_=await w.economic_offer("next",2000)
        job=await w.econ_job(cap=2,total=800);w.seed(slot(0),(a,GOAL));w.seed(slot(1),(b,GOAL))
        await w.tick();await w.drain();await w.external_result(a,wrong=True)
        await w.tick();h=await w.history(job)
        C("wrong independent payment no next slot",len(h["occurrences"]),1)
        C("acceptance not revenue",h["occurrences"][0]["status"],"accepted_unpaid")
        C("actual work cost retained",w.cash(),49800)
        C("no settlement",len(w.repo.tenant_snapshot(T)["payment_receipts"]),0)
        await w.req("POST",S+"/"+job["id"]+"/pause");await w.tick()
        C("paused schedule no new admission",len((await w.history(job))["occurrences"]),1)
    elif i==93:
        a,_=await w.economic_offer("timer",1000,train=True)
        start=(datetime.now(timezone.utc)+timedelta(seconds=1.5)).isoformat()
        w.seed(start,(a,GOAL));job=await w.econ_job(start=start,cap=1,total=400)
        svc=w.timer();await svc.start()
        try:await asyncio.sleep(4.5)
        finally:await svc.stop()
        h=await w.history(job);C("actual APScheduler wake admits one market report",len(h["occurrences"]),1)
        C("exact independently seeded nominal slot",h["occurrences"][0]["slot"],start)
        await w.drain();await w.external_result(a)
        await w.tick(datetime.now(timezone.utc).isoformat())
        C("paid fixture cycle after timer wake",w.cash(),50800)
    elif i==94:
        a,_=await w.economic_offer("forbidden-goal",2000,OTHER,train=True)
        b,_=await w.economic_offer("allowed-goal",1000)
        await w.econ_job(fixture=False,expected=422,token="not-fixture")
        await w.econ_job(total=100,per=400,expected=422,token="bad-cap")
        job=await w.econ_job(cap=1,total=400,goals=[GOAL])
        w.seed(slot(0),(a,OTHER),(b,GOAL))
        await w.tick();h=await w.history(job);C("goal restriction protects higher quote",h["occurrences"][0]["decision"]["selected"],b.identity)
        C("forbidden goal excluded",next(x for x in h["occurrences"][0]["decision"]["proposal"]["alternatives"] if x["id"]==a.identity)["eligible"],False)
        await w.drain();await w.external_result(b);await w.tick();C("only allowed offer cashed",w.cash(),50800)
    elif i==95:
        a,_=await w.economic_offer("shared-market-offer",1000,train=True)
        first=await w.econ_job(cap=1,total=400,market="first",token="first")
        second=await w.econ_job(cap=1,total=400,market="second",token="second")
        w.seed(slot(0),(a,GOAL),market="first");w.seed(slot(0),(a,GOAL),market="second")
        await w.tick();hs=[await w.history(j) for j in (first,second)]
        C("two market occurrences, one commercial command",sum(bool(r["run_id"]) for h in hs for r in h["occurrences"]),1)
        C("one reserve across schedules",w.reserved(),400)
        await w.drain();await w.external_result(a);await w.tick()
        C("one payment",w.cash(),50800)
    else:raise ValueError(i)

def main():
    with patch.object(base,"PostgresWorld",CycleWorld),patch.object(base,"extras",extras):return base.main()
if __name__=="__main__":raise SystemExit(main())
