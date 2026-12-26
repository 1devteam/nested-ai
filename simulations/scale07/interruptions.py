"""Real process loss after commercial decision/settlement, before ILE writes."""
from simulations.scale02 import scope
import argparse,asyncio,json,os,signal,subprocess,sys,traceback
from pathlib import Path
from unittest.mock import patch
from backend.agents.tools.tool_registry import WebSearchTool
from backend.core.execution.identity import fingerprint
from backend.economy.treasury.commercial import CommercialSettlement
from simulations.scale02.run import T,U
from simulations.scale04.service import Services
from simulations.scale04.interruptions import Existing
from .run import EconomicWorld

async def child(a):
    w=EconomicWorld(a.path,Existing(a.pgport,a.url),reopen=True)
    # The canonical customer/settlement owner commits. The process dies before
    # its asynchronous learning consumer is called, not after it succeeds.
    settlement=CommercialSettlement(w.repo)
    assert settlement.accept(T,U,w.key(a.public),a.contract)
    if a.receipt:assert settlement.settle(T,U,a.contract,a.receipt)
    state,rb=w.readback()
    (a.path/"interruption.json").write_text(json.dumps({"boundary":a.boundary,"state_digest":fingerprint(state),"readback":rb},indent=2))
    os.kill(os.getpid(),signal.SIGKILL)

async def run(out,s):
    out.mkdir(parents=True,exist_ok=False);rows=[]
    for boundary in ("paid_before_learning","declined_before_learning"):
        path=out/boundary;w=EconomicWorld(path,s)
        async def search(tool,query,max_results=5):return await w.search(tool,query,max_results)
        with patch.object(WebSearchTool,"execute",search):
            a,b=await w.economic_offer("first",1000,train=True);await w.deal(b);await w.drain()
        v=await w.contract(a)
        paid=boundary=="paid_before_learning"
        digest=w.provider.accept(T,a.identity,w.key(v["run_id"]),v["report"]["binding"]["artifact_digest"],
                                 a.collectible_cents,status="ACCEPTED" if paid else "REJECTED")
        rid=w.provider.pay(T,a.identity,digest,a.collectible_cents) if paid else ""
        future,b=await w.economic_offer("future",1000)
        await w.close()
        proc=await asyncio.to_thread(subprocess.run,[sys.executable,"-m","simulations.scale07.interruptions","--child",
             "--path",str(path),"--boundary",boundary,"--public",v["run_id"],"--contract",a.identity,
             "--receipt",rid,"--pgport",str(s.pgport),"--url",s.url],capture_output=True,text=True)
        (path/"child.log").write_text(proc.stdout+proc.stderr)
        w=EconomicWorld(path,s,reopen=True);w.restart(100)
        error=None
        try:
            w.check("actual SIGKILL before ILE",proc.returncode,-9)
            w.check("no learning yet",(await w.compare(future))["selected"],"no_action")
            w.check("canonical decision durable",(await w.contract(a))["status"],"settled" if paid else "customer_declined")
            w.check("one canonical book result",w.cash(),50800 if paid else 49800)
            await (await w.transport()).recover()
            result=await w.compare(future);expected=future.identity if paid else "no_action"
            w.check("real scan recovery decision",result["selected"],expected)
            row=next(x for x in result["alternatives"] if x["id"]==future.identity)
            w.check("verified learned sample after recovery",len(row["experience"]["samples"]),1)
            w.check("no unresolved evidence",row["experience"]["unresolved"],[])
            before=w.cash()
            await (await w.transport()).recover()
            w.check("read-only durable re-observation",(await w.compare(future)),result)
            w.check("no double credit/expense",w.cash(),before)
        except Exception:error=traceback.format_exc();print(error,flush=True)
        state,rb=w.readback();await w.close();s.dump(w.database,path/"database-readback.sql")
        row={"boundary":boundary,"status":"FAIL" if error else "PASS","error":error,"checks":w.checks,"http":w.http,
             "state_digest":fingerprint(state),"readback":rb}
        (path/"receipt.json").write_text(json.dumps(row,indent=2));rows.append(row)
        print(boundary,row["status"],flush=True)
    (out/"summary.json").write_text(json.dumps(rows,indent=2));return int(any(x["status"]!="PASS" for x in rows))

def main():
    p=argparse.ArgumentParser();p.add_argument("--child",action="store_true");p.add_argument("--prune-services",action="store_true")
    for n in ("out","services","pgbin","pgshare","natsbin","library-path","path"):p.add_argument("--"+n,type=Path)
    for n in ("public","boundary","contract","receipt","url"):p.add_argument("--"+n)
    p.add_argument("--pgport",type=int);a=p.parse_args()
    if a.child:return asyncio.run(child(a))
    s=Services(a.services,a.pgbin,a.pgshare,a.natsbin,a.library_path)
    try:s.start();return asyncio.run(run(a.out,s))
    finally:
        s.close()
        if a.out.exists():s.preserve_logs(a.out/"service",a.prune_services)
if __name__=="__main__":raise SystemExit(main())
