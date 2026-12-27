"""Typed analytical and engineering output via existing governed runtime."""
from simulations.a1pass3 import run as prior
from simulations.scale04 import run as base
from simulations.scale02.run import T,U,V
from backend.database.models import Tenant
from backend.database.session import SessionLocal
from unittest.mock import patch
from langchain_core.messages import AIMessage
from backend.agents.tools.tool_registry import PythonExecutorTool

class WorkWorld(prior.LearningWorld):
    def __init__(self,path,services,reopen=False):
        super().__init__(path,services,reopen)
        if not reopen and int(path.name[1:])>=157:self.delegate_work()
    def delegate_work(self,enabled=True):
        with SessionLocal() as db:
            org=db.get(Tenant,T);cfg=dict(org.settings["fixture_governance"])
            ops={"fixture_analysis","fixture_code_candidate"}
            cfg["operations"]=list(set(cfg["operations"])|ops if enabled else set(cfg["operations"])-ops)
            org.settings={**org.settings,"fixture_governance":cfg};db.commit()
    def factory(self):
        ex=super().factory();llm=ex.llm_service.get_llm.return_value;old=llm.ainvoke.side_effect
        async def model(messages):
            prompt=messages[-1].content
            if "Generate Python code for the following specification:" in prompt:
                code="import os\ndef add(a,b):\n    return a + b" if self.path.name=="H159" else "def add(a,b):\n    return a + b"
                return AIMessage(content=code)
            return await old(messages)
        llm.ainvoke.side_effect=model
        return ex
    async def analyze(self,data=None,**kw):
        return await self.req("POST","/api/v1/agents/execute",{"agent_type":"analyst","task":{"data":data or {"a":4,"b":8},"analysis_type":"descriptive"}},**kw)
    async def develop(self,spec="function add(a,b) = a + b",**kw):
        return await self.req("POST","/api/v1/agents/execute",{"agent_type":"developer","task":{"specification":spec,"task_type":"generate"}},**kw)

async def scenario(w,i):
    C=w.check
    await w.boot()
    if i==157:
        y=await w.analyze(token="analysis")
        C("native analysis fulfilled",y["success"],True)
        a=y["output"]["result"]["artifacts"][0]
        C("independent numeric summary",a["calculations"],{"mean":6.0,"min":4,"max":8,"count":2})
        C("receipt exists",bool(y["output"]["result"]["terminal_receipt"]),True)
        C("new work consumes same lifecycle",y["output"]["status"],"completed")
    elif i==158:
        with patch.object(PythonExecutorTool,"execute",side_effect=AssertionError("host execution forbidden")) as spy:
            y=await w.develop(token="code")
        C("candidate fulfilled",y["success"],True)
        a=y["output"]["result"]["artifacts"][0]
        C("static validation not host execution",a["host_code_executed"],False)
        C("arithmetic cases",[x["result"] for x in a["cases"]],[-1,0,3,17])
        C("no host execution",spy.call_count,0)
    elif i==159:
        with patch.object(PythonExecutorTool,"execute",side_effect=AssertionError("host execution forbidden")) as spy:
            y=await w.develop(token="malicious")
        C("unsafe generated source rejected",y["success"],False)
        C("no accepted artifact",y["output"]["result"],None)
        C("no host execution even for rejected source",spy.call_count,0)
    elif i==160:
        before=len(w.repo.tenant_snapshot(T)["commands"])
        await w.analyze({"nested":{"x":1}},token="bad-data",expected=422)
        await w.develop("import os",token="bad-code",expected=422)
        C("invalid demands never admitted",len(w.repo.tenant_snapshot(T)["commands"]),before)
    elif i==161:
        w.delegate_work(False);before=len(w.repo.tenant_snapshot(T)["commands"])
        await w.analyze(token="no-scope",expected=403)
        C("denied analytical work creates no root",len(w.repo.tenant_snapshot(T)["commands"]),before)
        w.delegate_work(True);y=await w.analyze(token="allowed")
        await w.req("GET","/api/v1/missions/"+y["output"]["id"],user=V,expected=404)
    elif i==162:
        y=await w.analyze(token="view")
        m=await w.req("GET","/api/v1/missions/"+y["output"]["id"])
        C("canonical mission projection reproduces receipt",m["result"]["terminal_receipt"],y["output"]["result"]["terminal_receipt"])
        C("canonical projection records actual artifact",m["result"]["artifacts"],y["output"]["result"]["artifacts"])
    else:raise ValueError(i)
async def extras(w,i):
    if i<=156:return await prior.extras(w,i)
    try:await scenario(w,i)
    finally:await w.halt()
def main():
    with patch.object(base,"PostgresWorld",WorkWorld),patch.object(base,"extras",extras):return base.main()
if __name__=="__main__":raise SystemExit(main())
