"""
Omnipath v5.0 - Main Application Entry Point
Multi-agent AI system with observability, meta-learning, and agent economy
"""

from fastapi import FastAPI, Request, status, HTTPException
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
import logging
import asyncio
import time

# Import configuration
from backend.config.settings import Settings
from backend.version import VERSION, VERSION_INFO

# Import observability
from backend.integrations.observability.telemetry import get_telemetry
from backend.integrations.observability.prometheus_metrics import (
    get_metrics,
)

# Import API routes
from backend.api.routes import (
    economy,
    performance,
    metrics,
    meta_learning,
    tenants,
    agents,
    missions,
    auth,
    approval,
    compliance_reports,
    registry,
    tags,
    risk,
    dashboard,
    policies,
    audit,
    integrations,
    scheduler as scheduler_router,
    vault as vault_router,
    campaigns as campaigns_router,
    workforces as workforces_router,
    revenue as revenue_router,
)

# Import core services
from backend.middleware.rate_limit import RateLimitMiddleware
from backend.middleware.security_headers import SecurityHeadersMiddleware

# Configure logging
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# Initialize settings
settings = Settings()

# Initialize observability
telemetry = get_telemetry()
prom_metrics = get_metrics()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application lifespan manager
    Handles startup and shutdown events
    """
    selected = getattr(app.state, "candidate_runtime", None)
    if selected is not None:
        # Native lifespan is the composition owner in both modes. The selected
        # fixture uses exactly the existing scheduler and canonical delivery;
        # no legacy background executor, Redis cash or live MCP starts here.
        from backend.agents.integration.governance_hooks import governance_hooks
        from backend.core.scheduler.scheduler_service import SchedulerService

        delivery = app.state.candidate_delivery
        configured = getattr(selected, "configured_paper", False)
        if (
            (
                settings.ENVIRONMENT not in ("development", "staging")
                if configured
                else settings.ENVIRONMENT != "development"
            )
            or getattr(selected.provider, "fixture_only", False) is not True
            or delivery is None
            or delivery.application is not selected
        ):
            raise RuntimeError("Invalid isolated canonical composition")
        if configured:
            selected.validate_storage()
            selected.validate_model()
            if not all(selected.dependency_ready(t) for t in selected.tenants):
                raise RuntimeError("Configured paper dependencies unavailable")
            await delivery.bus.connect()
        selected.enable_governance(governance_hooks)
        from backend.core.event_sourcing.event_store_impl import EventStore
        from backend.core.cqrs.cqrs_impl import MissionReadModel

        # Existing EventStore is the transaction-bound projection/read interface.
        # Do not start another CQRS command writer or legacy executor event path.
        selected.repo.event_projection = EventStore.stage_execution_events
        app.state.event_store = EventStore(selected.observer.session_factory)
        app.state.mission_read_model = MissionReadModel(app.state.event_store)
        selected.native_event_store = app.state.event_store
        schedule = SchedulerService(
            selected.observer.session_factory, None, None, candidate=selected
        )
        app.state.scheduler_service = schedule
        selected.native_scheduler = schedule
        app.state.candidate_ready = False
        task = None

        async def deliver():
            last_scan = 0.0
            while True:
                try:
                    if configured and not await asyncio.to_thread(
                        lambda: all(selected.dependency_ready(t) for t in selected.tenants)
                    ):
                        app.state.candidate_ready = False
                        await asyncio.sleep(0.5)
                        continue
                    await delivery.tick()
                    # JetStream hints stay responsive; authoritative catch-up remains
                    # periodic rather than re-observing all terminal work every 50ms.
                    if not configured or time.monotonic() - last_scan >= 2.0:
                        await delivery.recover()
                        last_scan = time.monotonic()
                    app.state.candidate_ready = True
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    app.state.candidate_ready = False
                    app.state.candidate_error = type(exc).__name__
                    logger.error("Selected delivery unavailable: %s", type(exc).__name__)
                await asyncio.sleep(0.05)

        try:
            if delivery.subscription is None:
                await delivery.connect()
            await delivery.recover()
            await schedule.start()
            task = asyncio.create_task(deliver(), name="nested-canonical-delivery")
            app.state.candidate_ready = True
            yield
        finally:
            app.state.candidate_ready = False
            await schedule.stop()
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            await delivery.bus.disconnect()
            if configured:
                selected.close_paper()
        return

    # No implicit second execution system. The unconfigured ASGI service
    # exposes identity/setup and diagnostics only, never starts live providers.
    app.state.candidate_ready = False
    logger.warning("Canonical execution composition unavailable; operations are held")
    yield


# Middleware for request metrics
async def metrics_middleware(request: Request, call_next):
    """Record HTTP request metrics"""
    start_time = time.time()

    # Process request
    response = await call_next(request)

    # Record metrics
    duration = time.time() - start_time
    prom_metrics.record_http_request(
        method=request.method,
        endpoint=request.url.path,
        status=response.status_code,
        duration_seconds=duration,
    )

    return response


# Global exception handler
async def global_exception_handler(request: Request, exc: Exception):
    """Handle uncaught exceptions gracefully"""
    logger.error(f"Unhandled exception: {exc}", exc_info=True)

    # Record error metric
    prom_metrics.record_system_error(error_type=type(exc).__name__)

    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "detail": "Internal server error",
            "error": str(exc) if settings.DEBUG else "An unexpected error occurred",
        },
    )


# Compatibility accessors resolve the request-bound canonical services,
# not a separate process-global executor/marketplace or event writer.
def get_event_store():
    from backend.core.execution.profile import current

    rt = current()
    return getattr(rt, "native_event_store", None)


def get_vault_service():
    from backend.core.execution.profile import current

    rt = current()
    return getattr(rt, "vault_service", None)


def get_mission_executor():
    raise HTTPException(503, "Mission work requires canonical admission")


def get_scheduler_service():
    from backend.core.execution.profile import current

    return getattr(current(), "native_scheduler", None)


def get_workforce_coordinator():
    raise HTTPException(503, "Workforce work requires canonical admission")


def get_revenue_agent():
    raise HTTPException(503, "Revenue work requires canonical admission")


# Health check endpoint
async def health_check(request: Request):
    """
    Health check endpoint for monitoring and load balancers
    """
    if getattr(request.app.state, "candidate_runtime", None) is not None:
        ready = getattr(request.app.state, "candidate_ready", False)
        runtime = request.app.state.candidate_runtime
        mode = "paper" if getattr(runtime, "configured_paper", False) else "fixture"
        body = {
            "status": "ok" if ready else "unavailable",
            "mode": mode,
            "canonical": True,
            "real_income_verified": False,
        }
        if mode == "paper":
            body["model_available"] = await asyncio.to_thread(runtime.model_ready)
            body["model_mode"] = "disabled" if runtime.model_disabled else "configured"
            body["bounded_native_research"] = True
            body["bounded_native_contracts"] = runtime.research_source == "fixture"
            body["bounded_public_research_reports"] = runtime.research_source != "fixture"
            body["research_source"] = runtime.research_source
            body["source_data_mode"] = (
                "fixture" if runtime.research_source == "fixture" else "actual_public_read_only"
            )
            if runtime.provider.public_source:
                body["public_source_last_read"] = runtime.provider.public_source.status()
            if getattr(runtime.provider, "website_source", None):
                body["public_website_last_read"] = runtime.provider.website_source.status()
        return JSONResponse(body, status_code=200 if ready else 503)
    return JSONResponse(
        {
            "status": "unavailable",
            "mode": "unconfigured",
            "service": settings.APP_NAME,
            "version": VERSION,
            "canonical": False,
        },
        status_code=503,
    )


# Metrics endpoint is handled by backend.api.routes.metrics router


# Version endpoint
async def get_version():
    """
    Get version information
    """
    return VERSION_INFO


# Root endpoint
async def root():
    """
    Root endpoint with API information
    """
    return {
        "service": settings.APP_NAME,
        "version": VERSION,
        "description": "Multi-agent AI system with observability and meta-learning",
        "docs": "/docs" if _is_development else None,
        "health": "/health",
        "metrics": settings.METRICS_ENDPOINT,
        "version_info": "/version",
    }


# One composition factory; selected fixture and legacy default share route definitions.
_is_development = settings.ENVIRONMENT == "development"

# Scope availability, not policy permission. Unsupported old producers are
# unreachable in selected fixture mode instead of falling through to legacy.
_SELECTED_ROUTES = frozenset(
    {
        "health_check",
        "get_version",
        "root",
        "get_me",
        "verify_token_endpoint",
        "get_agent",
        "list_agents",
        "list_specialized_agent_types",
        "list_available_tools",
        "execute_specialized_agent",
        "execute_researcher_agent",
        "execute_analyst_agent",
        "execute_developer_agent",
        "create_mission",
        "get_mission",
        "list_missions",
        "update_mission",
        "delete_mission",
        "start_mission",
        "complete_mission",
        "fail_mission",
        "cancel_mission",
        "create_job",
        "list_jobs",
        "get_job",
        "update_job",
        "delete_job",
        "pause_job",
        "resume_job",
        "trigger_job",
        "economic_history",
        "create_workforce",
        "list_workforces",
        "get_workforce",
        "run_workforce",
        "get_run_status",
        "create_lead",
        "list_leads",
        "get_lead",
        "list_deals",
        "get_revenue_dashboard",
        "run_deal_saga",
        "get_report_contract",
        "reconcile_report_contract",
        "paper_dashboard",
        "compare_report_offers",
        "draft_commercial_offer",
        "get_commercial_quote",
        "submit_commercial_quote",
        "create_campaign",
        "list_campaigns",
        "get_campaign",
        "run_campaign_post",
        "cancel_fixture_campaign",
        "compensate_fixture_campaign",
        "get_approval_request",
        "approve_request",
        "reject_request",
        "cancel_request",
        "list_approval_requests",
        "create_approval_request",
        "cleanup_expired_requests",
        "get_pending_approvals",
        "get_approval_history",
        "create_policy",
        "list_policies",
        "get_policy",
        "update_policy",
        "activate_policy",
        "deactivate_policy",
        "delete_policy",
        "get_policy_history",
        "get_policy_stats",
        "get_enforcement_history",
        "list_templates",
        "get_template",
        "get_applicable_policies",
        "create_from_template",
        "evaluate_policies",
        "test_policy",
        "detect_policy_conflicts",
        "get_agent_balances",
        "get_economy_stats",
        "get_transactions",
        "top_up_credits",
        "capability_qualification",
        "relationship_evidence",
        "source_relationship_frame",
        "source_relationship_lookup",
        "get_agent_performance",
        "get_all_agent_performance",
        "get_improvement_history",
        "get_performance_trends",
        "trigger_manual_improvement",
    }
)


def create_application(*, candidate=None, delivery=None):
    if candidate is None and settings.CANONICAL_RUNTIME_MODE == "paper":
        from backend.core.execution.profile import compose_paper

        candidate, delivery = compose_paper(settings)
    app = FastAPI(
        title=settings.APP_NAME,
        version=VERSION,
        description="Multi-agent AI system with observability, meta-learning, and agent economy",
        lifespan=lifespan,
        docs_url="/docs" if _is_development else None,
        redoc_url="/redoc" if _is_development else None,
        openapi_url="/openapi.json",
    )

    # Instrument FastAPI with OpenTelemetry
    if settings.OTEL_ENABLED:
        telemetry.instrument_fastapi(app)

    # Security headers middleware (outermost — applied to all responses)
    app.add_middleware(SecurityHeadersMiddleware)

    # CORS middleware
    # In production: only allow explicitly whitelisted origins.
    # In development: allow all origins for convenience.
    _cors_origins = ["*"] if settings.DEBUG else settings.CORS_ORIGINS
    _cors_methods = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    _cors_headers = [
        "Authorization",
        "Content-Type",
        "X-Request-ID",
        "X-Tenant-ID",
        "Accept",
        "Origin",
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_credentials=settings.CORS_ALLOW_CREDENTIALS,
        allow_methods=_cors_methods,
        allow_headers=_cors_headers,
        expose_headers=[
            "X-RateLimit-Limit-Minute",
            "X-RateLimit-Limit-Hour",
            "X-RateLimit-Remaining",
            "Retry-After",
        ],
        max_age=600,
    )

    # Rate limiting middleware
    if settings.RATE_LIMIT_ENABLED:
        logger.info(
            f"Rate limiting enabled: {settings.RATE_LIMIT_PER_MINUTE}/min, {settings.RATE_LIMIT_PER_HOUR}/hour"  # noqa: E501
        )
        app.add_middleware(RateLimitMiddleware)
    app.middleware("http")(metrics_middleware)
    app.add_exception_handler(Exception, global_exception_handler)
    app.add_api_route("/health", health_check, methods=["GET"], tags=["system"])
    app.add_api_route("/version", get_version, methods=["GET"], tags=["system"])
    app.add_api_route("/", root, methods=["GET"], tags=["system"])
    # Include API routers
    app.include_router(auth.router)
    app.include_router(tenants.router)
    app.include_router(agents.router)
    app.include_router(missions.router)
    app.include_router(economy.router)
    app.include_router(performance.router)
    app.include_router(metrics.router)

    app.include_router(meta_learning.router)
    app.include_router(approval.router)
    app.include_router(compliance_reports.router)
    app.include_router(registry.router)
    app.include_router(tags.router)
    app.include_router(risk.router)
    app.include_router(dashboard.router)
    app.include_router(policies.router)
    app.include_router(audit.router)
    app.include_router(integrations.router)
    app.include_router(scheduler_router.router)
    app.include_router(vault_router.router)
    app.include_router(campaigns_router.router)
    app.include_router(workforces_router.router)
    app.include_router(revenue_router.router)
    from backend.core.execution.profile import install

    app.state.candidate_runtime = candidate
    app.state.candidate_delivery = delivery
    app.state.candidate_ready = False
    modules = (
        auth,
        agents,
        missions,
        scheduler_router,
        workforces_router,
        campaigns_router,
        revenue_router,
        approval,
        policies,
        risk,
        economy,
        performance,
        meta_learning,
    )
    allowed = frozenset(
        (route.endpoint.__module__, route.name)
        for route in app.router.routes
        if getattr(route, "endpoint", None)
        and route.name in _SELECTED_ROUTES
        and (
            route.endpoint.__module__ in {m.__name__ for m in modules}
            or route.endpoint.__module__ == __name__
        )
    )
    if getattr(candidate, "configured_paper", False):
        allowed = allowed | frozenset(
            (route.endpoint.__module__, route.name)
            for route in app.router.routes
            if getattr(route, "endpoint", None)
            and route.endpoint.__module__ == auth.__name__
            and route.name in {"login", "refresh_token_endpoint", "logout"}
        )
    if getattr(candidate, "research_source", "fixture") != "fixture":
        # Explicit narrow qualification profile. No customer, campaign,
        # publication, market, credit top-up or arbitrary provider endpoint.
        public_routes = {
            "health_check",
            "get_version",
            "root",
            "get_me",
            "verify_token_endpoint",
            "login",
            "refresh_token_endpoint",
            "logout",
            "get_agent",
            "list_agents",
            "execute_specialized_agent",
            "execute_researcher_agent",
            "create_mission",
            "get_mission",
            "list_missions",
            "cancel_mission",
            "create_job",
            "list_jobs",
            "get_job",
            "delete_job",
            "pause_job",
            "resume_job",
            "trigger_job",
            "create_workforce",
            "list_workforces",
            "get_workforce",
            "run_workforce",
            "get_run_status",
            "get_revenue_dashboard",
            "paper_dashboard",
            "capability_qualification",
            "relationship_evidence",
            "source_relationship_frame",
            "source_relationship_lookup",
            "get_approval_request",
            "list_approval_requests",
            "get_pending_approvals",
            "approve_request",
            "reject_request",
        }
        allowed = frozenset((module, name) for module, name in allowed if name in public_routes)
    if candidate is None:
        allowed = frozenset(
            (route.endpoint.__module__, route.name)
            for route in app.router.routes
            if getattr(route, "endpoint", None)
            and route.name
            in {
                "health_check",
                "get_version",
                "root",
                "get_me",
                "verify_token_endpoint",
                "login",
                "register",
                "refresh_token_endpoint",
                "logout",
                "metrics",
            }
            and route.endpoint.__module__ in {auth.__name__, metrics.__name__, __name__}
        )
    install(app, candidate, allowed=allowed)
    return app


app = create_application()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("backend.main:app", host="0.0.0.0", port=8000, reload=settings.DEBUG)
