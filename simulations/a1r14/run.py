"""Native paper service abstraction: actual paid examples -> held-out proof -> decision."""

from simulations.scale02 import scope  # establish disposable auth configuration before host imports
import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import urlencode

from backend.core.execution.identity import fingerprint
from backend.economy.treasury.allocation import opportunity_terms
from backend.economy.treasury.experience import service_scope_category
from backend.ile_engine.ile import Relation
from simulations.a1r13.run import World as PriorWorld
from simulations.a1r2.run import NOVEL, STRATEGY
from simulations.scale02.run import T, U, V, S, F, GOAL, OTHER
from simulations.scale04 import run as base
from simulations.scale04.intelligence_evidence import checkpoint, verify_intervention
from simulations.scale06.run import R

LABEL = "field-brief"
PREDICATE = "class:" + LABEL
PATH = ("reviewed_artifact", "covers_service_scope")
SCOPE = service_scope_category((("plumbing companies", "Austin", 3),))
REQUIREMENT = {"path": [PREDICATE], "category": SCOPE}
PREMIUM = "new-scope-classified-proof"
STANDARD = "new-scope-ordinary"
UNKNOWN = "new-scope-unknown-class"


class World(PriorWorld):
    async def run_slot(self, offers, label, goal=OTHER):
        slot = (
            (datetime.now(timezone.utc) + timedelta(seconds=8)).replace(microsecond=0).isoformat()
        )
        self.provider.seed_market(
            T, U, "fixture-market", slot, [{"id": o.identity, "goal": goal} for o in offers]
        )
        policy = {
            "fixture_only": True,
            "market": "fixture-market",
            "goals": [goal],
            "max_offer_liability_cents": 400,
            "max_total_liability_cents": 400,
            "portfolio_version": 3,
            "max_members_per_slot": 1,
            "max_outstanding_contracts": 2,
            "max_outstanding_liability_cents": 400,
            "internal_goals": [goal],
            "max_internal_liability_cents": 400,
            "strategy": STRATEGY,
        }
        count = len(self.repo.tenant_snapshot(T)["occurrences"])
        job = await self.req(
            "POST",
            S,
            {
                "name": "Service abstraction " + label,
                "agent_id": "agent-" + T,
                "trigger_type": "interval",
                "interval_seconds": 60,
                "max_runs": 1,
                "nominal_start": slot,
                "mission_payload": {"economic_cycle": policy},
            },
            token=label,
            expected=201,
        )
        await self.wait_until(
            lambda: len(self.repo.tenant_snapshot(T)["occurrences"]) > count, timeout=70
        )
        await self.actual_idle()
        history = await self.history(job)
        self.record_result(
            "nominal-" + label,
            {
                "policy": history["policy"],
                "source": self.provider.market_slot(T, "fixture-market", slot),
            },
        )
        return history["occurrences"][0]["decision"]

    async def make_offer(self, label, goal, amount, classification=None, requirement=None):
        offer, _ = await self.offer(identity_=label, amount=amount, train=False, seed=False)
        return replace(
            offer,
            goal_digest=fingerprint(goal),
            service_classification=classification,
            required_proof=requirement,
        )

    async def read_class(self):
        relation = Relation("capability:reviewer", (PREDICATE,), "category:" + SCOPE)
        runtime=self.rt.observer.runtime(T)
        snap = await runtime.current(focus=relation)
        # This historical witness also counts all archived labels. Read them
        # explicitly; the actual conclusion stays the physically scoped query.
        archived=(await runtime.current()).ledger
        return replace(snap,ledger=archived), relation, snap.induction.find(relation)

    async def await_class_count(self, n):
        for _ in range(300):
            snap, _, _ = await self.read_class()
            labels = [
                o
                for o in snap.ledger.observations
                if o.origin == "independent-fixture-customer-classification"
            ]
            if len(labels) >= n:
                return sorted(labels, key=lambda o: o.identity)
            await asyncio.sleep(0.1)
        raise AssertionError("actual classification observation missing")

    async def classified(self, label, goal, amount, classification=LABEL):
        offer = await self.make_offer(label, goal, amount, classification)
        self.provider.offers([offer])
        d = await self.run_slot([offer], label, goal)
        self.check("actual independent training selection " + label, d["selected"], [label])
        key = await self.settle_offer(offer)
        self.record_result(
            "settled-" + label,
            {
                "terms": self.provider.opportunity(T, label),
                "acceptance": self.provider.acceptance(T, label),
                "key": key,
            },
        )
        return key

    async def heldout(self):
        wf = await self.workforce(["researcher", "analyst", "writer", "reviewer"], "sequential")
        status, r = await self.observe_http(
            "POST",
            F + "/" + wf["id"] + "/run",
            {"goal": OTHER, "deliverable": "verified_report"},
            "unclassified-heldout",
        )
        self.check("actual held-out technical report admitted", status, 202)
        await self.actual_idle()
        view = await self.report_view(wf, r)
        self.check(
            "held-out report actually accepted by technical observer", view["status"], "completed"
        )
        self.check("held-out report not customer contract", view["model_used"], False)
        self.record_result("heldout-report", view)
        rel = Relation("capability:reviewer", PATH, "category:" + SCOPE)
        for _ in range(300):
            snap = await self.rt.observer.runtime(T).current(focus=rel)
            if snap.induction.find(rel):
                return snap.induction.find(rel)
            await asyncio.sleep(0.1)
        raise AssertionError("held-out scope path unavailable")

    async def milestone(self, ablate):
        await self.boot()
        await self.actual_training()
        # Holdout concrete path arrives before any customer classification.
        concrete = await self.heldout()
        snap, relation, h = await self.read_class()
        self.check("no class rule before independent training", h is None, True)
        self.check("unclassified concrete path already known", concrete.depth, 1)
        self.check(
            "no direct label in memory before training",
            any(o.relationship == PREDICATE for o in snap.ledger.observations),
            False,
        )
        await self.classified("example-roofing", GOAL, 1200)
        first = (await self.await_class_count(1))[0]
        snap, _, h = await self.read_class()
        self.check("one independently settled example not enough", h is None, True)
        await self.classified("example-hvac", NOVEL, 1300)
        labels = await self.await_class_count(2)
        snap, relation, h = await self.read_class()
        self.check(
            "learned rule distinct endpoint scope examples", len({o.object for o in labels}), 2
        )
        self.check(
            "different independently verified review groups",
            len({o.evidence_group for o in labels}),
            2,
        )
        self.check("actual held-out abstract relation derived", h is not None and h.depth > 0, True)
        self.check(
            "no direct held-out classification",
            any(
                o.relationship == PREDICATE and o.object == relation.object
                for o in snap.ledger.observations
            ),
            False,
        )
        rule = next(
            x
            for x in snap.induction.rules
            if x.source_path == PATH and x.result_predicate == PREDICATE
        )
        self.check(
            "both independently supplied labels necessary for rule",
            all(o.identity in rule.dependencies for o in labels),
            True,
        )
        self.check(
            "derived heldout proof includes concrete and training lineage",
            set(concrete.dependencies + rule.dependencies) <= set(h.dependencies),
            True,
        )
        query = "/api/v1/meta-learning/relationship?" + urlencode(
            {"subject": relation.subject, "path": relation.path, "object": relation.object},
            doseq=True,
        )
        status, proof = await self.observe_http("GET", query)
        self.check(
            "actual authenticated abstract reasoning", (status, proof["status"]), (200, "supported")
        )
        self.check("API proof equals native lineage", proof["dependencies"], list(h.dependencies))
        self.record_result(
            "learned-rule",
            {
                "rule": {
                    "path": list(rule.source_path),
                    "result": rule.result_predicate,
                    "dependencies": list(rule.dependencies),
                },
                "proof": proof,
                "training_labels": [o.as_dict() for o in labels],
                "holdout_path": list(concrete.dependencies),
            },
        )
        await self.stop_api()
        await self.start_api()
        status, retained = await self.observe_http("GET", query)
        self.check(
            "actual abstract proof retained through restart",
            (status, retained["dependencies"]),
            (200, proof["dependencies"]),
        )
        q = await self.rt.observer.qualification(
            T, "reviewer", "artifact:review", required_proof=REQUIREMENT
        )
        self.check("existing qualification consumes learned label", q["mode"], "qualified")
        self.check("same matched training expense and income", self.cash(), 52100)
        before = checkpoint(self, "before", T)
        if ablate:
            await self.rt.observer.runtime(T).withdraw(first.identity)
            status, removed = await self.observe_http("GET", query)
            self.check(
                "one exact label withdrawal removes abstract proof",
                (status, removed["status"]),
                (200, "unsupported"),
            )
            self.check(
                "prior qualification no longer valid", self.repo.verify_qualification(T, q), False
            )
            self.check(
                "base skill remains qualified",
                await self.rt.observer.supports(T, "reviewer", "artifact:review"),
                True,
            )
            cold = await self.rt.observer.runtime(T).current(
                focus=Relation(relation.subject, PATH, relation.object)
            )
            self.check(
                "concrete held-out path remains",
                cold.induction.find(Relation(relation.subject, PATH, relation.object)) is not None,
                True,
            )
        after = checkpoint(self, "after", T)
        self.record_result(
            "intervention", verify_intervention(before, after, [first.identity] if ablate else [])
        )
        premium = await self.make_offer(PREMIUM, OTHER, 1800, requirement=REQUIREMENT)
        ordinary = await self.make_offer(STANDARD, OTHER, 1000)
        unknown = await self.make_offer(
            UNKNOWN, OTHER, 2200, requirement={"path": ["class:not-learned"], "category": SCOPE}
        )
        self.provider.offers([premium, ordinary, unknown])
        comparison = await self.compare(premium, ordinary, unknown)
        selected = STANDARD if ablate else PREMIUM
        self.check("actual proposed choice uses abstraction", comparison["selected"], selected)
        a = next(x for x in comparison["alternatives"] if x["id"] == PREMIUM)
        self.check(
            "actual proof mode",
            a["qualification"]["mode"],
            "unqualified" if ablate else "qualified",
        )
        a = next(x for x in comparison["alternatives"] if x["id"] == UNKNOWN)
        self.check("unknown class not invented", a["eligible"], False)
        cross = await self.observe_http(
            "POST", R + "/offers/compare", {"offer_ids": [premium.identity]}, user=V
        )
        self.check("foreign principal cannot consume learned proof", cross[0], 403)
        outcome = await self.run_slot([premium, ordinary, unknown], "heldout-actual")
        self.check("actual autonomous decision affected", outcome["selected"], [selected])
        selected_offer = ordinary if ablate else premium
        key = await self.settle_offer(selected_offer)
        binding = self.repo.tenant_snapshot(T)["commands"][key]["intent"]["metadata"][
            "qualification"
        ]
        self.check(
            "matched paper cash from actual settlement",
            self.cash(),
            52100 + selected_offer.collectible_cents - 100,
        )
        if not ablate:
            snap, uses = await self.await_use(4)
            uses = [
                o
                for o in uses
                if o.relationship == relation.predicate and o.subject == relation.subject
            ]
            self.check("actual transferred proof successful use exactly once", len(uses), 1)
            self.check(
                "required-use bound to committed abstract proof",
                list(uses[0].dependencies),
                sorted(binding["required_proof"]["dependencies"]),
            )
            self.record_result("actual-abstract-use", uses[0].as_dict())
        else:
            self.check("no claimed absent abstract proof", "required_proof" in binding, False)
            snap, _, h = await self.read_class()
            self.check("unclassified ordinary settlement not a fabricated label", h is None, True)
        checkpoint(self, "matched-outcome", T)
        self.record_result(
            "milestone",
            {
                "ablation": ablate,
                "initial_use": first.as_dict(),
                "prior_binding": q,
                "proposal": comparison,
                "decision": outcome,
                "committed_qualification": binding,
                "selected": selected,
                "cash": self.cash(),
                "terms": [opportunity_terms(o) for o in (premium, ordinary, unknown)],
            },
        )
        if ablate:
            await self.classified("replacement-roofing", GOAL, 1200)
            new_labels = await self.await_class_count(3)
            snap, _, h = await self.read_class()
            self.check(
                "new independent example reacquires abstract rule",
                h is not None and h.depth > 0,
                True,
            )
            self.check(
                "withdrawn label not in new proof", first.identity not in h.dependencies, True
            )
            self.check(
                "corrected label stays withdrawn", first.identity in snap.ledger.withdrawn, True
            )
            self.check(
                "heldout still no direct customer classification",
                any(o.object == relation.object for o in new_labels),
                False,
            )
            again = await self.compare(premium, ordinary, unknown)
            self.check("same premium eligible after fresh experience", again["selected"], PREMIUM)
            later = await self.run_slot([premium, unknown], "relearned-actual")
            self.check(
                "autonomous recovered premium actually selected", later["selected"], [PREMIUM]
            )
            key = await self.settle_offer(premium)
            binding = self.repo.tenant_snapshot(T)["commands"][key]["intent"]["metadata"][
                "qualification"
            ]
            self.check(
                "recovered proof excludes withdrawn label",
                first.identity not in binding["required_proof"]["dependencies"],
                True,
            )
            snap, uses = await self.await_use(5)
            use = [
                o
                for o in uses
                if o.relationship == relation.predicate and o.subject == relation.subject
            ]
            self.check("actual recovered abstract use recorded", len(use), 1)
            self.check(
                "actual recovered use binds exact proof",
                list(use[0].dependencies),
                sorted(binding["required_proof"]["dependencies"]),
            )
            self.check("recovered paper cash", self.cash(), 55800)
            checkpoint(self, "relearned-outcome", T)
            self.record_result(
                "relearned-actual",
                {
                    "decision": later,
                    "binding": binding,
                    "use": use[0].as_dict(),
                    "cash": self.cash(),
                },
            )
        await self.no_model()

    async def conflict_and_refusal(self):
        """Actual independent response changes rule ambiguity, not technical competence."""
        snap, relation, h = await self.read_class()
        self.check("warm abstract proof retained before new classification", h is not None, True)
        req = {"path": list(relation.path), "category": SCOPE}
        before = await self.rt.observer.qualification(
            T, "reviewer", "artifact:review", required_proof=req
        )
        refusal = await self.make_offer(
            "classified-but-refused", GOAL, 1100, classification="refused-type"
        )
        self.provider.offers([refusal])
        out = await self.run_slot([refusal], "classified-but-refused", GOAL)
        self.check("classified offer actually selected", out["selected"], [refusal.identity])
        v = await self.contract(refusal)
        self.provider.accept(
            T,
            refusal.identity,
            self.key(v["run_id"]),
            v["report"]["binding"]["artifact_digest"],
            refusal.collectible_cents,
            status="REJECTED",
        )
        result = await self.reconcile(refusal)
        self.check("actual independent refusal", result["status"], "customer_declined")
        snap, _, h = await self.read_class()
        self.check(
            "unpaid refused classification does not teach",
            any(o.relationship == "class:refused-type" for o in snap.ledger.observations),
            False,
        )
        self.check("actual refusal leaves existing abstract proof", h is not None, True)
        conflict = await self.make_offer(
            "competing-client-classification", NOVEL, 1400, classification="other-field-type"
        )
        self.provider.offers([conflict])
        out = await self.run_slot([conflict], "competing-client-classification", NOVEL)
        self.check("real competing classified offer executed", out["selected"], [conflict.identity])
        v = await self.contract(conflict)
        acceptance = self.provider.accept(
            T,
            conflict.identity,
            self.key(v["run_id"]),
            v["report"]["binding"]["artifact_digest"],
            conflict.collectible_cents,
        )
        unpaid = await self.reconcile(conflict)
        self.check("customer acceptance alone not settled", unpaid["status"], "accepted_unpaid")
        snap, _, h = await self.read_class()
        self.check(
            "unpaid competing classification not learned",
            any(o.relationship == "class:other-field-type" for o in snap.ledger.observations),
            False,
        )
        self.check("old rule still current while payment incomplete", h is not None, True)
        payment = self.provider.pay(T, conflict.identity, acceptance, conflict.collectible_cents)
        await self.reconcile(conflict, payment)
        labels = await self.await_class_count(3)
        wrong = next(x for x in labels if x.relationship == "class:other-field-type")
        snap, _, h = await self.read_class()
        self.check(
            "actual conflicting distinct classification suspends inferred rule", h is None, True
        )
        self.check(
            "actual previous qualification now invalid",
            self.repo.verify_qualification(T, before),
            False,
        )
        self.check(
            "technical ability remains",
            await self.rt.observer.supports(T, "reviewer", "artifact:review"),
            True,
        )
        self.check(
            "no actual direct held-out label invented",
            not any(x.object == relation.object for x in labels),
            True,
        )
        before_correction = checkpoint(self, "conflict-before", T)
        await self.rt.observer.runtime(T).withdraw(wrong.identity)
        after_correction = checkpoint(self, "conflict-after", T)
        self.record_result(
            "conflict-intervention",
            verify_intervention(before_correction, after_correction, [wrong.identity]),
        )
        snap, _, h = await self.read_class()
        self.check(
            "correcting independent conflicting label restores inferred rule", h is not None, True
        )
        self.check("historical paid income unchanged by knowledge correction", self.cash(), 55000)
        self.record_result(
            "conflict-correction",
            {
                "wrong": wrong.as_dict(),
                "recovered_dependencies": list(h.dependencies),
                "cash": self.cash(),
                "refusal": result,
                "unpaid": unpaid,
            },
        )
        await self.stop_api()
        await self.start_api()
        snap, _, h = await self.read_class()
        self.check(
            "corrected rule retained after actual restart",
            h is not None and wrong.identity in snap.ledger.withdrawn,
            True,
        )


async def extras(w, i):
    try:
        await w.milestone(i == 283)
        if i == 284:
            await w.conflict_and_refusal()
    finally:
        await w.halt()


if __name__ == "__main__":
    with patch.object(base, "PostgresWorld", World), patch.object(base, "extras", extras):
        raise SystemExit(base.main())
