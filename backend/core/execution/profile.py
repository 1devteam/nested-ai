"""Request-scoped connection to a candidate runtime. No default/live activation."""

from contextvars import ContextVar
from contextlib import contextmanager
from fastapi import HTTPException
from uuid import uuid4

_request = ContextVar("candidate_request", default=None)
_effect_check = ContextVar("canonical_effect_check", default=None)


@contextmanager
def bind_effect(check):
    token = _effect_check.set(check)
    try:
        yield
    finally:
        _effect_check.reset(token)


def allows_tool(name, arguments):
    check = _effect_check.get()
    return check is None or bool(check(name, arguments))


def current():
    value = _request.get()
    return value[0] if value else None


def require_runtime():
    runtime = current()
    if runtime is None:
        raise HTTPException(503, "Canonical execution runtime not configured")
    return runtime


def token():
    value = _request.get()
    return value[1] if value else None


def conflict(detail):
    raise HTTPException(409, detail)


def install(app, runtime, *, allowed=None):
    @app.middleware("http")
    async def candidate_context(request, call_next):
        # Never trust a caller to select the tenant, runtime, or provider adapter.
        # Idempotency token is scoped by authenticated principal and entry type.
        if allowed is not None:
            from starlette.routing import Match
            from starlette.responses import JSONResponse

            matches = [
                route
                for route in app.router.routes
                if route.matches(request.scope)[0] == Match.FULL
            ]
            if not matches:
                # Preserve actual router 404/405 for an unknown path/method;
                # only a known disabled capability receives unavailable.
                return await call_next(request)
            name = matches[0].name if matches else None
            owner = (
                getattr(getattr(matches[0], "endpoint", None), "__module__", None)
                if matches
                else None
            )
            if (owner, name) not in allowed:
                # Preserve the authentic identity challenge for a known API
                # operation even when its capability is unavailable. Do not
                # accept older stateless bearer identities as authorization.
                if matches and request.url.path.startswith("/api/v1/"):
                    try:
                        from backend.api.routes import auth
                        from backend.database.session import SessionLocal

                        with SessionLocal() as db:
                            await auth.get_current_user(await auth.security(request), db)
                    except HTTPException as exc:
                        return JSONResponse(
                            {"detail": exc.detail}, exc.status_code, headers=exc.headers
                        )
                    except Exception:
                        return JSONResponse({"detail": "Identity dependency unavailable"}, 503)
                return JSONResponse(
                    {"detail": "Operation outside selected canonical fixture composition"}, 503
                )
            if (
                runtime is not None
                and name != "health_check"
                and not getattr(app.state, "candidate_ready", False)
            ):
                return JSONResponse(
                    {"detail": "Selected canonical fixture composition not ready"}, 503
                )
        if (
            runtime is not None
            and getattr(runtime, "configured_paper", False)
            and request.url.path.startswith("/api/v1/")
            and name not in ("login", "refresh_token_endpoint", "logout")
        ):
            from backend.api.routes import auth
            from backend.database.session import SessionLocal
            from starlette.responses import JSONResponse

            try:
                with SessionLocal() as db:
                    user = await auth.get_current_user(await auth.security(request), db)
                if user["tenant_id"] not in runtime.tenants:
                    return JSONResponse(
                        {"detail": "Principal outside configured paper tenant scope"}, 403
                    )
            except HTTPException as exc:
                return JSONResponse({"detail": exc.detail}, exc.status_code, headers=exc.headers)
        key = request.headers.get("Idempotency-Key") or uuid4().hex
        if len(key) > 200 or not key.strip():
            from starlette.responses import JSONResponse

            return JSONResponse({"detail": "invalid idempotency key"}, 400)
        state = _request.set((runtime, key))
        try:
            return await call_next(request)
        finally:
            _request.reset(state)


# Configured composition (same existing Application and native lifecycle).
# No production activation or implicit paper bootstrap.
_search = ContextVar("canonical_paper_search", default=None)


@contextmanager
def bind_paper_search(call):
    marker = _search.set(call)
    try:
        yield
    finally:
        _search.reset(marker)


def paper_search():
    return _search.get()


