"""TGSE SCALE-01 executable comparison. No production adapters or credentials.
Every history uses the canonical candidate operations and independent expected
values, persistent synthetic provider readback, and real host ILE persistence.
"""

from __future__ import annotations
import argparse, asyncio, json, os, sys, time, tempfile, traceback, threading, hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from backend.database.base import Base
from backend.database import session as host_session
from backend.database.models import Tenant
from backend.ile_engine.models import ILEObservationRecord, ILEObservationWithdrawal
from backend.ile_engine.ile import Relation
from backend.core.execution.lifecycle import (
    Admission,
    Grant,
    Lifecycle,
    Scheduling,
    fingerprint,
    identity,
    canonical,
)
from backend.core.execution.repository import SQLiteCandidate
from backend.core.execution.workforce import Workforce
from backend.core.execution.saga import Saga
from backend.core.execution.work_adapter import perform_research
from backend.economy.treasury.paper import PaperTreasury
from backend.economy.treasury.commercial import CommercialSettlement
from backend.economy.treasury.allocation import Allocation, Opportunity
from backend.observation.verified_outcome import VerifiedOutcomeObserver
from .provider import FixtureProvider

TENANT = "tenant-a"
OTHER = "tenant-b"
USER = "fixture-user"
WORKER = "fixture-worker"


class Case:
    def __init__(self, name, mode, path, session):
        self.name, self.mode, self.path, self.session = name, mode, path, session
        self.provider = FixtureProvider(path / "provider.sqlite")
        self.repo = SQLiteCandidate(path / "runtime.sqlite", mode, self.provider)
        self.trace = []
        self.checks = []
        self.first = None
        self.wire()

    def wire(self):
        self.admission = Admission(self.repo)
        self.life = Lifecycle(self.repo)
        self.schedule = Scheduling(self.repo, self.admission)
        self.workforce = Workforce(self.repo)
        self.saga = Saga(self.repo)
        self.commercial = CommercialSettlement(self.repo)
        self.observer = VerifiedOutcomeObserver(self.repo, self.session)
        self.allocation = Allocation(self.repo, self.observer)

    def check(self, label, actual, expected):
        self.checks.append(
            {"id": label, "actual": actual, "expected": expected, "pass": actual == expected}
        )
        if actual != expected:
            if self.first is None:
                self.first = label
            raise AssertionError(f"{label}: {actual!r} != {expected!r}")

    def call(self, label, fn, *args, **kwargs):
        s = time.perf_counter_ns()
        result = fn(*args, **kwargs)
        self.trace.append(
            {
                "operation": label,
                "elapsed_ns": time.perf_counter_ns() - s,
                "result": (
                    result
                    if isinstance(result, (str, int, bool, type(None)))
                    else str(result)[:240]
                ),
            }
        )
        return result

    def grant(self, intent, tenant=TENANT, principal=USER, exp=99):
        return Grant(tenant, principal, fingerprint(intent), exp)

    def book(self, tenant=TENANT, floor=1000):
        return self.call(
            "treasury.genesis",
            self.repo.transact,
            lambda db: PaperTreasury.genesis(db, tenant, floor),
            scope=("paper", tenant),
        )

    def intent(self, goal="fixture work", cap=None, criteria=None, commercial=None):
        payload = {"goal": goal}
        if criteria:
            payload["criteria"] = criteria
        i = {"paid": False, "deadline": 90, "effects": {"work": payload}}
        if cap is not None:
            i["paper_quote"] = {"book": "paper:USD", "max_cost_cents": cap}
        if commercial:
            i["commercial"] = commercial
        return i

    def submit(self, i, token="task", tenant=TENANT, principal=USER, **kwargs):
        return self.call(
            "admission.submit",
            self.admission.submit,
            tenant,
            principal,
            token,
            i,
            self.grant(i, tenant, principal),
            **kwargs,
        )

    def claim(self, k, tenant=TENANT, worker=WORKER):
        return self.call("lifecycle.claim", self.life.claim, k, tenant, worker)

    def stage(self, k, i, g, worker=WORKER, effect="work"):
        return self.call(
            "lifecycle.effect", self.life.effect, k, worker, g, effect, i["effects"][effect]
        )

    def issue(
        self,
        k,
        i,
        g,
        artifact,
        cost=0,
        tenant=TENANT,
        effect="work",
        outcome="SUCCESS",
        principal=USER,
    ):
        return self.call(
            "fixture.provider.issue",
            self.provider.issue,
            tenant,
            principal,
            k,
            g,
            effect,
            i["effects"][effect],
            artifact,
            cost,
            outcome,
        )

    def receipt(self, k, g, p, worker=WORKER, **kwargs):
        return self.call(
            "lifecycle.receipt",
            self.life.receipt,
            k,
            worker,
            g,
            p.effect,
            p.provider_id,
            p.outcome,
            p.digest,
            **kwargs,
        )

    def finish(self, k, g, p, worker=WORKER):
        return self.call(
            "lifecycle.finish",
            self.life.finish,
            k,
            worker,
            g,
            fingerprint({p.effect: p.artifact}),
            True,
        )

    def job(self, i, token="task", artifact=None, cost=0, tenant=TENANT):
        k = self.submit(i, token, tenant)
        assert k
        g = self.claim(k, tenant)
        assert g
        assert self.stage(k, i, g)
        p = self.issue(k, i, g, artifact or {"ok": True}, cost, tenant)
        assert self.receipt(k, g, p)
        return k, g, p

    def restart(self):
        now = self.repo.now
        self.repo = SQLiteCandidate(
            self.path / "runtime.sqlite",
            self.mode,
            FixtureProvider(self.path / "provider.sqlite"),
            now=now,
        )
        self.provider = self.repo.proof_reader
        self.wire()

    def cash(self, tenant=TENANT):
        return PaperTreasury.balance(self.repo.snapshot(), tenant)

    def reserved(self, tenant=TENANT):
        return PaperTreasury.reserved(self.repo.snapshot(), tenant)

    def state(self, k):
        return self.repo.snapshot()["commands"][k]["state"]

    def readback(self, k, tenant=TENANT, principal=USER):
        return self.admission.readback(k, tenant, principal, True)

    def research(self, cat, city="Dallas", qty=2):
        return {"category": cat, "city": city, "quantity": qty, "capability": "researcher"}

    async def research_job(self, criteria, token, negative=False):
        i = self.intent(
            f"Find {criteria['quantity']} {criteria['category']} in {criteria['city']}. Do not contact anyone.",
            100,
            criteria,
        )
        k = self.submit(i, token)
        g = self.claim(k)
        assert self.stage(k, i, g)
        available = self.provider.records(TENANT)
        if negative:
            available = []  # independent provider returned no records, not a fabricated success
        artifact = await perform_research(TENANT, k, i["effects"]["work"], available)
        p = self.issue(k, i, g, artifact, 10)
        assert self.receipt(k, g, p)
        if negative:
            self.check(token + ".false_finish", self.finish(k, g, p), False)
            self.check(token + ".reject", self.life.reject_result(k, WORKER, g), True)
        else:
            self.check(token + ".finish", self.finish(k, g, p), True)
        return k, artifact


