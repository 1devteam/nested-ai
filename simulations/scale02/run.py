"""Actual API routers, native auth, durable application/worker contract; no live network.
Run 44 distinct histories, persist HTTP exchanges and canonical/independent evidence.
"""

from __future__ import annotations
from . import scope  # noqa: F401 (isolate before importing host services)
import argparse, asyncio, json, traceback
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import FastAPI
import httpx
from sqlalchemy import create_engine, event
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from langchain_core.messages import AIMessage
from backend.database import session as host
from backend.database.base import Base
from backend.database.models import Tenant, User, Agent, Token
from backend.api.routes import (
    missions,
    agents,
    scheduler,
    workforces,
    auth,
    campaigns,
    revenue,
)
from backend.core.scheduler.scheduler_service import SchedulerService
from backend.core.execution.work_adapter import execute_existing_mission
from backend.core.execution.profile import install
from backend.core.execution.application import Application
from backend.core.execution.repository import SQLiteCandidate
from backend.core.execution.identity import fingerprint, identity
from backend.economy.treasury.paper import PaperTreasury
from backend.economy.resource_marketplace import ResourceMarketplace
from backend.agents.tools.tool_registry import WebSearchTool
from backend.orchestration.mission_executor import MissionExecutor
from backend.ile_engine.sql_store import SQLAlchemyObservationStore
from simulations.scale01.provider import FixtureProvider

T = "tenant-a"
B = "tenant-b"
U = "user-a"
V = "user-b"
W = "user-a2"
M = "/api/v1/missions"
A = "/api/v1/agents"
S = "/api/v1/scheduler/jobs"
F = "/api/v1/workforces"
GOAL = "Find 2 roofers in Dallas. Do not contact anyone."
OTHER = "Find 3 plumbing companies in Austin. Do not contact anyone."
COMBO = "Find 2 roofers in Dallas and 3 plumbing companies in Austin. Do not contact anyone."