def validate_paper_database(engine):
    """Shared actual database boundary for startup and explicit operator bootstrap."""
    from sqlalchemy import text
    from alembic.script import ScriptDirectory
    from alembic.config import Config
    from pathlib import Path

    if engine.dialect.name != "postgresql":
        raise RuntimeError("Explicit PostgreSQL required")
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[3] / "alembic"))
    expected = set(ScriptDirectory.from_config(cfg).get_heads())
    with engine.begin() as conn:
        actual = set(conn.execute(text("SELECT version_num FROM alembic_version")).scalars())
        role = conn.execute(
            text(
                "SELECT rolsuper,rolcreatedb,rolcreaterole,rolbypassrls FROM pg_roles "
                "WHERE rolname=current_user"
            )
        ).one()
        tables = conn.execute(
            text(
                """SELECT relname,relrowsecurity,relforcerowsecurity,
             pg_get_userbyid(relowner)=current_user FROM pg_class
             WHERE oid IN ('execution_records'::regclass,'execution_delivery_acks'::regclass)"""
            )
        ).all()
        if (
            expected != actual
            or any(role)
            or len(tables) != 2
            or any(not r[1] or not r[2] or r[3] for r in tables)
            or conn.execute(
                text("SELECT has_table_privilege(current_user,'execution_records','DELETE')")
            ).scalar()
            or conn.execute(
                text("SELECT has_table_privilege(current_user,'execution_delivery_acks','UPDATE')")
            ).scalar()
        ):
            raise RuntimeError("Canonical database role or migration boundary unavailable")


