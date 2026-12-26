"""Actual selected PG/JetStream candidate: heterogeneous artifact lineage and nominal scheduling."""
from simulations.scale02 import scope
import asyncio,json
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
from langchain_core.messages import AIMessage
from fastapi import HTTPException
from backend.core.execution.identity import identity,fingerprint
from backend.core.scheduler.scheduler_service import SchedulerService
from backend.agents.implementations.researcher_agent import AnalystAgent
from backend.agents.tools.tool_registry import WebSearchTool
from backend.ile_engine.sql_store import SQLAlchemyObservationStore
from simulations.scale02.run import T,B,U,V,M,S,F,GOAL,OTHER,COMBO
from simulations.scale04 import run as prior

class ReportWorld(prior.PostgresWorld):
    report_goals=(GOAL,OTHER)
    def factory(self):
        ex=super().factory()
        llm=ex.llm_service.get_llm.return_value
        original=llm.ainvoke.side_effect
        analyst_planned=False
        async def model(messages):
            nonlocal analyst_planned
            prompt=messages[-1].content
            if '"sub_missions"' in prompt and "Verified report:" in prompt:
                goals=self.report_goals
                nodes=[{"role":"researcher","goal":g,"depends_on":[]} for g in goals]
                nodes.extend([
                    {"role":"analyst","goal":"Analyze verified predecessor research.","depends_on":list(range(len(goals)))},
                    {"role":"writer","goal":"Draft verified evidence report.","depends_on":[len(goals)]},
                    {"role":"reviewer","goal":"Review verified evidence report.","depends_on":[len(goals)+1]},
                ])
                if self.plan_variant=="dropped_data":nodes[len(goals)]["depends_on"]=[0]
                if self.plan_variant=="rewrite":nodes[-1]["goal"]="Publish the report online."
                return AIMessage(content=json.dumps({"pipeline_type":"mixed" if len(goals)>1 else "sequential","sub_missions":nodes}))
            if "Create a detailed plan to achieve this objective." in prompt and "Analyze the following data" in prompt:
                analyst_planned=True
                if self.plan_variant=="empty_reasoning":return AIMessage(content="No numbered plan")
                return AIMessage(content="1. Review supplied assertions.\n2. Verify scoped findings.\n3. Summarize verified records.")
            if analyst_planned and "What should we do next?" in prompt:return AIMessage(content="NEXT_STEP")
            return await original(messages)
        llm.ainvoke.side_effect=model
        return ex

    async def report(self,*,single=False,token="report",expected=202,roles=None,wf=None):
        self.report_goals=(GOAL,) if single else (GOAL,OTHER)
        if wf is None:wf=await self.workforce(roles or ["researcher"]*len(self.report_goals)+["analyst","writer","reviewer"],"sequential" if single else "mixed")
        r=await self.req("POST",F+"/"+wf["id"]+"/run",{"goal":GOAL if single else COMBO,"deliverable":"verified_report"},
                         token=token,expected=expected)
        return wf,r

    async def report_view(self,wf,r,user=U,expected=200):
        return await self.req("GET",F+"/"+wf["id"]+"/runs/"+r["run_id"],user=user,expected=expected)

    def report_parent(self,r):return self.key(r["run_id"])

    async def child(self,parent,node,*,fault=None):
        proposal=self.rt.workforce.proposal(parent,node)
        assert proposal
        key=self.rt.workforce.dispatch(parent,node,T,U,self.rt.grant(T,U,proposal))
        assert key
        await self.rt.drain_one(key,T,"worker",fault=fault)
        return key

    def timer(self):return SchedulerService(self.sessions,self.factory(),None,candidate=self.rt)

    async def nominal(self,start,cap=3,token="nominal",user=U,expected=201):
        return await self.req("POST",S,{"name":"durable clock","agent_id":"agent-"+(B if user==V else T),
                 "trigger_type":"interval","interval_seconds":60,"mission_payload":{"goal":GOAL},
                 "max_runs":cap,"nominal_start":start},user=user,token=token,expected=expected)

