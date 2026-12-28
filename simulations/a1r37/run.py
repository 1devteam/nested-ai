"""R37 native benchmark: fixed independent readback cycles, no new business effect."""
from simulations.scale02 import scope
import asyncio,json,time,collections
from unittest.mock import patch
from simulations.a1r36.run import Commercial
from simulations.scale04 import run as base
from simulations.scale02.run import T
from simulations.scale04.intelligence_evidence import checkpoint,verify_intervention
from backend.core.execution.paper_gateway import PaperGateway
from backend.core.execution.economic_cycle import EconomicCycle
from backend.core.execution.identity import fingerprint

class World(Commercial):
    async def fixed_passes(self):
        # Same independently settled fixture trajectory already exercised in R36.
        await self.milestone(False)
        await self.stop_api()
        # Stop concurrent loop, not the independent gateway or the native DB.
        # Use the real authenticated provider and the exact observer/lifecycle
        # methods that ordinary scheduler and broker recovery invoke.
        gateway=PaperGateway(f"http://127.0.0.1:{self.gateway_port}",self.client_creds,[T])
        self.repo.proof_reader=gateway
        self.rt.provider=gateway
        try:
            before=checkpoint(self,"idle-before",T)
            rows=[]
            for n in range(3):
                start=len(self.calls_of("gateway"));t=time.monotonic()
                await self.rt.drain(mode="scan")
                middle=len(self.calls_of("gateway"))
                await EconomicCycle(self.rt).reconcile_existing()
                calls=self.calls_of("gateway")[start:]
                counts=collections.Counter(x["method"] for x in calls)
                rows.append({"pass":n+1,"drain_rpcs":middle-start,
                  "reconciliation_rpcs":len(calls)-(middle-start),
                  "total":len(calls),"methods":dict(counts),"seconds":round(time.monotonic()-t,4)})
                self.check("no provider effect from completed maintenance",counts.get("issue",0),0)
            after=checkpoint(self,"idle-after",T)
            self.record_result("fixed-maintenance",{"passes":rows,"intervention":verify_intervention(before,after,[])})
            self.check("no duplicate paper expense or cash",after["cash_cents"],before["cash_cents"])
            self.check("no new canonical state from idle maintenance",after["digests"]["state"],before["digests"]["state"])
            self.check("no new learning rows from idle maintenance",after["digests"]["ledger"],before["digests"]["ledger"])
            # A fresh current business verification is never substituted with
            # a historical match. Count independent source reads anew twice.
            from backend.economy.treasury.experience import commercial_evidence
            state=self.repo.tenant_snapshot(T);contract=json.loads((self.path/"milestone.json").read_text())["selected"]
            current=[]
            for i in range(2):
                start=len(self.calls_of("gateway"))
                evidence=await asyncio.to_thread(commercial_evidence,state,gateway,T,contract)
                self.check("current business evidence valid "+str(i),evidence["status"],"settled")
                counts=collections.Counter(x["method"] for x in self.calls_of("gateway")[start:])
                self.check("current independent receipt read "+str(i),counts["read"]>0,True)
                self.check("current mutable payment read "+str(i),counts["payment"]>0,True)
                current.append({"methods":dict(counts),"total":sum(counts.values()),"received":evidence["received_cents"]})
            self.record_result("fresh-commercial-verification",current)
        finally:
            gateway.close()
            self.repo.proof_reader=self.provider
            self.rt.provider=self.provider
        await self.start_api()
        self.check("warm paper cash retained through app restart",self.cash(),53800)
        await self.no_model()

async def extras(w,i):
    try:
        if i==306:await w.fixed_passes()
        elif i==307:await w.milestone(True)
        else:raise ValueError(i)
    finally:await w.halt()

def main():
    with patch.object(base,"PostgresWorld",World),patch.object(base,"extras",extras):
        return base.main()
if __name__=="__main__":raise SystemExit(main())