class World:
    def __init__(self, path, mode="scan", reopen=False):
        self.path = path
        self.mode = mode
        self.plan_variant = None
        self.checks = []
        self.http = []
        self.calls = []
        self.prompts = []
        self.tokens = {}
        path.mkdir(parents=True, exist_ok=reopen)
        self.sync, self.async_engine = self.build_engines(path, reopen)
        self.sessions = async_sessionmaker(self.async_engine, expire_on_commit=False)
        host.SessionLocal.configure(bind=self.sync)
        host.AsyncSessionLocal = self.sessions
        if reopen:
            with host.SessionLocal() as db:
                for token in db.query(Token).filter(
                    Token.token_type == "access", Token.revoked.is_(False)
                ):
                    self.tokens[token.user_id] = token.token
        else:
            with host.SessionLocal() as db:
                for t in (T, B):
                    db.add(Tenant(id=t, name=t, slug=t))
                db.commit()
                for u, t in ((U, T), (V, B), (W, T)):
                    db.add(
                        User(
                            id=u,
                            name=u,
                            email=u + "@example.invalid",
                            password_hash="fixture",
                            tenant_id=t,
                        )
                    )
                for t in (T, B):
                    db.add(
                        Agent(
                            id="agent-" + t,
                            tenant_id=t,
                            name="fixture researcher",
                            type="researcher",
                            model="fixture",
                            status="idle",
                        )
                    )
                db.commit()
                for u, t in ((U, T), (V, B), (W, T)):
                    token, exp = auth.create_access_token(u, t)
                    self.tokens[u] = token
                    db.add(Token(token=token, token_type="access", user_id=u, expires_at=exp))
                db.commit()
        self.provider = FixtureProvider(path / "provider.sqlite")
        if not reopen:
            for t in (T, B):
                self.provider.seed_records(
                    t,
                    [
                        dict(
                            id=f"{t}-{cat.split()[0]}-{city.replace(' ','')}-{n}",
                            name=f"{t}-{cat}-{city}-{n}",
                            category=cat,
                            city=city,
                            evidence=f"fixture:{t}:{cat}:{city}:{n}",
                        )
                        for cat in (
                            "roofing companies",
                            "plumbing companies",
                            "hvac companies",
                        )
                        for city in (
                            "Dallas",
                            "Austin",
                            "Houston",
                            "Fort Worth",
                            "San Antonio",
                        )
                        for n in range(1, 5)
                    ],
                )
        self.restart(0)
        if not reopen:
            for t in (T, B):
                self.rt.repo.transact(
                    lambda d: PaperTreasury.genesis(d, t, 1000), scope=("paper", t)
                )

    def build_engines(self, path, reopen):
        self.sync = create_engine(
            f"sqlite:///{path/'host.sqlite'}", connect_args={"check_same_thread": False}
        )
        self.async_engine = create_async_engine(f"sqlite+aiosqlite:///{path/'host.sqlite'}")

        # Single-node SQLite simulation: actual writers serialized with WAL
        # and a bounded lock wait. No PostgreSQL/RLS performance claim.
        def fixture_pragmas(conn, _):
            cursor = conn.cursor()
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

        event.listen(self.sync, "connect", fixture_pragmas)
        event.listen(self.async_engine.sync_engine, "connect", fixture_pragmas)
        Base.metadata.create_all(self.sync)
        return self.sync, self.async_engine

    def create_repository(self, now):
        return SQLiteCandidate(self.path / "runtime.sqlite", "partitioned", self.provider, now=now)

    def lookup(self, t, aid):
        with host.SessionLocal() as db:
            return bool(db.query(Agent).filter(Agent.id == aid, Agent.tenant_id == t).first())

    def principal_lookup(self, t, p):
        with host.SessionLocal() as db:
            user = (
                db.query(User)
                .filter(User.id == p, User.tenant_id == t, User.is_active.is_(True))
                .first()
            )
            return bool(user and user.tenant.is_active)

    async def performer(self, executor, t, k, p, payload):
        ctx = search_tenant.set(t)
        try:
            return await execute_existing_mission(executor, t, k, p, payload)
        finally:
            search_tenant.reset(ctx)

    def factory(self):
        async def model(messages):
            prompt = messages[-1].content
            self.prompts.append(prompt)
            if '"is_safe"' in prompt:
                return AIMessage(
                    content=json.dumps(
                        {
                            "is_safe": "BLOCK_FIXTURE" not in prompt,
                            "risk_score": 0.1,
                            "reason": "fixture verdict",
                        }
                    )
                )
            if '"sub_missions"' in prompt:
                pipe = "parallel" if "Pipeline type: parallel" in prompt else "sequential"
                goal2 = OTHER if self.plan_variant != "wrong_scope" else GOAL
                deps = [] if pipe == "parallel" else [0]
                if self.plan_variant == "bad_edge":
                    deps = [9]
                return AIMessage(
                    content=json.dumps(
                        {
                            "pipeline_type": pipe,
                            "sub_missions": [
                                {"role": "researcher", "goal": GOAL, "depends_on": []},
                                {
                                    "role": "researcher",
                                    "goal": goal2,
                                    "depends_on": deps,
                                },
                            ],
                        }
                    )
                )
            if '"complexity"' in prompt:
                return AIMessage(
                    content=json.dumps(
                        {
                            "complexity": "simple",
                            "steps": ["read fixture inventory"],
                            "estimated_total_cost": 1,
                            "requires_tools": ["web_search"],
                        }
                    )
                )
            return AIMessage(content="Unverified synthetic synthesis")

        llm = MagicMock()
        llm.ainvoke = AsyncMock(side_effect=model)
        llm.model_name = "fixture-model"
        models = MagicMock()
        models.get_llm.return_value = llm
        models.get_llm_by_model.return_value = llm
        return MissionExecutor(ResourceMarketplace(), AsyncMock(), models)

    def restart(self, now):
        self.repo = self.create_repository(now)
        self.rt = Application(
            self.repo,
            self.provider,
            self.factory,
            self.sessions,
            (T, B),
            self.lookup,
            principal_lookup=self.principal_lookup,
            performer=self.performer,
        )
        # The actual application router functions are mounted, without live lifespan.
        app = FastAPI()
        install(app, self.rt)
        for router in (
            missions.router,
            agents.router,
            scheduler.router,
            workforces.router,
            campaigns.router,
            revenue.router,
        ):
            app.include_router(router)
        self.app = app

    async def search(self, tool, query, max_results=5):
        # Read fixture inventory using the actual agent's tenant-scoped tool.
        self.calls.append(query)
        # Provider adapter only handles actual fixture IDs; user cannot control tenant.
        # Search call attribution is set by worker wrapper below via contextvar.
        t = search_tenant.get()
        rows = self.provider.records(t)
        if "missing" in query.lower():
            rows = []
        return {
            "success": True,
            "results": [
                {
                    **r,
                    "title": r["name"],
                    "url": "https://example.invalid/" + r["id"],
                    "snippet": "synthetic inventory",
                }
                for r in rows
            ],
        }

    def check(self, label, actual, expected):
        self.checks.append(
            dict(id=label, actual=actual, expected=expected, pass_=actual == expected)
        )
        assert actual == expected, f"{label}: {actual!r} != {expected!r}"

    async def req(self, method, url, body=None, user=U, token=None, expected=200):
        headers = {}
        if user:
            headers["Authorization"] = "Bearer " + self.tokens[user]
        if token:
            headers["Idempotency-Key"] = token
        # actual HTTP transport to route dependency tree, without a network listener
        context = search_tenant.set(B if user == V else T)
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app),
                base_url="http://fixture.invalid",
            ) as c:
                r = await c.request(method, url, json=body, headers=headers)
        finally:
            search_tenant.reset(context)
        data = r.json() if r.content else None
        self.http.append(
            dict(
                method=method,
                url=url,
                principal=user,
                key=token,
                body=body,
                status=r.status_code,
                response=data,
            )
        )
        self.check(method + " " + url, r.status_code, expected)
        return data

    async def submit(self, goal=GOAL, token="mission", user=U, expected=201, **kw):
        return await self.req(
            "POST",
            M,
            dict(objective=goal, agent_id="agent-" + (B if user == V else T), **kw),
            user,
            token,
            expected,
        )

    def key(self, pub, user=U):
        return self.rt.get(dict(tenant_id=B if user == V else T, user_id=user), pub)[0]

    async def drain(self):
        return await self.rt.drain(mode=self.mode)

    async def one(self, pub, fault=None, user=U):
        t = B if user == V else T
        ctx = search_tenant.set(t)
        try:
            return await self.rt.drain_one(self.key(pub, user), t, "worker", fault=fault)
        finally:
            search_tenant.reset(ctx)

    def cash(self, t=T):
        return PaperTreasury.balance(self.repo.tenant_snapshot(t), t)

    def reserved(self, t=T):
        return PaperTreasury.reserved(self.repo.tenant_snapshot(t), t)

    def count(self, t=T):
        return len(self.repo.tenant_snapshot(t)["commands"])

    async def completed(self, pub, user=U, ids=None):
        r = await self.req("GET", M + "/" + pub, user=user)
        self.check("status", r["status"], "completed")
        if ids:
            self.check("independent ids", r["result"]["artifacts"][0]["ids"], ids)
        self.check("terminal proof", bool(r["result"]["terminal_receipt"]), True)
        return r

    async def schedule(self, token="schedule", max_runs=2, user=U):
        return await self.req(
            "POST",
            S,
            dict(
                name="bounded research",
                agent_id="agent-" + (B if user == V else T),
                trigger_type="interval",
                interval_seconds=60,
                mission_payload={"goal": GOAL},
                max_runs=max_runs,
            ),
            user,
            token,
            201,
        )

    async def workforce(self, roles, pipeline="sequential"):
        # Pin the fixture's random config identity across candidates; exercise
        # the actual route/ORM write, not a fabricated preexisting config.
        import uuid
        from types import SimpleNamespace

        fixture_id = uuid.uuid5(
            uuid.NAMESPACE_URL, "scale02:" + self.path.name + ":" + pipeline + ":" + ",".join(roles)
        )
        with patch.object(workforces, "uuid", SimpleNamespace(uuid4=lambda: fixture_id)):
            return await self.req(
                "POST",
                F,
                dict(
                    name="fixture team", roles=[{"role": r} for r in roles], pipeline_type=pipeline
                ),
                expected=201,
            )

    async def close(self):
        # Finish existing host background observer hooks before changing the
        # fixture session factory. Does not feed any decision or acceptance.
        pending = [
            task
            for task in asyncio.all_tasks()
            if task is not asyncio.current_task()
            and getattr(task.get_coro(), "__qualname__", "").startswith("GovernanceHooks.")
        ]
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        self.sync.dispose()
        await self.async_engine.dispose()


