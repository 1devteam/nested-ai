"""Actual process loss at commercial settlement and fixture campaign boundaries."""
from simulations.scale02 import scope
import argparse,asyncio,json,os,signal,subprocess,sys,traceback
from pathlib import Path
from unittest.mock import patch
from backend.agents.tools.tool_registry import WebSearchTool
from backend.core.execution.identity import fingerprint
from backend.core.execution.commercial_application import CommercialApplication
from simulations.scale02.run import T,U
from simulations.scale04.service import Services
from simulations.scale04.interruptions import Existing
from .run import CommercialWorld,C

async def child(a):
    w=CommercialWorld(a.path,Existing(a.pgport,a.url),reopen=True)
    async def search(tool,query,max_results=5):return await w.search(tool,query,max_results)
    with patch.object(WebSearchTool,"execute",search):
        if a.boundary=="payment_commit":
            await CommercialApplication(w.rt).reconcile({"tenant_id":T,"user_id":U},a.contract,a.receipt)
        else:await w.one(a.public,"after_intent" if a.boundary=="publish_intent" else "after_provider")
    state,rb=w.readback()
    (a.path/"interruption.json").write_text(json.dumps({"boundary":a.boundary,"state_digest":fingerprint(state),"readback":rb},indent=2))
    os.kill(os.getpid(),signal.SIGKILL)

async def run(out,s):
    out.mkdir(parents=True,exist_ok=False);rows=[]
    for boundary in ("payment_commit","publish_intent","publish_receipt","removal_receipt"):
        path=out/boundary;w=CommercialWorld(path,s)
        async def search(tool,query,max_results=5):return await w.search(tool,query,max_results)
        contract=receipt=public=""
        with patch.object(WebSearchTool,"execute",search):
            if boundary=="payment_commit":
                o,body=await w.offer();await w.deal(body);await w.drain()
                v=await w.contract(o);a=w.accept_external(o,v);await w.reconcile(o)
                contract=o.identity;receipt=w.provider.pay(T,contract,a,o.collectible_cents);old=w.cash()
            else:
                c=await w.draft();p=await w.publish(c,c["draft"]["binding"]["artifact_digest"])
                public=p["publication_command"]
                if boundary=="removal_receipt":
                    await w.rt.drain_one(w.key(public),T,"worker",fault="after_provider")
                    await w.req("POST",C+"/"+c["id"]+"/cancel")
                    w.restart(10);await w.drain()
                    undo=await w.req("POST",C+"/"+c["id"]+"/compensate",{"fixture_only":True})
                    public=undo["compensation_command"]
        await w.close()
        proc=await asyncio.to_thread(subprocess.run,[sys.executable,"-m","simulations.scale06.interruptions","--child",
             "--path",str(path),"--boundary",boundary,"--public",public,"--contract",contract,"--receipt",receipt,
             "--pgport",str(s.pgport),"--url",s.url],capture_output=True,text=True)
        (path/"child.log").write_text(proc.stdout+proc.stderr)
        w=CommercialWorld(path,s,reopen=True);w.restart(100);error=None
        try:
            w.check("actual SIGKILL",proc.returncode,-9)
            if boundary=="payment_commit":
                v=await w.contract(o)
                w.check("payment durable before response",v["status"],"settled")
                await w.reconcile(o,receipt)
                w.check("exactly one credit",w.cash(),old+1000)
                w.check("one settlement receipt",len(w.repo.tenant_snapshot(T)["payment_receipts"]),1)
                w.check("payment evidence replay safe",await w.rt.observer.supports(T,"reviewer","commercial:report"),True)
            else:
                with patch.object(WebSearchTool,"execute",search):await w.drain()
                v=await w.campaign_view(c)
                if boundary=="publish_intent":
                    w.check("unknown post held",v["status"],"fixture_reconciliation_required")
                    w.check("no invented fixture post",v["fixture_posts_published"],0)
                    w.check("liability retained",w.reserved(),100)
                elif boundary=="publish_receipt":
                    w.check("recover known fixture post",v["status"],"fixture_published")
                    w.check("fixture count",v["fixture_posts_published"],1)
                    w.check("once charged",w.cash(),49850)
                else:
                    w.check("recover known tombstone",v["status"],"fixture_removed")
                    w.check("no outstanding reserve",w.reserved(),0)
                    w.check("no refunded work",w.cash(),49850)
                w.check("no external posts",v["posts_published"],0)
        except Exception:error=traceback.format_exc();print(error,flush=True)
        state,rb=w.readback();await w.close();s.dump(w.database,path/"database-readback.sql")
        row={"boundary":boundary,"status":"FAIL" if error else "PASS","error":error,"checks":w.checks,"state_digest":fingerprint(state),"readback":rb}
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