def seed(c):
    rows = []
    for cat in ("roofing companies", "plumbing companies", "hvac companies"):
        for city in ("Dallas", "Austin", "Houston", "Fort Worth", "San Antonio"):
            for n in range(1, 5):
                rid = f'{cat.split()[0]}-{city.replace(" ","")}-{n}'
                rows.append(
                    {
                        "id": rid,
                        "name": rid,
                        "category": cat,
                        "city": city,
                        "evidence": "fixture:" + rid,
                    }
                )
    c.provider.seed_records(TENANT, rows)


def funding(c):
    c.check("genesis", c.book(), True)


async def run_case(c, idx):
    C = c.check
    if idx == 1:
        funding(c)
        C("one_genesis", c.book(), None)
        C("cash", c.cash(), 50000)
        C("spendable", PaperTreasury.spendable(c.repo.snapshot(), TENANT), 49000)
    elif idx == 2:
        funding(c)
        i = c.intent(cap=300)
        k = c.submit(i)
        C("reserve", c.reserved(), 300)
        C("replay", c.submit(i), k)
        C("conflict", c.submit(c.intent(cap=301)), None)
        C("single", len(c.repo.snapshot()["commands"]), 1)
    elif idx == 3:
        funding(c)
        i = c.intent(cap=49100)
        C("denied_cash", c.submit(i), None)
        C("no_reservation", c.reserved(), 0)
        C("no_command", len(c.repo.snapshot()["commands"]), 0)
    elif idx == 4:
        funding(c)
        i = c.intent(cap=200)
        C("rollback", c.submit(i, fault=True), None)
        C("cash", c.cash(), 50000)
        C("nothing", c.reserved(), 0)
        c.restart()
        C("reopen_empty", len(c.repo.snapshot()["commands"]), 0)
    elif idx == 5:
        funding(c)
        i = c.intent(cap=90)
        bad = Grant(TENANT, USER, "not-intent", 99)
        C("wrong_digest", c.admission.submit(TENANT, USER, "bad", i, bad), None)
        bad = Grant(TENANT, USER, fingerprint(i), 0)
        C("expired", c.admission.submit(TENANT, USER, "bad", i, bad), None)
        C("no_paid", c.submit({**i, "paid": True}), None)
    elif idx == 6:
        funding(c)
        c.book(OTHER)
        i = c.intent(cap=100)
        k = c.submit(i)
        j = c.submit(i, "task", OTHER)
        C("other_key", k != j, True)
        C("foreign_read", c.readback(k, OTHER), None)
        C("foreign_claim", c.claim(k, OTHER), None)
        C("separate_reserve", c.reserved(OTHER), 100)
    elif idx == 7:
        funding(c)
        i = c.intent(cap=100)
        k, g, p = c.job(i, cost=40)
        C("cash_before_finish", c.cash(), 49960)
        C("reserve_remaining", c.reserved(), 60)
        C("finish", c.finish(k, g, p), True)
        C("release", c.reserved(), 0)
        C("terminal", c.state(k), "succeeded")
    elif idx == 8:
        funding(c)
        i = c.intent(cap=100)
        k = c.submit(i)
        g = c.claim(k)
        C("stage", c.stage(k, i, g), True)
        C("unknown_receipt", c.life.receipt(k, WORKER, g, "work", "fake", "SUCCESS", "fake"), False)
        C("no_cash_change", c.cash(), 50000)
        C("no_acceptance", c.life.finish(k, WORKER, g, "claimed", True), False)
    elif idx == 9:
        funding(c)
        i = c.intent(cap=100)
        k = c.submit(i)
        g = c.claim(k)
        assert c.stage(k, i, g)
        p = c.issue(k, i, g, {"ok": True}, 101)
        C("excess_cost_denied", c.receipt(k, g, p), False)
        C("cash", c.cash(), 50000)
        C("held", c.reserved(), 100)
    elif idx == 10:
        funding(c)
        i = c.intent(cap=100)
        k = c.submit(i)
        g = c.claim(k)
        assert c.stage(k, i, g)
        p = c.issue(k, i, g, {"ok": True}, 35)
        C("receipt_fault", c.receipt(k, g, p, fault=True), False)
        C("rollback_cash", c.cash(), 50000)
        C("replay", c.receipt(k, g, p), True)
        C("idempotence", c.receipt(k, g, p), True)
        C("charged_once", c.cash(), 49965)
    elif idx == 11:
        funding(c)
        i = c.intent(cap=100)
        k = c.submit(i)
        g = c.claim(k)
        assert c.stage(k, i, g)
        p = c.issue(k, i, g, {"ok": True}, 25)
        c.repo.now = 6
        C("recover", c.life.recover(k), True)
        C("unknown", c.state(k), "reconciliation_required")
        c.restart()
        C("held", c.reserved(), 100)
        C("stale_denied", c.receipt(k, g, p), False)
        C("reconcile", c.life.reconcile(k, TENANT, USER, "work", p.provider_id), True)
        C("requeued", c.state(k), "queued")
        g2 = c.claim(k)
        C("fenced", g2, 2)
        C("complete_with_old_receipt", c.finish(k, g2, p), True)
        C("cash_once", c.cash(), 49975)
    elif idx == 12:
        funding(c)
        i = c.intent(cap=100)
        k = c.submit(i)
        g = c.claim(k)
        assert c.stage(k, i, g)
        c.repo.now = 6
        assert c.life.recover(k)
        C("unknown_retained", c.state(k), "reconciliation_required")
        C("no_retry", c.claim(k), None)
        C("reserved", c.reserved(), 100)
        C("no_false_result", c.life.reconcile(k, TENANT, USER, "work", "missing"), False)
    elif idx == 13:
        funding(c)
        i = c.intent(cap=100)
        k = c.submit(i)
        C("cancel", c.life.cancel(k, TENANT, USER, "stop"), True)
        C("cancelled", c.state(k), "cancelled")
        C("released", c.reserved(), 0)
        C("no_claim", c.claim(k), None)
    elif idx == 14:
        funding(c)
        i = c.intent(cap=100)
        k = c.submit(i)
        g = c.claim(k)
        assert c.stage(k, i, g)
        C("cancel_request", c.life.cancel(k, TENANT, USER, "stop"), True)
        c.repo.now = 6
        assert c.life.recover(k)
        C("unknown", c.state(k), "reconciliation_required")
        C("reserve_held", c.reserved(), 100)
        C("not_cancelled", c.state(k) == "cancelled", False)
        C("cannot_finalize_unknown", c.life.finalize_cancel(k, TENANT, USER), False)
    elif idx == 15:
        funding(c)
        i = c.intent(cap=100)
        assert c.schedule.configure(TENANT, "schedule", USER, 1, i)
        C(
            "lost_ack",
            c.schedule.submit(
                TENANT,
                "schedule",
                USER,
                "scheduled",
                "2026-12-25T12:00:00-06:00",
                1,
                i,
                c.grant(i),
                lost_ack=True,
            ),
            None,
        )
        k = c.schedule.submit(
            TENANT, "schedule", USER, "scheduled", "2026-12-25T18:00:00Z", 1, i, c.grant(i)
        )
        C("same_occurrence", len(c.repo.snapshot()["occurrences"]), 1)
        C(
            "cap",
            c.schedule.submit(
                TENANT, "schedule", USER, "scheduled", "2026-12-25T19:00:00Z", 1, i, c.grant(i)
            ),
            None,
        )
        C("reserve_once", c.reserved(), 100)
        C("project", c.schedule.project(TENANT, "schedule", USER)["command"], k)
    elif idx == 16:
        funding(c)
        i = c.intent(cap=100)
        assert c.schedule.configure(TENANT, "schedule", USER, 3, i)
        C(
            "fault",
            c.schedule.submit(
                TENANT, "schedule", USER, "manual", "run", 1, i, c.grant(i), fault=True
            ),
            None,
        )
        C("rollback_occurrence", len(c.repo.snapshot()["occurrences"]), 0)
        C("rollback_reserve", c.reserved(), 0)
        c.schedule.pause(TENANT, "schedule")
        C(
            "paused",
            c.schedule.submit(TENANT, "schedule", USER, "manual", "run", 1, i, c.grant(i)),
            None,
        )
    elif idx in (17, 18, 19, 20):
        funding(c)
        n = {17: 2, 18: 8, 19: 32, 20: 64}[idx]
        tasks = [
            {
                "id": f"t{i}",
                "role": "researcher",
                "goal": f"fixture task {i}",
                "deps": ([f"t{i-1}"] if i else []),
                "cap": 100,
            }
            for i in range(n)
        ]
        pi = c.workforce.parent_intent(tasks, n * 100, 90, paper=True)
        parent = c.submit(pi, "parent")
        C("attach", c.workforce.attach(parent, TENANT, USER, tasks, n * 100), True)
        pg = c.claim(parent)
        C("dependency_block", c.workforce.proposal(parent, "t1"), None)
        for task in tasks:
            i = c.workforce.proposal(parent, task["id"])
            assert i
            child = c.workforce.dispatch(parent, task["id"], TENANT, USER, c.grant(i))
            assert child
            g = c.claim(child)
            assert c.stage(child, i, g)
            p = c.issue(child, i, g, {"ok": True}, 30)
            assert c.receipt(child, g, p)
            assert c.finish(child, g, p)
        C("all_children", c.workforce.project(parent, TENANT, USER)["all_accepted"], True)
        C("parent_finish", c.workforce.finish(parent, TENANT, USER, WORKER, pg), True)
        C("cash", c.cash(), 50000 - n * 30)
        C("released", c.reserved(), 0)
        C("n_commands", len(c.repo.snapshot()["commands"]), n + 1)
        c.restart()
        C("retained_parent", c.state(parent), "succeeded")
    elif idx == 21:
        funding(c)
        tasks = [
            {"id": "a", "role": "researcher", "goal": "x", "deps": ["b"], "cap": 100},
            {"id": "b", "role": "analyst", "goal": "y", "deps": ["a"], "cap": 100},
        ]
        denied = False
        try:
            c.workforce.parent_intent(tasks, 200, 90, paper=True)
        except ValueError:
            denied = True
        C("cycle_rejected", denied, True)
        C("nothing_admitted", len(c.repo.snapshot()["commands"]), 0)
    elif idx == 22:
        funding(c)
        i = c.intent(cap=300)
        i["compensations"] = {"work": {"fixture": "undo"}}
        k = c.submit(i)
        g = c.claim(k)
        assert c.stage(k, i, g)
        p = c.issue(k, i, g, {"ok": True}, 50)
        assert c.receipt(k, g, p)
        assert c.life.cancel(k, TENANT, USER, "stop")
        c.repo.now = 6
        assert c.life.recover(k)
        C("cannot_finalize_before_compensation", c.life.finalize_cancel(k, TENANT, USER), False)
        prop = c.saga.proposal(k, "work", TENANT, USER, 80)
        assert prop
        child = c.saga.dispatch(k, "work", TENANT, USER, 80, c.grant(prop))
        cg = c.claim(child)
        assert c.stage(child, prop, cg, effect="compensate")
        cp = c.issue(child, prop, cg, {"ok": True}, effect="compensate")
        assert c.receipt(child, cg, cp)
        assert c.finish(child, cg, cp)
        C("compensated", c.saga.observe(k, "work", TENANT, USER), "compensated")
        C("original_retained", len(c.repo.snapshot()["receipts"]), 2)
        C("cancel_finalized", c.life.finalize_cancel(k, TENANT, USER), True)
        C("remaining_released", c.reserved(), 0)
        C("cash_after_compensation", c.cash(), 49950)
    elif idx == 23:
        funding(c)
        i = c.intent(cap=100, commercial={"contract": "c1", "amount_cents": 300})
        k, g, p = c.job(i, cost=40)
        assert c.finish(k, g, p)
        C("no_revenue_from_completion", c.cash(), 49960)
        C("no_acceptance", c.commercial.accept(TENANT, USER, k, "c1"), False)
        a = c.provider.accept(TENANT, "c1", k, c.repo.snapshot()["commands"][k]["acceptance"], 300)
        C("accept", c.commercial.accept(TENANT, USER, k, "c1"), True)
        C("acceptance_not_money", c.cash(), 49960)
        rid = c.provider.pay(TENANT, "c1", a, 300)
        C("settle", c.commercial.settle(TENANT, USER, "c1", rid), True)
        C("again", c.commercial.settle(TENANT, USER, "c1", rid), True)
        C("cash_verified", c.cash(), 50260)
    elif idx == 24:
        funding(c)
        i = c.intent(cap=100, commercial={"contract": "c1", "amount_cents": 300})
        k, g, p = c.job(i, cost=40)
        assert c.finish(k, g, p)
        a = c.provider.accept(TENANT, "c1", k, c.repo.snapshot()["commands"][k]["acceptance"], 300)
        assert c.commercial.accept(TENANT, USER, k, "c1")
        rid = c.provider.pay(TENANT, "c1", a, 300)
        C("fault", c.commercial.settle(TENANT, USER, "c1", rid, fault=True), False)
        C("no_cash", c.cash(), 49960)
        c.restart()
        C("replay", c.commercial.settle(TENANT, USER, "c1", rid), True)
        C("cash", c.cash(), 50260)
        C("foreign_settlement", c.commercial.settle(OTHER, USER, "c1", rid), False)
    elif idx == 25:
        funding(c)
        i = c.intent(cap=90)
        withheld = []
        with ThreadPoolExecutor(max_workers=8) as pool:
            withheld = list(
                pool.map(
                    lambda _: c.admission.submit(TENANT, USER, "concurrent", i, c.grant(i)),
                    range(32),
                )
            )
        C("one_id", len(set(withheld)), 1)
        C("one_command", len(c.repo.snapshot()["commands"]), 1)
        C("one_reserve", c.reserved(), 90)
    elif idx == 26:
        funding(c)
        c.book(OTHER)
        i = c.intent(cap=200)
        results = []
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(
                pool.map(
                    lambda n: c.admission.submit(
                        TENANT if n % 2 == 0 else OTHER,
                        USER,
                        f"t{n}",
                        i,
                        c.grant(i, TENANT if n % 2 == 0 else OTHER),
                    ),
                    range(32),
                )
            )
        C("distinct", len(set(results)), 32)
        C("tenant_a", c.reserved(), 3200)
        C("tenant_b", c.reserved(OTHER), 3200)
    elif idx == 27:
        funding(c)
        seed(c)
        crit = c.research("roofing companies")
        k, artifact = await c.research_job(crit, "pilot")
        C("actual_findings", artifact["ids"], ["roofing-Dallas-1", "roofing-Dallas-2"])
        C(
            "cold_unlearned",
            await c.observer.supports(TENANT, "researcher", "roofing companies"),
            False,
        )
        result = await c.observer.observe(TENANT, k)
        C(
            "actual_induction",
            result.induction.find(
                Relation(
                    "capability:researcher", ("produces", "matches"), "category:roofing companies"
                )
            )
            is not None,
            True,
        )
        again = await c.observer.observe(TENANT, k)
        C("duplicate_evidence", len(result.ledger.observations), len(again.ledger.observations))
        C("foreign", await c.observer.observe(OTHER, k), None)
    elif idx == 28:
        funding(c)
        seed(c)
        op = Opportunity("heldout", TENANT, "roofing companies", "researcher", 300, 100, 50)
        c.provider.offers([op])
        C("cold", (await c.allocation.propose(TENANT, [op]))["selected"], "no_action")
        k, _ = await c.research_job(c.research("roofing companies"), "teach")
        await c.observer.observe(TENANT, k)
        others = [
            Opportunity("unprofitable", TENANT, "roofing companies", "researcher", 80, 100, 50),
            Opportunity("unknown", TENANT, "plumbing companies", "researcher", 500, 90, 50),
        ]
        c.provider.offers(others)
        decision = await c.allocation.propose(
            TENANT,
            [
                op,
                *others,
                Opportunity("forged", TENANT, "roofing companies", "researcher", 999999, 0, 90),
            ],
        )
        C("learned_choice", decision["selected"], "heldout")
        k, artifact = await c.research_job(
            c.research("roofing companies", "Austin", 3), "heldout-work"
        )
        C(
            "heldout_ids",
            artifact["ids"],
            ["roofing-Austin-1", "roofing-Austin-2", "roofing-Austin-3"],
        )
        C("decision_no_money", decision["proposal_only"], True)
    elif idx == 29:
        funding(c)
        seed(c)
        k, _ = await c.research_job(c.research("roofing companies"), "teach-r")
        await c.observer.observe(TENANT, k)
        k, _ = await c.research_job(c.research("plumbing companies"), "teach-p")
        await c.observer.observe(TENANT, k)
        k, _ = await c.research_job(
            c.research("roofing companies", "Houston", 2), "negative", negative=True
        )
        await c.observer.observe(TENANT, k)
        C(
            "contradiction_withdraws",
            await c.observer.supports(TENANT, "researcher", "roofing companies"),
            False,
        )
        C(
            "unrelated_retained",
            await c.observer.supports(TENANT, "researcher", "plumbing companies"),
            True,
        )
        c.restart()
        C(
            "durable_correction",
            await c.observer.supports(TENANT, "researcher", "roofing companies"),
            False,
        )
    elif idx == 30:
        funding(c)
        seed(c)
        k, artifact = await c.research_job(c.research("roofing companies"), "teach")
        await c.observer.observe(TENANT, k)
        C("accepted_pilot", len(artifact["ids"]), 2)
        choices = [
            Opportunity("a", TENANT, "roofing companies", "researcher", 200, 80, 90),
            Opportunity(
                "floor_breach", TENANT, "roofing companies", "researcher", 99999, 49001, 90
            ),
            Opportunity("expired", TENANT, "roofing companies", "researcher", 999, 10, 0),
            Opportunity("foreign", OTHER, "roofing companies", "researcher", 1000, 50, 90),
        ]
        c.provider.offers(choices)
        C("economic_selection", (await c.allocation.propose(TENANT, choices))["selected"], "a")
        C(
            "paper_not_real",
            c.repo.snapshot()["books"][identity(TENANT, "paper:USD")]["mode"],
            "paper",
        )
        C(
            "fixture_provider_only",
            all(
                p["provider_id"].startswith("fixture:")
                for p in c.repo.snapshot()["proofs"].values()
            ),
            True,
        )
    else:
        raise ValueError(idx)