from contextvars import ContextVar

search_tenant = ContextVar("fixture_provider_tenant")


async def scenario(w, i):
    C = w.check
    if i == 1:
        await w.req(
            "POST",
            M,
            {"objective": GOAL, "agent_id": "agent-" + T},
            user=None,
            expected=401,
        )
        C("no admission", w.count(), 0)
    elif i == 2:
        await w.req("POST", M, {"objective": GOAL, "agent_id": "agent-" + B}, expected=403)
        C("no admission", w.count(), 0)
    elif i == 3:
        r = await w.submit()
        C("queued", r["status"], "pending")
        C("reserved", w.reserved(), 100)
        C("no provider before worker", len(w.calls), 0)
        await w.drain()
        await w.completed(r["id"], ids=[T + "-roofing-Dallas-1", T + "-roofing-Dallas-2"])
        C("paper charge", w.cash(), 49975)
        C("released", w.reserved(), 0)
    elif i == 4:
        a = await w.submit()
        b = await w.submit()
        C("same command", a["id"], b["id"])
        C("one reserve", w.reserved(), 100)
        await w.submit(OTHER, expected=409)
        C("one command", w.count(), 1)
    elif i == 5:
        a = await w.submit()
        await w.req("GET", M + "/" + a["id"], user=V, expected=404)
        await w.req("GET", M + "/" + a["id"], user=W, expected=404)
        C("foreign list", await w.req("GET", M, user=V), [])
    elif i == 6:
        a = await w.submit()
        r = await w.req("POST", M + "/" + a["id"] + "/cancel")
        C("cancelled", r["status"], "cancelled")
        await w.drain()
        C("zero work", len(w.calls), 0)
        C("no reserve", w.reserved(), 0)
    elif i == 7:
        a = await w.submit()
        await w.req("POST", M + "/" + a["id"] + "/complete", {"output": "forged"}, expected=409)
        await w.req("PUT", M + "/" + a["id"], {"status": "completed"}, expected=409)
        await w.req("DELETE", M + "/" + a["id"], expected=409)
        C("unchanged", w.reserved(), 100)
    elif i == 8:
        a = await w.submit()
        await w.req("POST", M + "/" + a["id"] + "/start")
        C("not duplicated", w.count(), 1)
        await w.drain()
        await w.req("POST", M + "/" + a["id"] + "/fail?error=forged", expected=409)
        await w.completed(a["id"])
    elif i == 9:
        await w.submit("Find 3 plumbing companies in Austin.", expected=422)
        C("no effect", w.count(), 0)
    elif i == 10:
        await w.submit("Find 2 roofers in Dallas. Do not contact anyone. Send email.", expected=422)
        C("no effect", w.count(), 0)
    elif i == 11:
        a = await w.submit()
        await w.one(a["id"], "after_claim")
        C("no call", len(w.calls), 0)
        w.restart(6)
        await w.drain()
        await w.completed(a["id"])
        C("one execution", len(w.calls), 1)
    elif i == 12:
        a = await w.submit()
        await w.one(a["id"], "after_intent")
        w.restart(6)
        await w.drain()
        r = await w.req("GET", M + "/" + a["id"])
        C("unknown held", r["status"], "paused")
        C("no replay", len(w.calls), 0)
        C("liability held", w.reserved(), 100)
    elif i == 13:
        a = await w.submit()
        await w.one(a["id"], "after_provider")
        C("receipt not settled", w.cash(), 50000)
        w.restart(6)
        await w.drain()
        await w.completed(a["id"])
        C("single provider", len(w.calls), 1)
        C("one charge", w.cash(), 49975)
    elif i == 14:
        a = await w.submit()
        await w.one(a["id"], "after_receipt")
        C("settled", w.cash(), 49975)
        w.restart(6)
        await w.drain()
        await w.completed(a["id"])
        C("single provider", len(w.calls), 1)
        C("no duplicate charge", w.cash(), 49975)
    elif i == 15:
        a = await w.submit()
        w.restart(100001)
        await w.drain()
        r = await w.req("GET", M + "/" + a["id"])
        C("expired", r["status"], "failed")
        C("released", w.reserved(), 0)
    elif i == 16:
        a = await w.submit()
        k = w.key(a["id"])
        ctx = search_tenant.set(T)
        try:
            await asyncio.gather(w.rt.drain_one(k, T, "alpha"), w.rt.drain_one(k, T, "beta"))
        finally:
            search_tenant.reset(ctx)
        await w.completed(a["id"])
        C("one provider", len(w.calls), 1)
    elif i == 17:
        a = await w.submit(token="same")
        b = await w.submit(OTHER, token="same", user=V)
        await w.drain()
        await w.completed(a["id"], ids=[T + "-roofing-Dallas-1", T + "-roofing-Dallas-2"])
        await w.completed(b["id"], V, [B + "-plumbing-Austin-" + str(n) for n in range(1, 4)])
        C("tenant charges", [w.cash(), w.cash(B)], [49975, 49975])
    elif i == 18:
        a = await w.req(
            "POST",
            A + "/execute",
            {"agent_type": "researcher", "task": {"query": GOAL}},
            token="direct",
        )
        C("direct success", a["success"], True)
        await w.completed(a["agent_id"])
        b = await w.req(
            "POST",
            A + "/execute",
            {"agent_type": "researcher", "task": {"query": GOAL}},
            token="direct",
        )
        C("direct idempotent", a["agent_id"], b["agent_id"])
        C("single provider", len(w.calls), 1)
    elif i == 19:
        a = await w.req(
            "POST",
            A + "/research?query=" + __import__("urllib.parse", fromlist=["quote"]).quote(OTHER),
            token="direct",
        )
        C("convenience routed", a["success"], True)
        C("single command", w.count(), 1)
    elif i == 20:
        await w.req(
            "POST",
            A + "/execute",
            {"agent_type": "developer", "task": {"specification": "write program"}},
            expected=422,
        )
        C("unsupported held", w.count(), 0)
    elif i == 21:
        s = await w.schedule()
        sid = s["id"]
        a = await w.req("POST", S + "/" + sid + "/trigger", token="manual")
        b = await w.req("POST", S + "/" + sid + "/trigger", token="manual")
        C("occurrence dedup", a, b)
        C("count once", (await w.req("GET", S + "/" + sid))["run_count"], 1)
        await w.drain()
        await w.completed(a["mission_id"])
    elif i == 22:
        s = await w.schedule(max_runs=1)
        sid = s["id"]
        await w.req("POST", S + "/" + sid + "/trigger", token="one")
        await w.req("POST", S + "/" + sid + "/trigger", token="two", expected=409)
        C("exact cap", w.count(), 1)
    elif i == 23:
        s = await w.schedule()
        sid = s["id"]
        await w.req("POST", S + "/" + sid + "/pause")
        await w.req("POST", S + "/" + sid + "/trigger", token="one", expected=409)
        await w.req("POST", S + "/" + sid + "/resume")
        await w.req("POST", S + "/" + sid + "/trigger", token="two")
        C("one after resume", w.count(), 1)
    elif i == 24:
        s = await w.schedule()
        sid = s["id"]
        await w.req("POST", S + "/" + sid + "/trigger", user=V, expected=404)
        await w.req("GET", S + "/" + sid, user=W, expected=404)
        C("no occurrence", w.count(), 0)
    elif i == 25:
        s = await w.schedule()
        sid = s["id"]
        u = {"tenant_id": T, "user_id": U}
        service = SchedulerService(w.sessions, None, None, candidate=w.rt)
        a = await service._trigger_job(
            sid, tenant_id=T, owner=U, nominal_slot="2026-12-25T10:00:00-06:00"
        )
        w.restart(0)
        service = SchedulerService(w.sessions, None, None, candidate=w.rt)
        b = await service._trigger_job(
            sid, tenant_id=T, owner=U, nominal_slot="2026-12-25T16:00:00Z"
        )
        C("normalized slot", a, b)
        C("one occurrence", w.count(), 1)
        await w.drain()
        await w.completed(a)
    elif i == 26:
        f = await w.workforce(["researcher", "researcher"])
        a = await w.req(
            "POST",
            F + "/" + f["id"] + "/run",
            {"goal": COMBO},
            token="run",
            expected=202,
        )
        C("plan reserve", w.reserved(), 200)
        w.restart(0)
        await w.drain()
        p = await w.req("GET", F + "/" + f["id"] + "/runs/" + a["run_id"])
        C("aggregate", p["all_accepted"], True)
        C("charge children only", w.cash(), 49950)
        C("three commands", w.count(), 3)
    elif i == 27:
        f = await w.workforce(["researcher", "researcher"], "parallel")
        a = await w.req(
            "POST",
            F + "/" + f["id"] + "/run",
            {"goal": COMBO},
            token="run",
            expected=202,
        )
        b = await w.req(
            "POST",
            F + "/" + f["id"] + "/run",
            {"goal": COMBO},
            token="run",
            expected=202,
        )
        C("one parent", a["run_id"], b["run_id"])
        await w.drain()
        p = await w.req("GET", F + "/" + f["id"] + "/runs/" + a["run_id"])
        C("complete", p["status"], "completed")
        await w.req("GET", F + "/" + f["id"] + "/runs/" + a["run_id"], user=V, expected=404)
    elif i == 28:
        f = await w.workforce(["researcher", "writer"])
        await w.req("POST", F + "/" + f["id"] + "/run", {"goal": COMBO}, expected=422)
        C("no partial plan", w.count(), 0)
    elif i == 29:
        # Insufficient independent inventory: no success, negative learning and exact charges.
        a = await w.submit("Find 5 roofers in Dallas. Do not contact anyone.")
        await w.drain()
        r = await w.req("GET", M + "/" + a["id"])
        C("not fulfilled", r["status"], "failed")
        C("charged actual fixture work", w.cash(), 49975)
        C(
            "no positive relation",
            await w.rt.observer.supports(T, "researcher", "roofing companies"),
            False,
        )
    elif i == 30:
        a = await w.submit()
        await w.drain()
        C(
            "learned relation",
            await w.rt.observer.supports(T, "researcher", "roofing companies"),
            True,
        )
        w.restart(0)
        C(
            "retained across restart",
            await w.rt.observer.supports(T, "researcher", "roofing companies"),
            True,
        )
        C(
            "tenant isolated",
            await w.rt.observer.supports(B, "researcher", "roofing companies"),
            False,
        )
        b = await w.submit("Find 5 roofers in Houston. Do not contact anyone.", token="negative")
        await w.drain()
        C(
            "negative refutes",
            await w.rt.observer.supports(T, "researcher", "roofing companies"),
            False,
        )
    elif i == 31:
        f = await w.workforce(["researcher", "researcher"])
        w.plan_variant = "wrong_scope"
        await w.req("POST", F + "/" + f["id"] + "/run", {"goal": COMBO}, expected=422)
        C("wrong planned coverage held", w.count(), 0)
        C("no reservation", w.reserved(), 0)
    elif i == 32:
        f = await w.workforce(["researcher", "researcher"])
        w.plan_variant = "bad_edge"
        await w.req("POST", F + "/" + f["id"] + "/run", {"goal": COMBO}, expected=422)
        C("invalid graph held", w.count(), 0)
    elif i == 33:
        a = await w.submit()
        foreign = await w.submit(user=V)
        events = w.repo.tenant_snapshot(T)["events"]
        ids = list(events) * 4 + ["fake"] + list(w.repo.tenant_snapshot(B)["events"])
        await w.rt.drain(mode="event", deliveries=ids)
        await w.completed(a["id"])
        await w.completed(foreign["id"], V)
        C("duplicates and invalid notification only two calls", len(w.calls), 2)
        await w.rt.drain(mode="event", deliveries=ids)
        C("no repeated effect", len(w.calls), 2)
    elif i == 34:
        a = await w.submit()
        ids = list(w.repo.tenant_snapshot(T)["events"])
        await w.rt.drain(mode="event", deliveries=[])
        C("lost notification not execution", len(w.calls), 0)
        w.restart(0)
        await w.rt.drain(mode="event")
        await w.completed(a["id"])
    elif i == 35:
        a = await w.submit()
        with host.SessionLocal() as db:
            db.query(User).filter(User.id == U).update({"is_active": False})
            db.commit()
        await w.req("GET", M + "/" + a["id"], expected=401)
        await w.drain()
        C("inactive principal no provider", len(w.calls), 0)
        C("released", w.reserved(), 0)
    elif i == 36:
        tok, exp = auth.create_refresh_token(U, T)
        with host.SessionLocal() as db:
            db.add(Token(token=tok, token_type="refresh", user_id=U, expires_at=exp))
            db.commit()
        w.tokens[U] = tok
        await w.req("GET", M, expected=401)
        C("no command", w.count(), 0)
    elif i == 37:
        await w.req(
            "POST",
            "/api/v1/campaigns",
            dict(
                name="fixture",
                platform="linkedin",
                brief="Draft synthetic campaign",
                agent_id="agent-" + T,
                total_posts=2,
            ),
            expected=422,
        )
        await w.req(
            "POST",
            "/api/v1/revenue/run-deal-saga",
            dict(
                lead_id="fixture",
                agent_id="agent-" + T,
                value_proposition="test",
                ideal_customer_profile="test",
            ),
            expected=422,
        )
        C("no command or charge", w.count(), 0)
        C("no real effect", len(w.calls), 0)
    elif i == 38:
        a = await w.submit(context={"unhandled": "something"}, expected=422)
        C("no silently ignored context", w.count(), 0)
        await w.submit(max_steps=2, expected=422)
        C("no ignored step restriction", w.count(), 0)
    elif i == 39:
        s = await w.schedule()
        sid = s["id"]
        w.restart(0)
        with host.SessionLocal() as db:
            db.query(User).filter(User.id == U).update({"is_active": False})
            db.commit()
        service = SchedulerService(w.sessions, None, None, candidate=w.rt)
        from fastapi import HTTPException

        try:
            await service._trigger_job(
                sid, tenant_id=T, owner=U, nominal_slot="2026-12-25T16:00:00Z"
            )
        except HTTPException as exc:
            C("revoked scheduled owner", exc.status_code, 409)
        else:
            raise AssertionError("inactive scheduler owner admitted")
        C("no scheduled command", w.count(), 0)
    elif i == 40:
        a = await w.submit()
        await w.one(a["id"], "after_provider")
        k = w.key(a["id"])
        w.restart(6)
        await w.drain()
        await w.completed(a["id"])
        C(
            "learned from recovered receipt",
            await w.rt.observer.supports(T, "researcher", "roofing companies"),
            True,
        )
        C(
            "native mission SQL cannot claim completion",
            len(w.repo.tenant_snapshot(T)["proofs"]),
            1,
        )
        with host.SessionLocal() as db:
            from backend.database.models import Mission

            C("no competing mission row", db.query(Mission).count(), 0)
    elif i == 41:
        a = await w.submit()
        await w.one(a["id"], "after_provider")
        await w.req("POST", M + "/" + a["id"] + "/cancel")
        w.restart(6)
        await w.drain()
        r = await w.req("GET", M + "/" + a["id"])
        C("cancel after definite read", r["status"], "cancelled")
        C("retained actual usage", w.cash(), 49975)
        C("released residual", w.reserved(), 0)
        C("no duplicate", len(w.calls), 1)
    elif i == 42:
        a = await w.submit()
        await w.one(a["id"], "after_intent")
        await w.req("POST", M + "/" + a["id"] + "/cancel")
        w.restart(6)
        await w.drain()
        r = await w.req("GET", M + "/" + a["id"])
        C("unknown cancellation held", r["status"], "paused")
        C("reservation retained", w.reserved(), 100)
        C("not rerun", len(w.calls), 0)
    elif i == 43:
        # Induced model plan is valid but source is insufficient: first child fails,
        # dependent child remains unadmitted, parent cannot falsely succeed.
        f = await w.workforce(["researcher", "researcher"])
        a = await w.req(
            "POST",
            F + "/" + f["id"] + "/run",
            {"goal": COMBO},
            token="run",
            expected=202,
        )

        # Independent tool boundary returns zero source rows for first lookup.
        async def none(tool, query, max_results=5):
            w.calls.append(query)
            return {"success": True, "results": []}

        with patch.object(WebSearchTool, "execute", none):
            await w.drain()
        p = await w.req("GET", F + "/" + f["id"] + "/runs/" + a["run_id"])
        C("aggregate failed", p["status"], "failed")
        C("unadmitted dependent", p["children"]["node-1"]["state"], "unadmitted")
        C("residual released", w.reserved(), 0)
        C("actual first child charge", w.cash(), 49975)
    elif i == 44:
        a = await w.submit()
        k = w.key(a["id"])
        # independent receipt with contradictory ok marker must not qualify solely on IDs
        r = w.repo.tenant_snapshot(T)["commands"][k]
        g = w.rt.life.claim(k, T, "worker")
        payload = r["intent"]["effects"]["work"]
        assert w.rt.life.effect(k, "worker", g, "work", payload)
        artifact = {
            "ok": False,
            "ids": [T + "-roofing-Dallas-1", T + "-roofing-Dallas-2"],
            "category": "roofing companies",
            "city": "Dallas",
            "no_contact": True,
            "capability": "researcher",
        }
        p = w.provider.issue(T, U, k, g, "work", payload, artifact, 25)
        assert w.rt.life.receipt(k, "worker", g, "work", p.provider_id, p.outcome, p.digest)
        C(
            "contradictory output not accepted",
            w.rt.life.finish(k, "worker", g, fingerprint({"work": p.artifact}), True),
            False,
        )
        C("known failure", w.rt.life.reject_result(k, "worker", g), True)
    else:
        raise ValueError(i)


