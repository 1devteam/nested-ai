"""A1 pass 3: independent correction reaches actual decision and invocation."""
from simulations.scale02 import scope
from simulations.scale04 import run as base
from simulations.a1pass2 import run as prior
from simulations.scale02.run import T,U,GOAL,OTHER,M
from simulations.scale08.run import slot
from backend.core.execution.commercial_application import CommercialApplication
from backend.agents.tools.tool_registry import WebSearchTool
from unittest.mock import patch

class LearningWorld(prior.RevenueWorld):
    async def negative_research(self):
        # Native investigator receives an actual scoped provider result with insufficient
        # inventory and produces a rejected artifact. No synthetic observation injected.
        m=await self.submit(token="negative-actual",goal=GOAL)
        async def no_rows(tool,query,max_results=5):
            self.calls.append({"tenant":T,"query":query,"negative_control":True})
            return {"success":True,"results":[]}
        with patch.object(WebSearchTool,"execute",no_rows):
            await self.rt.drain_one(self.key(m["id"]),T,"negative")
        r=self.repo.tenant_snapshot(T)["commands"][self.key(m["id"])]
        self.check("actual negative result not accepted",r["state"],"failed")
        self.check("contradiction removes learned research support",await self.rt.observer.supports(T,"researcher","roofing companies"),False)
    async def qualify(self,category="roofing companies"):
        from urllib.parse import urlencode
        return await self.req("GET","/api/v1/meta-learning/qualification?"+urlencode({"capability":"researcher","category":category}))

async def scenario(w,i):
    C=w.check
    if i==151:
        await w.boot()
        q=await w.qualify();C("cold knowledge held",q["mode"],"unqualified")
        m=await w.submit();await w.drain();await w.wait_supported(T,"researcher","roofing companies")
        q=await w.qualify();C("actual observation qualifies",q["mode"],"qualified")
        C("nonempty exact support dependencies",bool(q["dependencies"]),True)
        C("unrelated cold knowledge unqualified",(await w.qualify("plumbing companies"))["mode"],"unqualified")
    elif i==152:
        await w.train()
        x=await w.internal("internal",kind="research");j=await w.ej(cap=1);w.seed(slot(0),(x,GOAL))
        await w.hold_delivery()
        orig=w.rt.admit_workforce;changed=False
        async def revise(*args,**kwargs):
            nonlocal changed
            result=await orig(*args,**kwargs)
            if kwargs.get("internal") and not changed:
                changed=True;await w.negative_research()
            return result
        with patch.object(w.rt,"admit_workforce",revise):
            await w.fire(j,expected=409)
        C("actual correction during preparation",changed,True)
        C("stale evidence never admits occurrence",len((await w.history(j))["occurrences"]),0)
        C("no internal root with stale support",not any(r["intent"].get("metadata",{}).get("internal_offer") for r in w.repo.tenant_snapshot(T)["commands"].values()),True)
    elif i==153:
        await w.train();x=await w.internal("future",kind="research")
        j=await w.ej(cap=1);w.seed(slot(0),(x,GOAL));await w.hold_delivery();await w.fire(j)
        root=next(r["command"] for r in (await w.decision(j))["members"])
        await w.negative_research();before=len(w.calls)
        await w.rt.drain_one(root,T,"consumer")
        C("pending root held after relevant correction",w.repo.tenant_snapshot(T)["commands"][root]["state"],"queued")
        C("no provider invocation after material contradiction",len(w.calls),before)
    elif i==154:
        await w.train();x=await w.internal("stable",kind="research");j=await w.ej(cap=1);w.seed(slot(0),(x,GOAL))
        await w.hold_delivery();await w.fire(j)
        root=next(r["command"] for r in (await w.decision(j))["members"])
        m=await w.submit(goal=OTHER,token="new-unrelated")
        await w.rt.drain_one(w.key(m["id"]),T,"unrelated")
        C("unrelated category acquired",await w.rt.observer.supports(T,"researcher","plumbing companies"),True)
        await w.rt.drain_one(root,T,"consumer")
        C("original proof retained despite unrelated knowledge",w.repo.tenant_snapshot(T)["commands"][root]["state"],"succeeded")
    elif i==155:
        c=await w.known_contract();a=await w.accept_contract(c)
        await w.req("POST",R+"/contracts/"+c+"/reconcile",{})
        r,v=await w.register_financial(c,1,"payment",1000,acceptance=a)
        C("settled outcome informs commercial skill",await w.rt.observer.supports(T,"reviewer","commercial:report"),True)
        _,v=await w.register_financial(c,2,"refund",200,acceptance=a,reference=r)
        C("verified correction withdraws outdated commercial support",await w.rt.observer.supports(T,"reviewer","commercial:report"),False)
        C("technical proof unaffected by buyer adjustment",await w.rt.observer.supports(T,"reviewer","artifact:review"),True)
        current=await w.rt.observer.runtime(T).current()
        C("withdrawal append-only",bool(current.ledger.withdrawn),True)
        C("actual settled cash after refund",v["recognized_revenue_cents"],800)
    elif i==156:
        w.cycle_mode=True;await w.boot()
        o=await w.internal("trial",kind="learning")
        j=await w.ej(cap=1);w.seed(slot(0),(o,GOAL));await w.hold_delivery();await w.fire(j)
        d=await w.decision(j);k=d["members"][0]["command"]
        C("trial mode pinned",w.repo.tenant_snapshot(T)["commands"][k]["intent"]["metadata"]["qualification"]["mode"],"trial")
        await w.finish_members(j)
        C("trial yields qualified native evidence",(await w.qualify())["mode"],"qualified")
        C("trial does not create contract or revenue",len(w.root_rows()),0)
    else:raise ValueError(i)

from simulations.scale06.run import R
async def extras(w,i):
    if i<=150:return await prior.extras(w,i)
    try:await scenario(w,i)
    finally:await w.halt()
def main():
    with patch.object(base,"PostgresWorld",LearningWorld),patch.object(base,"extras",extras):return base.main()
if __name__=="__main__":raise SystemExit(main())
