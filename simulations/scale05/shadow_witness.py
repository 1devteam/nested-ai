"""Trace actual new role and scheduler histories; compare untraced canonical states."""
from simulations.scale02 import scope
import argparse,asyncio,gzip,importlib.util,json,sys
from pathlib import Path
from unittest.mock import patch
from backend.agents.tools.tool_registry import WebSearchTool
from backend.core.execution.identity import fingerprint
from simulations.scale04.service import Services
from simulations.scale02.run import scenario
from .run import ReportWorld,extras

async def run(out,services,observer,baseline):
    reference={r["case"]:r["state_digest"] for r in json.loads((baseline/"summary.json").read_text())}
    results=[]
    for i in (3,52,61):
        w=ReportWorld(out/f"H{i:02d}",services)
        async def search(tool,query,max_results=5):return await w.search(tool,query,max_results)
        with patch.object(WebSearchTool,"execute",search):
            sys.setprofile(observer.observe)
            try:await (scenario(w,i) if i<=44 else extras(w,i))
            finally:sys.setprofile(None)
        state,rb=w.readback();sha=fingerprint(state)
        assert reference[i]==sha
        await w.close();services.dump(w.database,w.path/"database-readback.sql")
        r={"case":i,"status":"PASS","checks":w.checks,"state_digest":sha,"readback":rb}
        (w.path/"receipt.json").write_text(json.dumps(r,indent=2));results.append(r)
    return results

def main():
    p=argparse.ArgumentParser()
    for n in ("out","services","pgbin","pgshare","natsbin","library-path","baseline","shadow"):p.add_argument("--"+n,type=Path,required=True)
    p.add_argument("--prune-services",action="store_true");a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=False);s=Services(a.services,a.pgbin,a.pgshare,a.natsbin,a.library_path)
    try:
        s.start()
        spec=importlib.util.spec_from_file_location("shadow012",a.shadow);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        with gzip.open(a.out/"call-trace.jsonl.gz","wt",encoding="utf-8") as trace:
            obs=m.Shadow(Path(__file__).resolve().parents[2],trace)
            rows=asyncio.run(run(a.out,s,obs,a.baseline))
        summary={"calls":obs.calls,"completed":obs.completed,"errors":obs.errors,"dropped":obs.dropped,
                 "remaining_active":len(obs.active),"omitted_identity":obs.lineage.omitted,"receipts":rows}
        (a.out/"summary.json").write_text(json.dumps(summary,indent=2));assert obs.calls==obs.completed and not any((obs.errors,obs.dropped,len(obs.active),obs.lineage.omitted))
    finally:s.close();s.preserve_logs(a.out/"service",a.prune_services)
if __name__=="__main__":main()