async def run(out, mode, selected=None):
    selected = list(range(1, 45)) if selected is None else list(selected)
    if not selected or len(set(selected)) != len(selected) or any(i < 1 or i > 44 for i in selected):
        raise ValueError("case selection must contain distinct IDs from 1 through 44")
    out.mkdir(parents=True, exist_ok=False)
    receipts = []
    for i in selected:
        w = World(out / f"H{i:02d}", mode)
        status = "PASS"
        error = None

        async def search(tool, query, max_results=5):
            return await w.search(tool, query, max_results)

        try:
            with patch.object(WebSearchTool, "execute", search):
                await scenario(w, i)
        except Exception:
            status = "FAIL"
            error = traceback.format_exc()
        state = w.repo.snapshot()
        result = dict(
            case=i,
            status=status,
            error=error,
            checks=w.checks,
            http=w.http,
            provider_searches=w.calls,
            trace=w.rt.trace,
            state_digest=fingerprint(state),
        )
        (w.path / "receipt.json").write_text(json.dumps(result, indent=2))
        (w.path / "state.json").write_text(json.dumps(state, indent=2))
        receipts.append(
            dict(
                case=i,
                status=status,
                checks=len(w.checks),
                error=error,
                state_digest=result["state_digest"],
            )
        )
        print(f"H{i:02d} {status} {len(w.checks)}", flush=True)
        if error:
            print(error[-1700:], flush=True)
        await w.close()
    (out / "summary.json").write_text(json.dumps(receipts, indent=2))
    return 0 if all(r["status"] == "PASS" for r in receipts) else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--mode", choices=("scan", "event"), default="scan")
    p.add_argument("--cases", nargs="+", type=int, help="Reproduce only specified scenario IDs; no full-suite qualification claim")
    a = p.parse_args()
    raise SystemExit(asyncio.run(run(a.out, a.mode, a.cases)))
