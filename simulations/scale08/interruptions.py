"""Actual SIGKILL after atomic nominal economic admission or no-action commit."""
from simulations.scale02 import scope
import argparse,asyncio,json,os,signal,subprocess,sys,traceback
from pathlib import Path
from unittest.mock import patch
from backend.agents.tools.tool_registry import WebSearchTool
from backend.core.execution.identity import fingerprint
from backend.core.execution.economic_cycle import EconomicCycle
from simulations.scale02.run import T,U
from simulations.scale04.service import Services
from simulations.scale04.interruptions import Existing
from .run import CycleWorld,USER,slot,GOAL

async def child(a):
    w=CycleWorld(a.path,Existing(a.pgport,a.url),reopen=True);w.cycle_mode=True
    v=await EconomicCycle(w.rt).fire(USER,a.job,slot(0),slot(0))
    state,rb=w.readback()
    (a.path/"interruption.json").write_text(json.dumps({"boundary":a.boundary,"result":v,"state_digest":fingerprint(state),"readback":rb},indent=2))
    os.kill(os.getpid(),signal.SIGKILL)

async def run(out,s):
    out.mkdir(parents=True,exist_ok=False);rows=[]
    for boundary in ("economic_admission_commit","economic_no_action_commit"):
        path=out/boundary;w=CycleWorld(path,s)
        async def search(tool,query,max_results=5):return await w.search(tool,query,max_results)
        paid=boundary=="economic_admission_commit";a=None
        if paid:
            with patch.object(WebSearchTool,"execute",search):a,_=await w.economic_offer("first",1000,train=True)
        job=await w.econ_job(cap=1,total=400)
        w.seed(slot(0),*([(a,GOAL)] if paid else []))
        await w.close()
        proc=await asyncio.to_thread(subprocess.run,[sys.executable,"-m","simulations.scale08.interruptions","--child",
            "--path",str(path),"--boundary",boundary,"--job",job["id"],"--pgport",str(s.pgport),"--url",s.url],
            capture_output=True,text=True)
        (path/"child.log").write_text(proc.stdout+proc.stderr)
        w=CycleWorld(path,s,reopen=True);w.cycle_mode=True;w.restart(100);error=None
        try:
            w.check("actual SIGKILL",proc.returncode,-9)
            h=await w.history(job);w.check("exact durable nominal occurrence",len(h["occurrences"]),1)
            r=h["occurrences"][0]
            w.check("one reserve or zero effect",w.reserved(),400 if paid else 0)
            original=await EconomicCycle(w.rt).fire(USER,job["id"],slot(0),slot(0))
            w.check("lost response replay same occurrence",original["mission_id"],r["run_id"])
            await w.tick()
            w.check("cap prevents second decision",len((await w.history(job))["occurrences"]),1)
            if paid:
                with patch.object(WebSearchTool,"execute",search):await w.drain()
                await w.external_result(a);await w.tick()
                w.check("recovered scheduled work and payment",w.cash(),50800)
                w.check("verified independently settled report",(await w.history(job))["occurrences"][0]["status"],"settled")
            else:
                w.check("verified no action is not command",w.count(),0)
                w.check("zero costs",w.cash(),50000)
            before=w.cash();await w.tick();w.check("no duplicate charge or payment",w.cash(),before)
        except Exception:error=traceback.format_exc();print(error,flush=True)
        state,rb=w.readback();await w.close();s.dump(w.database,path/"database-readback.sql")
        r={"boundary":boundary,"status":"FAIL" if error else "PASS","error":error,"checks":w.checks,
           "http":w.http,"state_digest":fingerprint(state),"readback":rb}
        (path/"receipt.json").write_text(json.dumps(r,indent=2));rows.append(r);print(boundary,r["status"],flush=True)
    (out/"summary.json").write_text(json.dumps(rows,indent=2));return int(any(r["status"]!="PASS" for r in rows))

def main():
    p=argparse.ArgumentParser();p.add_argument("--child",action="store_true");p.add_argument("--prune-services",action="store_true")
    for n in ("out","services","pgbin","pgshare","natsbin","library-path","path"):p.add_argument("--"+n,type=Path)
    for n in ("job","boundary","url"):p.add_argument("--"+n)
    p.add_argument("--pgport",type=int);a=p.parse_args()
    if a.child:return asyncio.run(child(a))
    s=Services(a.services,a.pgbin,a.pgshare,a.natsbin,a.library_path)
    try:s.start();return asyncio.run(run(a.out,s))
    finally:
        s.close()
        if a.out.exists():s.preserve_logs(a.out/"service",a.prune_services)
if __name__=="__main__":raise SystemExit(main())