NAMES = [
    "genesis",
    "idempotent-admission",
    "affordability",
    "admission-crash-rollback",
    "grant-denial",
    "tenant-isolation",
    "paper-usage",
    "forged-receipt",
    "overrun",
    "atomic-receipt",
    "lost-ack-restart",
    "unknown-holds",
    "queued-cancel",
    "inflight-cancel",
    "scheduled-replay",
    "schedule-rollback-pause",
    "workforce-2",
    "workforce-8",
    "workforce-32",
    "workforce-64",
    "cycle-rejection",
    "compensation",
    "acceptance-payment",
    "settlement-crash",
    "concurrent-replay",
    "two-tenant-concurrency",
    "verified-outcome",
    "heldout-decision",
    "contradictory-evidence",
    "economic-selection",
]


async def main(out, modes, selected):
    out.mkdir(parents=True, exist_ok=False)
    results = []
    for mode in modes:
        for idx in selected:
            name = f"S{idx:02d}-{NAMES[idx-1]}"
            path = out / mode / name
            path.mkdir(parents=True)
            engine = create_async_engine(f'sqlite+aiosqlite:///{path / "ile.sqlite"}')
            async with engine.begin() as con:
                await con.run_sync(
                    lambda con: Base.metadata.create_all(
                        con,
                        tables=[
                            Tenant.__table__,
                            ILEObservationRecord.__table__,
                            ILEObservationWithdrawal.__table__,
                        ],
                    )
                )
            session = async_sessionmaker(engine, expire_on_commit=False)
            async with session.begin() as db:
                db.add_all(
                    [
                        Tenant(id=TENANT, name=TENANT, slug=TENANT),
                        Tenant(id=OTHER, name=OTHER, slug=OTHER),
                    ]
                )
            host_session.AsyncSessionLocal = session
            c = Case(name, mode, path, session)
            start = time.perf_counter_ns()
            error = None
            try:
                await run_case(c, idx)
            except Exception as exc:
                error = {
                    "type": type(exc).__name__,
                    "message": str(exc),
                    "traceback": traceback.format_exc(),
                }
            elapsed = time.perf_counter_ns() - start
            state = c.repo.snapshot()
            artifact = {
                "case": name,
                "mode": mode,
                "checks": c.checks,
                "operation_trace": c.trace,
                "first_divergence": c.first,
                "error": error,
                "elapsed_ns": elapsed,
                "state_digest": fingerprint(state),
                "state_counts": {k: len(v) for k, v in state.items()},
                "final_state": state,
            }
            artifact["status"] = (
                "PASS" if error is None and all(a["pass"] for a in c.checks) else "FAIL"
            )
            artifact["receipt_sha256"] = fingerprint(artifact)
            (path / "receipt.json").write_text(json.dumps(artifact, indent=2, sort_keys=True))
            results.append(
                {
                    k: artifact[k]
                    for k in (
                        "case",
                        "mode",
                        "status",
                        "first_divergence",
                        "error",
                        "elapsed_ns",
                        "state_digest",
                        "state_counts",
                        "receipt_sha256",
                    )
                }
            )
            print(
                mode,
                name,
                artifact["status"],
                round(elapsed / 1e6, 1),
                error["message"] if error else "",
                flush=True,
            )
            await engine.dispose()
    summary = {
        "evidence_class": "actual candidate SQLite transactions, independent synthetic provider records, actual Nested ILE host storage/mechanisms; not live runtime deployment",
        "modes": modes,
        "results": results,
        "counts": {
            mode: {
                "passed": sum(r["mode"] == mode and r["status"] == "PASS" for r in results),
                "failed": sum(r["mode"] == mode and r["status"] == "FAIL" for r in results),
            }
            for mode in modes
        },
    }
    if len(modes) == 2:
        by = {(r["mode"], r["case"]): r for r in results}
        summary["equivalent_states"] = sum(
            by[(modes[0], f"S{i:02d}-{NAMES[i-1]}")]["state_digest"]
            == by[(modes[1], f"S{i:02d}-{NAMES[i-1]}")]["state_digest"]
            for i in selected
        )
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    return any(r["status"] == "FAIL" for r in results)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--modes", nargs="+", default=["aggregate", "partitioned"])
    p.add_argument("--cases", nargs="+", type=int, default=list(range(1, 31)))
    a = p.parse_args()
    sys.exit(asyncio.run(main(a.out, a.modes, a.cases)))
