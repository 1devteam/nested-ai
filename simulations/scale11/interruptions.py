"""Actual independent process termination after admission commit or incurred provider receipt."""
from simulations.scale02 import scope
from simulations.scale04.interruptions import Existing
from simulations.scale08.run import USER,slot
from simulations.scale02.run import T,U
from .run import PortfolioWorld
from backend.core.execution.economic_cycle import EconomicCycle
from backend.core.execution.identity import fingerprint,identity
from backend.agents.tools.tool_registry import WebSearchTool
from unittest.mock import patch
import argparse,asyncio,json,os,signal
from pathlib import Path
async def child(a):
    w=PortfolioWorld(a.path,Existing(a.pgport,a.url),reopen=True);w.cycle_mode=True
    async def search(tool,query,max_results=5):return await w.search(tool,query,max_results)
    async def delayed_recovery():
        # Fault-injection child is deliberately stopped before automatic
        # delivery recovery; the real parent recovery is exercised after kill.
        return []
    delivery=await w.transport()
    with patch.object(WebSearchTool,"execute",search),patch.object(delivery,"recover",delayed_recovery):
        await w.boot(held=True)
        await boundary(w,a)
async def boundary(w,a):
    if a.boundary=="admission":
        evidence=await EconomicCycle(w.rt).fire(USER,a.job,slot(0),slot(0))
    else:
        d=await w.decision({"id":a.job})
        parent=d["members"][0]["command"]
        g=w.rt.life.claim(parent,T,"interrupted-worker")
        assert g is not None
        nodes=w.repo.tenant_snapshot(T)["plans"][parent]["nodes"]
        task=next(k for k,v in nodes.items() if not v["deps"])
        proposed=w.rt.workforce.proposal(parent,task)
        assert proposed
        grant=w.rt.grant(T,U,proposed,binding=identity("workforce-child",parent,task))
        key=w.rt.workforce.dispatch(parent,task,T,U,grant)
        assert key
        await w.rt.drain_one(key,T,"interrupted-worker",fault="after_provider")
        rid="fixture:"+fingerprint([T,key,"work"])
        assert w.provider.read(T,rid)
        assert not any(r["command"]==key for r in w.repo.tenant_snapshot(T)["receipts"].values())
        evidence={"parent":parent,"child":key,"provider_id":rid}
    (a.path/("interruption-"+a.boundary+".json")).write_text(json.dumps(evidence))
    os.kill(os.getpid(),signal.SIGKILL)
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--path",type=Path,required=True);p.add_argument("--job",required=True)
    p.add_argument("--pgport",type=int,required=True);p.add_argument("--url",required=True)
    p.add_argument("--boundary",choices=["admission","provider"],required=True)
    return asyncio.run(child(p.parse_args()))
if __name__=="__main__":main()
