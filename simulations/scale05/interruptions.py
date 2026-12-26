"""Actual process loss on newly connected specialist and scheduler boundaries."""
from simulations.scale02 import scope
import argparse,asyncio,json,os,signal,subprocess,sys,traceback
from pathlib import Path
from unittest.mock import patch
from backend.agents.tools.tool_registry import WebSearchTool
from backend.core.execution.identity import fingerprint,identity
from simulations.scale02.run import T,U,S
from simulations.scale04.service import Services
from simulations.scale04.interruptions import Existing
from .run import ReportWorld

async def child(a):
    w=ReportWorld(a.path,Existing(a.pgport,a.url),reopen=True)
    async def search(tool,query,max_results=5):return await w.search(tool,query,max_results)
    with patch.object(WebSearchTool,"execute",search):
        if a.boundary=="nominal_commit":
            await w.timer().tick_candidate("2026-12-27T16:00:00Z")
        else:await w.one(a.public,a.boundary)
    state,rb=w.readback()
    (a.path/"interruption.json").write_text(json.dumps({"boundary":a.boundary,"state_digest":fingerprint(state),"readback":rb},indent=2))
    os.kill(os.getpid(),signal.SIGKILL)

async def run(out,s):
    out.mkdir(parents=True,exist_ok=False);rows=[]
    for boundary in ("after_intent","after_provider","nominal_commit"):
        path=out/boundary;w=ReportWorld(path,s)
        async def search(tool,query,max_results=5):return await w.search(tool,query,max_results)
        if boundary=="nominal_commit":
            j=await w.nominal("2026-12-27T16:00:00Z",cap=2)
            public=""
        else:
            f,r=await w.report(single=True)
            parent=w.report_parent(r)
            assert w.rt.life.claim(parent,T,"worker")==1
            with patch.object(WebSearchTool,"execute",search):await w.child(parent,"node-0")
            proposal=w.rt.workforce.proposal(parent,"node-1");assert proposal
            key=w.rt.workforce.dispatch(parent,"node-1",T,U,w.rt.grant(T,U,proposal));assert key
            public=w.rt.public(key)
        await w.close()
        proc=await asyncio.to_thread(subprocess.run,[sys.executable,"-m","simulations.scale05.interruptions","--child",
            "--path",str(path),"--boundary",boundary,"--public",public,"--pgport",str(s.pgport),"--url",s.url],capture_output=True,text=True)
        (path/"child.log").write_text(proc.stdout+proc.stderr)
        w=ReportWorld(path,s,reopen=True);w.restart(100)
        error=None
        try:
            w.check("actual SIGKILL",proc.returncode,-9)
            if boundary=="nominal_commit":
                w.check("committed occurrence survived",(await w.req("GET",S+"/"+j["id"]))["run_count"],1)
                w.check("same slot not replayed",await w.timer().tick_candidate("2026-12-27T16:00:00Z"),[])
                due=await w.timer().tick_candidate("2026-12-27T16:01:00Z")
                w.check("next nominal slot survives restart",len(due),1)
                with patch.object(WebSearchTool,"execute",search):await w.drain()
                w.check("two scheduled effects only",len(w.calls),2)
            else:
                with patch.object(WebSearchTool,"execute",search):await w.drain()
                v=await w.report_view(f,r)
                if boundary=="after_provider":
                    w.check("known specialist receipt recovered",v["status"],"completed")
                    w.check("four independent receipts",len(w.repo.tenant_snapshot(T)["receipts"]),4)
                    w.check("no liability",w.reserved(),0)
                else:
                    w.check("unknown specialist held",v["children"]["node-1"]["state"],"reconciliation_required")
                    w.check("writer remains unadmitted",v["children"]["node-2"]["state"],"unadmitted")
                    w.check("no reviewed output",v["deliverable"],None)
                    w.check("reserve retained",w.reserved(),375)
                w.check("no repeated original research",len(w.calls),0)
        except Exception:error=traceback.format_exc();print(error,flush=True)
        state,rb=w.readback();await w.close();s.dump(w.database,path/"database-readback.sql")
        receipt={"boundary":boundary,"status":"FAIL" if error else "PASS","error":error,"checks":w.checks,"state_digest":fingerprint(state),"readback":rb}
        (path/"receipt.json").write_text(json.dumps(receipt,indent=2));rows.append(receipt)
        print(boundary,receipt["status"],flush=True)
    (out/"summary.json").write_text(json.dumps(rows,indent=2));return int(any(r["status"]!="PASS" for r in rows))

def main():
    p=argparse.ArgumentParser();p.add_argument("--child",action="store_true");p.add_argument("--prune-services",action="store_true")
    for n in ("out","services","pgbin","pgshare","natsbin","library-path","path"):p.add_argument("--"+n,type=Path)
    p.add_argument("--public");p.add_argument("--boundary");p.add_argument("--pgport",type=int);p.add_argument("--url")
    a=p.parse_args()
    if a.child:return asyncio.run(child(a))
    s=Services(a.services,a.pgbin,a.pgshare,a.natsbin,a.library_path)
    try:s.start();return asyncio.run(run(a.out,s))
    finally:
        s.close()
        if a.out.exists():s.preserve_logs(a.out/"service",a.prune_services)
if __name__=="__main__":raise SystemExit(main())