def compose_paper(settings):
    """Construct the explicit runtime. Startup validates actual dependencies."""
    import re
    import os
    from urllib.parse import urlsplit
    from backend.database import session as host
    from backend.database.models import Agent, User, Tenant
    from backend.core.execution.postgres_repository import PostgresRepository
    from backend.core.execution.application import Application
    from backend.core.execution.delivery import ExecutionDelivery
    from backend.core.event_bus.nats_bus import NATSEventBus
    from backend.integrations.llm.llm_service import LLMService
    from backend.orchestration.mission_executor import MissionExecutor
    from backend.economy.resource_marketplace import ResourceMarketplace
    from backend.core.execution.work_adapter import execute_existing_mission, perform_research
    from backend.core.execution.paper_gateway import PaperGateway
    from backend.core.execution.identity import identity

    tenants = settings.CANONICAL_TENANTS
    disabled = settings.PAPER_MODEL_MODE == "disabled"
    source_mode = settings.PAPER_RESEARCH_SOURCE
    if (source_mode != "fixture" and not disabled) or (
        source_mode == "fixture" and settings.PAPER_PUBLIC_SOURCE_PROXY
    ):
        raise RuntimeError("Public research requires explicit model-disabled source configuration")
    if (
        settings.ENVIRONMENT not in ("development", "staging")
        or settings.DEBUG
        or not tenants
        or len(tenants) > 32
        or len(set(tenants)) != len(tenants)
        or any(not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", t) for t in tenants)
        or not re.fullmatch(r"[a-z0-9_]{1,40}", settings.CANONICAL_BROKER_NAMESPACE)
        or (disabled and (settings.PAPER_MODEL_NAME or settings.PAPER_MODEL_URL))
        or (
            not disabled and not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,128}", settings.PAPER_MODEL_NAME)
        )
        or not settings.NATS_ENABLED
        or host.engine.dialect.name != "postgresql"
        or not os.getenv("JWT_SECRET_KEY")
        or len(settings.JWT_SECRET_KEY) < 32
    ):
        raise RuntimeError("Explicit restricted canonical paper configuration required")
    nats = urlsplit(settings.NATS_URL)
    if (
        nats.scheme != "nats"
        or nats.hostname not in ("127.0.0.1", "::1")
        or not nats.port
        or nats.path not in ("", "/")
        or nats.query
        or nats.fragment
    ):
        raise RuntimeError("Explicit loopback JetStream required for paper composition")
    source = None
    if source_mode != "fixture":
        from .public_source import AustinPermits

        source = AustinPermits(settings.PAPER_PUBLIC_SOURCE_PROXY)
    website = None
    documents = getattr(settings, "PAPER_PUBLIC_DOCUMENT_READ", False)
    if documents and not getattr(settings, "PAPER_PUBLIC_WEBSITE_READ", False):
        raise RuntimeError("Document research extends existing public website delegation")
    if getattr(settings, "PAPER_PUBLIC_WEBSITE_READ", False):
        if not disabled or not source:
            raise RuntimeError("Public website research requires model-disabled public profile")
        from .public_source import PublicWebsite

        website = PublicWebsite(allow_documents=documents)
    gateway = PaperGateway(
        settings.PAPER_GATEWAY_URL,
        settings.PAPER_GATEWAY_CREDENTIAL_FILE,
        tenants,
        public_source=source,
        website_source=website,
    )
    models = LLMService(
        settings,
        paper_model=None if disabled else settings.PAPER_MODEL_NAME,
        paper_url=None if disabled else settings.PAPER_MODEL_URL,
        paper_disabled=disabled,
    )
    repo = PostgresRepository(host.engine, gateway, tenants, now=0)
    import time

    # Operational worker fencing uses real epoch seconds across restarts;
    # independent offer/financial expiry retains its paper-world units.
    repo._lease_clock = lambda: int(time.time())
    repo._lease_seconds = settings.PAPER_WORK_LEASE_SECONDS
    bus = NATSEventBus(
        settings.NATS_URL,
        connect_budget=settings.NATS_CONNECT_BUDGET_SECONDS,
        max_reconnect_attempts=settings.NATS_MAX_RECONNECT_ATTEMPTS,
    )

    def lookup(t, aid):
        if t not in repo.tenants:
            return False
        with host.SessionLocal() as db:
            return bool(db.query(Agent).filter_by(tenant_id=t, id=aid).first())

    def principal(t, p):
        if t not in repo.tenants:
            return False
        with host.SessionLocal() as db:
            user = db.query(User).filter_by(tenant_id=t, id=p, is_active=True).first()
            return bool(user and user.tenant.is_active)

    marketplace = ResourceMarketplace()

    def factory():
        return MissionExecutor(marketplace, bus, models)

    async def performer(executor, t, k, p, payload):
        import asyncio

        async def scoped(query, max_results):
            if (
                not allows_tool("web_search", {"query": query, "max_results": max_results})
                or "criteria" not in payload
            ):
                return {"success": False, "error": "Search outside scoped paper work"}
            criteria = payload["criteria"]
            try:
                rows = await asyncio.to_thread(gateway.research_records, t, criteria, max_results)
                return {
                    "success": True,
                    "results": [
                        {
                            **r,
                            "title": r["name"],
                            "url": r["evidence"],
                            "snippet": (
                                "Public issued-permit assertion"
                                if source
                                else "Independently sourced paper record"
                            ),
                        }
                        for r in rows
                    ],
                }
            except Exception:
                return {"success": False, "error": "Paper source unavailable"}

        if payload.get("execution") == "ile_read_only":
            # Same independent source, effect fence and ILE Findings owner; no
            # Guardian/Commander call and no generic search or alternate model.
            results = await scoped(payload["goal"], 10)
            if not results["success"]:
                return None, {"status": "REJECTED", "pre_work_denied": "native_scope_denied"}
            rows = results["results"]
            # Scope and generation are reinterpreted by the same ILE mechanism.
            artifact = await perform_research(t, k, payload, rows)
            if artifact.get("scope_changed"):
                return None, {"status": "REJECTED", "pre_work_denied": "native_scope_denied"}
            return artifact, {
                "status": "SUCCESS" if artifact["ok"] else "FAILED",
                "mechanism": "ile_read_only",
            }
        with bind_paper_search(scoped):
            return await execute_existing_mission(executor, t, k, p, payload)

    runtime = Application(
        repo,
        gateway,
        factory,
        host.AsyncSessionLocal,
        tenants,
        lookup,
        principal_lookup=principal,
        performer=performer,
    )
    runtime.configured_paper = True
    runtime.model_disabled = disabled
    runtime.research_source = source_mode
    # Storage/broker/provider remain service prerequisites. A valid model
    # binding is required but endpoint availability is an operation resource.
    runtime.dependency_ready = gateway.ready
    runtime.model_ready = models.paper_ready
    runtime.close_paper = lambda: (gateway.close(), models.close_paper())

    def validate_model():
        # Construct actual SDK clients before reporting readiness; no model work
        # or external provider call is initiated merely by startup.
        if not disabled:
            for t in tenants:
                models.get_llm("guardian", t)

    runtime.validate_model = validate_model

    def validate_storage():
        validate_paper_database(host.engine)
        for t in tenants:
            with host.SessionLocal() as db:
                org = db.get(Tenant, t)
                if (
                    not org
                    or not org.is_active
                    or (org.settings or {}).get("fixture_governance", {}).get("mode") != "fixture"
                ):
                    raise RuntimeError("Explicit existing paper tenant required")
                config = org.settings["fixture_governance"]
                if (
                    config.get("paper_research_source", "fixture") != source_mode
                    or (source and "public_source_read" not in config.get("operations", []))
                    or (website and config.get("paper_public_website_read") is not True)
                    or (documents and config.get("paper_public_document_read") is not True)
                ):
                    raise RuntimeError("Explicit tenant research source delegation required")
            state = repo.tenant_snapshot(t)
            if identity(t, "paper:USD") not in state["books"]:
                raise RuntimeError("Explicit existing paper treasury required")
            if source and (
                any(
                    not runtime.source_intent_allowed(row["intent"])
                    for row in state["commands"].values()
                )
                or any(
                    not runtime.source_intent_allowed(row["intent"])
                    for row in state["schedules"].values()
                )
            ):
                raise RuntimeError(
                    "Public source requires isolated source-compatible paper history"
                )

    runtime.validate_storage = validate_storage
    return runtime, ExecutionDelivery(repo, runtime, bus, settings.CANONICAL_BROKER_NAMESPACE)