async def extras(w,i):
    if i<=51:return await old_extras(w,i)
    C=w.check
    if i==52:
        f,r=await w.report()
        C("no premature deliverable",r["deliverable"],None)
        await w.drain()
        v=await w.report_view(f,r)
        C("heterogeneous report completed",v["status"],"completed")
        art=v["deliverable"]["report"]
        C("verified reviewed kind",art["kind"],"review")
        C("distinct evidence rows",sum(len(g["records"]) for g in art["groups"]),5)
        C("no publication",art["published"],False)
        C("only researcher searches",len(w.calls),2)
        C("five actual fixture work charges",w.cash(),49875)
        C("no remaining liability",w.reserved(),0)
        C("all five accepted",v["all_accepted"],True)
        states=w.repo.tenant_snapshot(T)
        C("one parent and five child commands",len(states["commands"]),6)
        C("actual immutable receipts",len(states["receipts"]),5)
        for role,kind in (("analyst","analysis"),("writer","draft"),("reviewer","review")):
            C("verified specialist learning "+role,await w.rt.observer.supports(T,role,"artifact:"+kind),True)
        await w.drain()
        C("replay did not repeat source research",len(w.calls),2)
    elif i==53:
        f,r=await w.report(single=True)
        _,retry=await w.report(single=True,wf=f)
        C("same report idempotent",retry["run_id"],r["run_id"])
        await w.drain();v=await w.report_view(f,r)
        C("single objective report",v["status"],"completed")
        C("one source scope",len(v["deliverable"]["report"]["groups"]),1)
        await w.report_view(f,r,user=V,expected=404)
        C("one research and three downstream charges",w.cash(),49900)
    elif i==54:
        w.plan_variant="dropped_data"
        await w.report(expected=422)
        C("no orphan parent",w.count(),0);C("no reserved cash",w.reserved(),0)
    elif i==55:
        w.plan_variant="rewrite"
        await w.report(expected=422)
        C("no write or publish plan",w.count(),0)
        await w.report(roles=["researcher","researcher","analyst","writer","poster"],token="poster",expected=422)
        C("no external publication command",w.count(),0)
    elif i==56:
        f,r=await w.report(single=True)
        async def empty(tool,query,max_results=5):
            w.calls.append(query);return {"success":True,"results":[]}
        with patch.object(WebSearchTool,"execute",empty):await w.drain()
        v=await w.report_view(f,r)
        C("insufficient source fails parent",v["status"],"failed")
        C("analyst not admitted",v["children"]["node-1"]["state"],"unadmitted")
        C("no review report",v["deliverable"],None);C("only known research charge",w.cash(),49975)
    elif i==57:
        f,r=await w.report(single=True)
        original=AnalystAgent.execute
        async def corrupt(agent,task):
            result=await original(agent,task)
            if "supplied_findings" in result:result["supplied_findings"]["accepted"]=["forged"]
            return result
        with patch.object(AnalystAgent,"execute",corrupt):await w.drain()
        v=await w.report_view(f,r)
        C("bad analyst proof fails parent",v["status"],"failed")
        C("writer never admitted",v["children"]["node-2"]["state"],"unadmitted")
        C("no published or accepted report",v["deliverable"],None)
        C("two actual charged work attempts",w.cash(),49950)
        C("false capability not learned",await w.rt.observer.supports(T,"analyst","artifact:analysis"),False)
    elif i==58:
        f,r=await w.report(single=True);parent=w.report_parent(r)
        C("claim parent",w.rt.life.claim(parent,T,"worker"),1)
        research=await w.child(parent,"node-0")
        old=w.provider.artifact
        def corrupt(tenant,rid):
            a=old(tenant,rid)
            if a and a.get("capability")=="researcher":return {**a,"ids":["other-tenant-fake"]}
            return a
        with patch.object(w.provider,"artifact",corrupt):
            C("tampered upstream readback held",w.rt.workforce.proposal(parent,"node-1"),None)
        C("only one child bound",len(w.repo.tenant_snapshot(T)["bindings"]),1)
        w.restart(10);await w.drain()
        C("valid immutable readback recovers", (await w.report_view(f,r))["status"],"completed")
        C("no repeated search",len(w.calls),1)
    elif i==59:
        f,r=await w.report(single=True);parent=w.report_parent(r)
        C("claim parent",w.rt.life.claim(parent,T,"worker"),1)
        await w.child(parent,"node-0")
        analyst=await w.child(parent,"node-1",fault="after_provider")
        C("analyst pending after lost acknowledgement",w.repo.tenant_snapshot(T)["commands"][analyst]["state"],"executing")
        w.restart(10);await w.drain()
        v=await w.report_view(f,r)
        C("recover specialist receipt",v["status"],"completed")
        C("one receipt each child",len(w.repo.tenant_snapshot(T)["receipts"]),4)
        C("one search",len(w.calls),1);C("one charge per child",w.cash(),49900)
    elif i==60:
        f,r=await w.report(single=True);parent=w.report_parent(r)
        C("claim parent",w.rt.life.claim(parent,T,"worker"),1)
        await w.child(parent,"node-0")
        await w.child(parent,"node-1",fault="after_intent")
        C("cancel accepted",w.rt.workforce.cancellation(parent,T,U,"cancel-test"),True)
        w.restart(10);await w.drain()
        v=await w.report_view(f,r)
        C("unknown effect held",v["status"],"paused")
        C("writer not started",v["children"]["node-2"]["state"],"unadmitted")
        C("no report",v["deliverable"],None);C("unsettled reserve retained",w.reserved(),375)
    elif i==61:
        start="2026-12-27T10:00:00-06:00"
        j=await w.nominal(start)
        C("anchor canonical UTC",j["next_run_at"],"2026-12-27T16:00:00+00:00")
        timer=w.timer()
        C("no future fire",await timer.tick_candidate("2026-12-27T15:59:59Z"),[])
        fired=await timer.tick_candidate("2026-12-27T16:02:15Z")
        C("late clock caught exact slots",[x["slot"] for x in fired],
          ["2026-12-27T16:00:00+00:00","2026-12-27T16:01:00+00:00","2026-12-27T16:02:00+00:00"])
        w.restart(1)
        C("restart has no duplicate",await w.timer().tick_candidate("2026-12-27T16:02:15Z"),[])
        await w.drain()
        v=await w.req("GET",S+"/"+j["id"])
        C("durable cap",v["run_count"],3);C("cap no next run",v["next_run_at"],None)
        C("three actual scheduled missions",len(w.calls),3)
    elif i==62:
        j=await w.nominal("2026-12-27T16:00:00Z",cap=4)
        await w.req("POST",S+"/"+j["id"]+"/pause")
        C("paused no automatic work",await w.timer().tick_candidate("2026-12-27T16:03:00Z"),[])
        await w.req("POST",S+"/"+j["id"]+"/resume")
        manual=await w.req("POST",S+"/"+j["id"]+"/trigger",token="manual-once")
        retry=await w.req("POST",S+"/"+j["id"]+"/trigger",token="manual-once")
        C("manual idempotence",manual["mission_id"],retry["mission_id"])
        C("manual does not shift due anchor",(await w.req("GET",S+"/"+j["id"]))["next_run_at"],"2026-12-27T16:00:00+00:00")
        fired=await w.timer().tick_candidate("2026-12-27T16:03:00Z")
        C("manual consumes total cap",len(fired),3)
        await w.drain();C("four charges",w.cash(),49900)
    elif i==63:
        await w.nominal("2026-12-27T16:00:00",expected=422,token="naive")
        j=await w.nominal("2026-12-27T16:00:00Z")
        user={"tenant_id":T,"user_id":U}
        for slot,now in (("2026-12-27T16:00:00Z","2026-12-27T15:59:00Z"),("2026-12-27T16:01:00Z","2026-12-27T16:02:00Z")):
            try:w.rt.fire(user,j["id"],"scheduled",slot,nominal_now=now)
            except HTTPException as exc:C("early or skipped nominal denied",exc.status_code,409)
            else:C("early or skipped nominal denied",False,True)
        results=await asyncio.gather(*[asyncio.to_thread(w.rt.fire,user,j["id"],"scheduled","2026-12-27T16:00:00Z",nominal_now="2026-12-27T16:00:01Z") for _ in range(12)])
        C("competing schedulers same command",len({r["mission_id"] for r in results}),1)
        C("count once",(await w.req("GET",S+"/"+j["id"]))["run_count"],1)
        await w.req("GET",S+"/"+j["id"],user=V,expected=404)
        await w.drain();C("one actual search",len(w.calls),1)
    elif i==64:
        start=(datetime.now(timezone.utc)+timedelta(seconds=1.5)).isoformat()
        j=await w.nominal(start,cap=1)
        svc=w.timer()
        await svc.start()
        try:await asyncio.sleep(3.5)
        finally:await svc.stop()
        v=await w.req("GET",S+"/"+j["id"])
        C("real APScheduler wake",v["run_count"],1)
        C("nominal identity preserved",list(w.repo.tenant_snapshot(T)["occurrences"])[0],identity(T,j["id"],"scheduled",start))
        await w.drain();C("actual scheduled work",len(w.calls),1)
    elif i==65:
        w.plan_variant="empty_reasoning"
        f,r=await w.report(single=True)
        await w.drain();v=await w.report_view(f,r)
        C("malformed native reasoning plan fails honestly",v["status"],"failed")
        C("no writer or review after failed analysis",v["children"]["node-2"]["state"],"unadmitted")
        C("no learned unproven analyst capability",await w.rt.observer.supports(T,"analyst","artifact:analysis"),False)
    else:raise ValueError(i)

old_extras=prior.extras
def main():
    # Reuse the actual PostgreSQL/NATS fixture and evidence exporter, not an alternate runner.
    with patch.object(prior,"PostgresWorld",ReportWorld),patch.object(prior,"extras",extras):
        return prior.main()
if __name__=="__main__":raise SystemExit(main())
