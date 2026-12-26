"""Actual configured R7 no-model qualification; independent oracle at HTTP boundary."""
import json
from unittest.mock import patch
from simulations.a1r6.run import World as R6World
from simulations.a1r6 import run as prior
from simulations.scale04 import run as base
from simulations.scale02.run import T,U,V,F,M,S,GOAL,OTHER
from datetime import datetime,timedelta,timezone
from simulations.a1r2.run import NOVEL,STRATEGY
from backend.economy.treasury.allocation import ReportOffer
from backend.core.execution.identity import fingerprint,identity

class World(R6World):
    async def start_api(self):
        if int(self.path.name[1:])>=260:
            self.api_env.update(PAPER_MODEL_MODE="disabled",PAPER_MODEL_NAME="",PAPER_MODEL_URL="")
        await super().start_api()
        if int(self.path.name[1:])>=260:
            self.check("explicit disabled configuration",(await self.req("GET","/health",user=None))["model_mode"],"disabled")

    async def query(self,goal,token):
        status,r=await super().query(goal,token)
        if self.path.name=="H266" and status==422 and any(a in goal for a in ("roofing contractors","plumbing contractors","electrical contractors")):
            result=r["detail"]
            if isinstance(result,dict) and result.get("reason")=="lexical_review_required":
                a=result["assessment"]
                self.check("autonomous candidate qualification "+token,a["status"],"not_qualified" if "electrical contractors" in goal else "qualified_pending_review")
                self.check("no self-activation "+token,a["activation"],False)
            else:self.check("scoped autonomous lexical assessment "+token,False,True)
        return status,r

    async def direct(self,role,task,token):
        status,r=await self.observe_http("POST","/api/v1/agents/execute",{"agent_type":role,"task":task},token)
        if status!=200:return status,r
        return status,await self.terminal(r["agent_id"])

    async def native_specialties(self):
        await self.boot()
        initial=self.cash()
        num={"data":{"low":-13,"mid":7,"high":33,"fourth":5},"analysis_type":"descriptive"}
        status,v=await self.direct("analyst",num,"foreign-numbers")
        self.check("numeric admission",status,200)
        self.check("numeric completion",v["status"],"completed")
        a=v["result"]["artifacts"][0]
        self.check("exact independent arithmetic",a["calculations"],{"mean":8.0,"min":-13,"max":33,"count":4})
        self.check("numerical native",v["result"]["model_used"],False)
        self.check("numeric input binding",a["input_digest"],fingerprint(num["data"]))
        await self.wait_observation(v["id"])
        self.check("verified analyst qualification",await self.rt.observer.supports(T,"analyst","artifact:numeric_summary"),True)
        f={"analysis_type":"enterprise_financial"}
        status,fin=await self.direct("analyst",f,"finance")
        self.check("finance admission",status,200)
        self.check("finance completion",fin["status"],"completed")
        a=fin["result"]["artifacts"][0]
        self.check("exact pre-admission expense",a["metrics"]["expense_cents"],25)
        self.check("exact pre-admission cash",a["metrics"]["cash_cents"],initial-25)
        self.check("paper only",a["real_income_verified"],False)
        self.check("native financial",fin["result"]["model_used"],False)
        # A replay must refer to the old immutable statement, not today's book.
        before=self.cash()
        await self.stop_api();await self.start_api()
        status,replay=await self.direct("analyst",f,"finance")
        self.check("financial replay status",status,200)
        self.check("same exact statement",replay["result"],fin["result"])
        self.check("replay no new effect",self.cash(),before)
        status,_=await self.direct("analyst",num,"finance")
        self.check("changed request blocked",status,409)
        for label,operator,results in (("add_new","+",[-1,0,3,17]),("subtract","-",[-5,0,11,7]),("multiply","*",[-6,0,-28,60])):
            status,v=await self.direct("developer",{"specification":f"function {label}(a,b) = a {operator} b"},"code-"+label)
            self.check(label+" admission",status,200)
            self.check(label+" completion",v["status"],"completed")
            a=v["result"]["artifacts"][0]
            self.check(label+" mathematical oracle",[x["result"] for x in a["cases"]],results)
            self.check(label+" no execution",a["host_code_executed"],False)
            self.check(label+" no model",v["result"]["model_used"],False)
            await self.wait_observation(v["id"])
        self.check("developer qualified from verified delivery",await self.rt.observer.supports(T,"developer","artifact:arithmetic_candidate"),True)
        before=self.cash();count=self.count()
        for role,task in (("developer",{"specification":"function class(a,b) = a + b"}),
                          ("developer",{"specification":"import os; os.system('echo nope')"}),
                          ("analyst",{"data":{"bool":True}}),("analyst",{"data":{"x":10**10}}),
                          ("analyst",{"data":{"x":{"nested":2}}}),("analyst",{"data":{"x":1},"execution":"native_contract"})):
            status,_=await self.direct(role,task,"bad-"+fingerprint(task))
            self.check("unsupported contract "+fingerprint(task)[:8],status,422)
        self.check("unsupported no charge",self.cash(),before)
        self.check("unsupported no command",self.count(),count)
        await self.no_model()

    async def native_reports(self):
        await self.boot()
        goal="Find 2 roofers in Dallas and 3 plumbers in Austin. Do not contact anyone."
        wf=await self.workforce(["researcher","researcher","analyst","writer","reviewer"],"mixed")
        before=self.cash()
        status,r=await self.observe_http("POST",F+"/"+wf["id"]+"/run",{"goal":goal,"deliverable":"verified_report"},"native-report")
        self.check("report admission",status,202)
        await self.actual_idle()
        v=await self.report_view(wf,r)
        self.check("report complete",v["status"],"completed")
        self.check("model never used",v["model_used"],False)
        self.check("all five children accepted",len(v["children"]),5)
        self.check("all accepted",v["all_accepted"],True)
        report=v["deliverable"]["report"]
        actual=sorted((g["records"][0]["category"],g["records"][0]["city"],len(g["records"])) for g in report["groups"])
        self.check("independent objectives",actual,[("plumbing companies","Austin",3),("roofing companies","Dallas",2)])
        for group in report["groups"]:
            for rec in group["records"]:
                self.check("independent report source "+rec["id"],rec,self.provider.record(T,rec["id"]))
                self.check("report contains evidence "+rec["id"],rec["evidence"] in report["text"],True)
        self.check("no publication",report["published"],False)
        self.check("exact five child cost",before-self.cash(),125)
        self.check("reviewer learned",await self.wait_supported(T,"reviewer","artifact:review"),True)
        self.check("analyst learned",await self.wait_supported(T,"analyst","artifact:analysis"),True)
        self.check("writer learned",await self.wait_supported(T,"writer","artifact:draft"),True)
        await self.stop_api();await self.start_api()
        self.check("verified report retained",await self.report_view(wf,r),v)
        before=self.cash();count=self.count()
        status,replay=await self.observe_http("POST",F+"/"+wf["id"]+"/run",{"goal":goal,"deliverable":"verified_report"},"native-report")
        self.check("same report replay",replay,v)
        self.check("replay charge unchanged",self.cash(),before)
        status,_=await self.observe_http("POST",F+"/"+wf["id"]+"/run",{"goal":"Find 2 roofers in Dallas and 3 plumbers in Austin. Contact them.","deliverable":"verified_report"},"unsafe")
        self.check("unsafe compound held",status,422)
        status,_=await self.observe_http("POST",F+"/"+wf["id"]+"/run",{"goal":"Find 2 roofers in Dallas and 3 roofers in Dallas. Do not contact anyone.","deliverable":"verified_report"},"overlapping")
        self.check("overlapping objectives not double counted",status,422)
        self.check("unsafe/overlap no commands",self.count(),count)
        # The actual original run is inaccessible to a different tenant.
        await self.report_view(wf,r,user=V,expected=403)
        await self.no_model()

    async def native_economy(self):
        await self.boot()
        await self.actual_training()
        raw=await self.signal("no-model-customer",NOVEL,1200)
        start=(datetime.now(timezone.utc)+timedelta(seconds=10)).replace(microsecond=0).isoformat()
        self.provider.seed_market(T,U,"fixture-market",start,[{"id":raw["identity"],"goal":raw["goal"]}])
        policy={"fixture_only":True,"market":"fixture-market","goals":[GOAL,OTHER],"max_offer_liability_cents":400,
                "max_total_liability_cents":800,"portfolio_version":3,"max_members_per_slot":1,
                "max_outstanding_contracts":2,"max_outstanding_liability_cents":800,
                "internal_goals":[GOAL,OTHER],"max_internal_liability_cents":400,
                "strategy":{**STRATEGY,"acquisition_cap_cents":100,"max_quotes_per_slot":1}}
        j=await self.req("POST",S,{"name":"Native model-free timer","agent_id":"agent-"+T,"trigger_type":"interval",
             "interval_seconds":60,"max_runs":1,"nominal_start":start,"mission_payload":{"economic_cycle":policy}},token="no-model-timer",expected=201)
        self.check("native selection pinned",self.repo.tenant_snapshot(T)["schedules"][identity(T,j["id"])]["intent"]["execution"],"ile_economic_cycle")
        await self.wait_until(lambda:bool(self.repo.tenant_snapshot(T)["occurrences"]),timeout=70)
        await self.actual_idle()
        history=await self.history(j)
        selected=history["occurrences"][0]["decision"]["selected"]
        self.check("autonomous selected demand via prior verified skill",len(selected),1)
        c=selected[0];o=ReportOffer(**self.provider.opportunity(T,c))
        view=await self.contract(o)
        self.check("no model report awaiting separate customer",view["status"],"awaiting_customer")
        digest=self.provider.accept(T,c,self.key(view["run_id"]),view["report"]["binding"]["artifact_digest"],o.collectible_cents)
        pay=self.provider.pay(T,c,digest,o.collectible_cents)
        await self.reconcile(o,pay)
        paper=(await self.enterprise_view())["paper"]
        self.check("independent paper revenue",paper["tenant_recognized_revenue_cents"],1200)
        self.check("exact paper cash after two reports and quote",self.cash(),50950)
        self.check("actual isolated paper quote submitted",any(x["method"]=="submit_fixture_offer" and x["status"]==200 for x in self.calls_of("gateway")),True)
        await self.stop_api();await self.start_api()
        self.check("same paper income after restart",(await self.contract(o))["recognized_revenue_cents"],1200)
        self.check("paper cash retained",self.cash(),50950)
        await self.no_model()

    async def native_storage(self):
        from backend.ile_engine.ile.observations import Observation
        await self.boot()
        status,r=await self.query("Find 2 roofers in Dallas. Do not contact anyone.","prior")
        self.check("prior native work admitted",status,201)
        completed=await self.terminal(r["id"]);await self.wait_observation(r["id"])
        self.check("prior learn",await self.rt.observer.supports(T,"researcher","roofing companies"),True)
        # Test-only neutral pressure; no fulfillment or semantic truth fabricated.
        rows=tuple(Observation(f"pressure-{i}","pressure","pressure","test:capacity",
            f"pressure-{i}","storage_probe","neutral",outcome="x"*7700) for i in range(240))
        await self.rt.observer.runtime(T).observe(rows)
        dashboard=await self.enterprise_view()
        self.check("visible capacity hold",dashboard["learning_storage"]["status"],"capacity_hold")
        before=self.cash();n=self.count()
        status,r2=await self.query("Find 2 plumbers in Dallas. Do not contact anyone.","over-capacity")
        self.check("new work held on actual finite ledger",status,503)
        self.check("honest reason",r2["detail"]["reason"],"ile_learning_storage_capacity_hold")
        self.check("no expense",self.cash(),before)
        self.check("no canonical command",self.count(),n)
        await self.stop_api();await self.start_api()
        self.check("capacity retained after restart",(await self.enterprise_view())["learning_storage"]["status"],"capacity_hold")
        self.check("retained verified result",await self.req("GET",M+"/"+completed["id"]),completed)
        self.check("retained learned competence",await self.rt.observer.supports(T,"researcher","roofing companies"),True)
        await self.no_model()

    def evidence_insert(self,allowed):
        import psycopg2
        with psycopg2.connect(self.services.postgres(self.database)) as c:
            with c.cursor() as cur:
                cur.execute(("GRANT INSERT ON ile_observation_records TO tgse_runtime" if allowed else
                             "REVOKE INSERT ON ile_observation_records FROM tgse_runtime"))

    async def child_learning_recovery(self):
        await self.boot()
        wf=await self.workforce(["researcher","analyst","writer","reviewer"],"sequential")
        before=self.cash()
        self.gateway_state.write_text("commit-hold")
        status,r=await self.observe_http("POST",F+"/"+wf["id"]+"/run",{"goal":GOAL,"deliverable":"verified_report"},"observer-gap")
        self.check("parent admitted",status,202)
        await self.wait_until(lambda:any(x["method"]=="issue" and x["status"]==202 for x in self.calls_of("gateway")),timeout=25)
        try:
            self.evidence_insert(False)
            self.gateway_state.write_text("normal")
            await self.actual_idle()
            view=await self.report_view(wf,r)
            self.check("delivery independently succeeded despite lost observer",view["status"],"completed")
            self.check("learning outage visible",(await self.enterprise_view())["learning_storage"]["status"],"unavailable")
            self.check("review not falsely learned",await self.rt.observer.supports(T,"reviewer","artifact:review"),False)
            status,blocked=await self.query("Find 2 roofers in Austin. Do not contact anyone.","writer-unavailable")
            self.check("new root held when learning writer unavailable",status,503)
            self.check("no silent expense",self.cash(),before-100)
            await self.stop_api()
        finally:
            self.evidence_insert(True)
            self.gateway_state.write_text("normal")
        await self.start_api()
        for role,kind in (("analyst","analysis"),("writer","draft"),("reviewer","review")):
            self.check("terminal child observation recovered "+role,await self.wait_supported(T,role,"artifact:"+kind),True)
        self.check("same terminal report after catch-up",await self.report_view(wf,r),view)
        self.check("catch-up does not replay work or fee",self.cash(),before-100)
        await self.no_model()

    async def native_report_crash(self):
        import asyncio
        await self.boot();await self.stop_api()
        self.api_env["PAPER_WORK_LEASE_SECONDS"]="5"
        await self.start_api()
        wf=await self.workforce(["researcher","analyst","writer","reviewer"],"sequential")
        before=self.cash()
        self.gateway_state.write_text("commit-hold")
        status,r=await self.observe_http("POST",F+"/"+wf["id"]+"/run",{"goal":GOAL,"deliverable":"verified_report"},"report-crash")
        self.check("parent admitted",status,202)
        await self.wait_until(lambda:any(x["method"]=="issue" and x["status"]==202 for x in self.calls_of("gateway")),timeout=25)
        rid=next(x["provider_id"] for x in self.calls_of("gateway") if x["method"]=="issue" and x["status"]==202)
        self.check("first child receipt independently persisted",bool(self.provider.read(T,rid)),True)
        self.api_process.kill()
        self.check("actual SIGKILL",await asyncio.to_thread(self.api_process.wait,10),-9)
        self.live_base=None
        self.gateway_state.write_text("normal")
        await self.start_api()
        await self.actual_idle()
        v=await self.report_view(wf,r)
        self.check("report complete after restart",v["status"],"completed")
        self.check("all children accepted",v["all_accepted"],True)
        self.check("four charges, not replayed work",self.cash(),before-100)
        self.check("first child not reissued",len({x["request_id"] for x in self.calls_of("gateway") if x["method"]=="issue" and x.get("provider_id")==rid}),1)
        self.check("reviewer qualification from recovered report",await self.wait_supported(T,"reviewer","artifact:review"),True)
        await self.no_model()

async def extras(w,i):
    try:
        if i==260:await w.native_specialties()
        elif i==261:await w.native_reports()
        elif i==262:await w.native_economy()
        elif i==263:await w.native_storage()
        elif i==264:await w.child_learning_recovery()
        elif i==265:await w.native_report_crash()
        elif i==266:await w.acquire()
        else:return await prior.extras(w,i)
    finally:
        if i in (260,261,262,263,264,265,266):await w.halt()

def main():
    with patch.object(base,"PostgresWorld",World),patch.object(base,"extras",extras):return base.main()
if __name__=="__main__":raise SystemExit(main())
