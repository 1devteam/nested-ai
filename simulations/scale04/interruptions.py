"""Real PG worker-process death and broker-process loss/readback."""
from simulations.scale02 import scope
import argparse,asyncio,json,os,signal,subprocess,sys,traceback
from pathlib import Path
from unittest.mock import patch
from backend.agents.tools.tool_registry import WebSearchTool
from backend.core.execution.identity import fingerprint
from .service import Services
from .run import PostgresWorld,T,M

FAULTS=("after_claim","after_intent","after_provider","after_receipt")
class Existing:
    def __init__(self,pgport,url):self.pgport=pgport;self.url=url
    def postgres(self,db="postgres",role="tgse_owner"):return f"postgresql://{role}@127.0.0.1:{self.pgport}/{db}"

async def child(args):
    w=PostgresWorld(args.path,Existing(args.pgport,args.url),reopen=True)
    async def search(tool,query,max_results=5):return await w.search(tool,query,max_results)
    with patch.object(WebSearchTool,"execute",search):
        await w.one(args.public,args.boundary)
    state,readback=w.readback()
    (args.path/"interruption.json").write_text(json.dumps({"boundary":args.boundary,"state":state,"readback":readback},indent=2))
    os.kill(os.getpid(),signal.SIGKILL)

async def run(out,s):
    out.mkdir(parents=True,exist_ok=False);results=[]
    for boundary in FAULTS:
        path=out/boundary
        w=PostgresWorld(path,s)
        mission=await w.submit()
        await w.close()
        proc=await asyncio.to_thread(subprocess.run,[sys.executable,"-m","simulations.scale04.interruptions",
             "--child","--path",str(path),"--public",mission["id"],"--boundary",boundary,
             "--pgport",str(s.pgport),"--url",s.url],capture_output=True,text=True)
        (path/"child.log").write_text(proc.stdout+proc.stderr)
        w=PostgresWorld(path,s,reopen=True)
        w.restart(100)
        error=None
        try:
            w.check("actual SIGKILL",proc.returncode,-9)
            async def search(tool,query,max_results=5):return await w.search(tool,query,max_results)
            with patch.object(WebSearchTool,"execute",search):
                await w.drain()
            current=await w.req("GET",M+"/"+mission["id"])
            w.check("terminal status",current["status"],"paused" if boundary=="after_intent" else "completed")
            with __import__("sqlite3").connect(path/"provider.sqlite") as c:
                count=c.execute("SELECT count(*) FROM receipts").fetchone()[0]
            w.check("provider count",count,0 if boundary=="after_intent" else 1)
            w.check("paper balance",w.cash(),50000 if boundary=="after_intent" else 49975)
            w.check("reserved",w.reserved(),100 if boundary=="after_intent" else 0)
        except Exception:error=traceback.format_exc()
        state,rb=w.readback()
        await w.close();s.dump(w.database,path/"database-readback.sql")
        row={"boundary":boundary,"status":"FAIL" if error else "PASS","error":error,"checks":w.checks,"state_digest":fingerprint(state),"readback":rb}
        (path/"receipt.json").write_text(json.dumps(row,indent=2));results.append(row)
        print(boundary,row["status"],flush=True)
    # Actual broker process stopped/restarted with durable JetStream directory.
    path=out/"broker_restart";w=PostgresWorld(path,s);error=None
    try:
        a=await w.submit()
        d=await w.transport()
        await d.publish_pending(stop_after_broker=True)
        seq=d.observed[-1]["seq"]
        await d.bus.disconnect()
        s.stop_nats()
        w.check("broker process exited",s.natsprocess.poll() is not None,True)
        async def search(tool,query,max_results=5):return await w.search(tool,query,max_results)
        with patch.object(WebSearchTool,"execute",search):
            await d.recover()
            await w.completed(a["id"])
            s.start_nats()
            w.delivery=None;w.bus=None
            nd=await w.transport()
            await nd.publish_pending()
            w.check("broker persisted duplicate identity after restart",nd.observed[0]["seq"],seq)
            w.check("broker persisted dedup after restart",nd.observed[0]["duplicate"],True)
            await nd.consume()
            w.check("no repeated underlying work",len(w.calls),1)
            w.check("one charge",w.cash(),49975)
    except Exception:error=traceback.format_exc()
    state,rb=w.readback();await w.close();s.dump(w.database,path/"database-readback.sql")
    row={"boundary":"broker_restart","status":"FAIL" if error else "PASS","error":error,"checks":w.checks,"state_digest":fingerprint(state),"readback":rb}
    (path/"receipt.json").write_text(json.dumps(row,indent=2));results.append(row)
    print("broker_restart",row["status"],flush=True)
    (out/"summary.json").write_text(json.dumps(results,indent=2))
    return int(any(r["status"]!="PASS" for r in results))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--child",action="store_true")
    p.add_argument("--prune-services",action="store_true")
    for n in ("out","services","pgbin","pgshare","natsbin","library-path","path"):p.add_argument("--"+n,type=Path)
    p.add_argument("--public");p.add_argument("--boundary");p.add_argument("--pgport",type=int);p.add_argument("--url")
    a=p.parse_args()
    if a.child:return asyncio.run(child(a))
    s=Services(a.services,a.pgbin,a.pgshare,a.natsbin,a.library_path)
    try:s.start();return asyncio.run(run(a.out,s))
    finally:
        s.close()
        if a.out.exists(): s.preserve_logs(a.out/"service",a.prune_services)
if __name__=="__main__":raise SystemExit(main())
