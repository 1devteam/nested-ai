"""R11 qualification only. No application replacement or production evidence."""
from unittest.mock import patch
import asyncio
from simulations.a1r6.run import World, extras as prior
from simulations.scale04 import run as base
from simulations.scale02.run import T
from backend.ile_engine.ile import Relation
from backend.core.execution.identity import fingerprint

class QualificationWorld(World):
    async def causal(self):
        await self.boot()
        goal = "Find 5 roofers in Dallas. Do not contact anyone."
        async def mission(goal, token, expected):
            status, response = await self.query(goal, token)
            self.check(token + " admitted", status, 201)
            view = await self.terminal(response["id"])
            self.check(token + " terminal", view["status"], expected)
            snap, frame = await self.wait_observation(response["id"])
            return response, view, snap
        # Competence is category-specific, not evidence that this particular
        # request used previous learning. Use identical independent inventory.
        heldout = "Find 2 roofers in Austin. Do not contact anyone."
        self.check("cold capability not qualified", (await self.compare_qualification("roofing companies"))["mode"], "unqualified")
        a, av, _ = await mission(heldout, "cold", "completed")
        b, bv, snap = await mission(heldout, "warm", "completed")
        aa, bb = av["result"]["artifacts"][0], bv["result"]["artifacts"][0]
        self.check("held-out cold/warm identical records", aa["records"], bb["records"])
        self.check("cold/warm both model-free", (av["result"]["model_used"], bv["result"]["model_used"]), (False, False))
        self.check("two independent competence groups", len(snap.induction.find(Relation("capability:researcher",("produces","matches"),"category:roofing companies")).support.evidence_groups), 2)
        self.check("actual production utilization absent", len([o for o in snap.ledger.observations if o.kind=="utilization"]), 0)
        await mission("Find 2 plumbers in Dallas. Do not contact anyone.","unrelated","completed")
        _, _, before = await mission(goal,"shortage","failed")
        shortages=[o for o in before.ledger.active() if o.origin=="independent-fixture-source-shortfall"]
        self.check("one verified current source shortfall",len(shortages),1)
        cash=self.cash();count=self.count()
        status, response=await self.query(goal,"warm-shortage")
        self.check("retained evidence changes next admission",status,409)
        self.check("exact observed causal evidence",response["detail"]["observation"],shortages[0].identity)
        self.check("zero new command when held",self.count(),count)
        self.check("zero new cost when held",self.cash(),cash)
        await self.stop_api();await self.start_api();await self.no_model()
        status,_=await self.query(goal,"restart-shortage")
        self.check("restart retains causal hold",status,409)
        # Intervention uses existing trusted store in disposable simulation only.
        # No source, authority, request, model or code changes.
        await self.rt.observer.runtime(T).withdraw(shortages[0].identity)
        after=await self.ledger()
        self.check("historical row preserved",shortages[0] in after.ledger.observations,True)
        self.check("withdrawal preserved",shortages[0].identity in after.ledger.withdrawn,True)
        self.check("unrelated qualification survives",(await self.compare_qualification("plumbing companies"))["mode"],"qualified")
        self.check("valid competence survives",(await self.compare_qualification("roofing companies"))["mode"],"qualified")
        _,_,final=await mission(goal,"ablated-shortage","failed")
        self.check("ablation alone permits fresh attempt",self.count(),count+1)
        self.check("ablation costs another actual paper charge",self.cash(),cash-25)
        # Shortfall is a separately independently verified followup frame.
        # Wait for that actual producer, not just the terminal competence frame.
        for _ in range(150):
            final=await self.ledger()
            active=[o for o in final.ledger.active() if o.origin=="independent-fixture-source-shortfall"]
            if active:break
            await asyncio.sleep(.1)
        self.check("new independent evidence reestablishes hold",len(active),1)
        self.check("new evidence not resurrected old receipt",active[0].identity!=shortages[0].identity,True)
        status,response=await self.query(goal,"relearned-shortage")
        self.check("relearning changes actual decision",status,409)
        self.check("new exact causal dependency",response["detail"]["observation"],active[0].identity)
        self.record_result("causal-comparison",{"cold":aa,"warm":bb,"withdrawn":shortages[0].as_dict(),"relearned":active[0].as_dict(),"final_ledger":len(final.ledger.observations),"utilization_records":sum(o.kind=="utilization" for o in final.ledger.observations),"model_available":False})
        await self.no_model()

    async def pressure(self):
        from backend.ile_engine.ile import Observation
        from backend.ile_engine.sql_store import SQLAlchemyObservationStore
        await self.boot()
        status, response = await self.query("Find 2 roofers in Austin. Do not contact anyone.", "actual-training")
        self.check("actual training admitted",status,201)
        view=await self.terminal(response["id"])
        self.check("actual training completed",view["status"],"completed")
        await self.wait_observation(response["id"])
        url="/api/v1/meta-learning/qualification?capability=researcher&category=roofing%20companies"
        status,q=await self.observe_http("GET",url)
        self.check("actual qualification API baseline", (status,q["mode"]),(200,"qualified"))
        prior_cash=self.cash();prior_count=self.count()
        # Isolated synthetic density stress through trusted test-only store;
        # not observed customer/source knowledge and not available via public API.
        store=SQLAlchemyObservationStore(self.sessions,T)
        synthetic=tuple(Observation("pressure-"+str(i),"pressure-fixture","pressure-fixture","synthetic-density",
            "pressure-x"+str(i) if i%2==0 else "pressure-hub","edge",
            "pressure-hub" if i%2==0 else "pressure-x"+str(i),
            polarity="supports") for i in range(100))
        await store.append_frame(synthetic)
        pressure=await self.ledger()
        self.check("native induction truncation",pressure.induction.truncated,True)
        rel=Relation("capability:researcher",("produces","matches"),"category:roofing companies")
        self.check("actual learned relation remains in selected hypotheses",bool(pressure.induction.find(rel)),True)
        status,q=await self.observe_http("GET",url)
        self.check("actual API globally loses unrelated qualification",(status,q["mode"]),(200,"unqualified"))
        storage=self.rt.observer.learning_storage(T)
        self.check("storage readiness does not detect reasoning pressure",storage["status"],"ready")
        status,denial=await self.observe_http("POST","/api/v1/meta-learning/record-outcome",{"success":True})
        self.check("public self-reported evidence route is retired",(status,denial["detail"]),(503,"Operation outside selected canonical fixture composition"))
        self.check("denied self-report leaves committed ledger unchanged",(await self.ledger()).ledger.encode()==pressure.ledger.encode(),True)
        # Remove only synthetic rows, no edits to real receipt or competence.
        for r in synthetic[70:]:
            await store.withdraw(r.identity)
        recovered=await self.ledger()
        self.check("native induction recovers below density cap",recovered.induction.truncated,False)
        status,q=await self.observe_http("GET",url)
        self.check("unrelated actual competence recovered",(status,q["mode"]),(200,"qualified"))
        self.check("synthetic historical rows retained",sum(x.origin=="synthetic-density" for x in recovered.ledger.observations),100)
        self.check("no commercial mutation from pressure test",(self.cash(),self.count()),(prior_cash,prior_count))
        self.record_result("pressure",{"pressure_rows":len(pressure.ledger.observations),"pressure_hypotheses":len(pressure.induction.hypotheses),"storage":storage,"recovered_rows":len(recovered.ledger.observations),"withdrawals":len(recovered.ledger.withdrawn),"recovered_hypotheses":len(recovered.induction.hypotheses)})
        await self.no_model()

async def extras(w,i):
    if i not in (273,274):return await prior(w,i)
    try:await (w.causal() if i==273 else w.pressure())
    finally:await w.halt()

if __name__=="__main__":
    with patch.object(base,"PostgresWorld",QualificationWorld),patch.object(base,"extras",extras):
        raise SystemExit(base.main())
