"""Targeted new commercial and campaign boundaries; compare complete canonical states."""
from simulations.scale02 import scope
import argparse,asyncio,gzip,importlib.util,json,sys
from pathlib import Path
from unittest.mock import patch
from backend.agents.tools.tool_registry import WebSearchTool
from backend.core.execution.identity import fingerprint
from backend.core.execution.commercial_application import CommercialApplication
from backend.core.execution.campaign_application import CampaignApplication
from backend.core.execution.application import Application
from simulations.scale04.service import Services
from .run import EconomicWorld,extras
from backend.economy.treasury import experience

async def run(out,s,obs,baseline):
    reference={r["case"]:r["state_digest"] for r in json.loads((baseline/"summary.json").read_text())}
    rows=[]
    # Scope the observer to synchronous mutation owners. Enabling a thread
    # profiler around async awaits can lose the return of another coroutine's
    # active frame when the profiler is restored. No such unclosed segments
    # are accepted as a qualification.
    from backend.economy.treasury.commercial import CommercialSettlement
    from backend.core.execution.lifecycle import Lifecycle,Admission
    from backend.core.execution.saga import Saga
    def wrap(original,predicate=lambda *a,**k:True):
        def traced(*args,**kwargs):
            if not predicate(*args,**kwargs):return original(*args,**kwargs)
            prev=sys.getprofile()
            if prev==obs.observe:return original(*args,**kwargs)
            sys.setprofile(obs.observe)
            try:return original(*args,**kwargs)
            finally:sys.setprofile(prev)
        return traced
    def campaign_command(owner,key,*args,**kwargs):
        import json
        row=owner.repo.tenant_snapshot(json.loads(key)[0])["commands"].get(key)
        return bool(row and any(x.get("campaign_contract") or x.get("operation")=="fixture_remove_post"
                                for x in row["intent"]["effects"].values()))
    def campaign_admit(owner,tenant,principal,token,intent,*args,**kwargs):
        return any(x.get("campaign_contract") for x in intent["effects"].values())
    for i in (81,82,87):
        w=EconomicWorld(out/f'H{i:02}',s)
        async def search(tool,query,max_results=5):return await w.search(tool,query,max_results)
        with (patch.object(WebSearchTool,"execute",search),
              patch.object(experience,"commercial_evidence",wrap(experience.commercial_evidence)),
              patch.object(CommercialSettlement,"accept",wrap(CommercialSettlement.accept)),
              patch.object(CommercialSettlement,"settle",wrap(CommercialSettlement.settle)),
              patch.object(Admission,"submit",wrap(Admission.submit,campaign_admit)),
              patch.object(Lifecycle,"receipt",wrap(Lifecycle.receipt,campaign_command)),
              patch.object(Lifecycle,"reconcile",wrap(Lifecycle.reconcile,campaign_command)),
              patch.object(Lifecycle,"finish",wrap(Lifecycle.finish,campaign_command)),
              patch.object(Saga,"dispatch",wrap(Saga.dispatch))):
            await extras(w,i)
        state,rb=w.readback();sha=fingerprint(state)
        assert sha==reference[i],f"traced/untraced state diverged H{i}"
        await w.close();s.dump(w.database,w.path/"database-readback.sql")
        r={"case":i,"status":"PASS","checks":w.checks,"state_digest":sha,"readback":rb}
        (w.path/"receipt.json").write_text(json.dumps(r,indent=2));rows.append(r)
    return rows
def main():
    p=argparse.ArgumentParser()
    for n in ("out","services","pgbin","pgshare","natsbin","library-path","baseline","shadow"):p.add_argument("--"+n,type=Path,required=True)
    p.add_argument("--prune-services",action="store_true");a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=False);s=Services(a.services,a.pgbin,a.pgshare,a.natsbin,a.library_path)
    try:
        s.start();spec=importlib.util.spec_from_file_location("shadow012",a.shadow);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        with gzip.open(a.out/"call-trace.jsonl.gz","wt",encoding="utf-8") as trace:
            obs=m.Shadow(Path(__file__).resolve().parents[2],trace)
            rows=asyncio.run(run(a.out,s,obs,a.baseline))
        summary={"calls":obs.calls,"completed":obs.completed,"errors":obs.errors,"dropped":obs.dropped,"remaining_active":len(obs.active),
                 "omitted_identity":obs.lineage.omitted,"receipts":rows,"scope":"targeted synchronous verified commercial readback, acceptance and settlement"}
        (a.out/"summary.json").write_text(json.dumps(summary,indent=2));assert obs.calls==obs.completed and not any((obs.errors,obs.dropped,len(obs.active),obs.lineage.omitted))
    finally:s.close();s.preserve_logs(a.out/"service",a.prune_services)
if __name__=="__main__":main()
