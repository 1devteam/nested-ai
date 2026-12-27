"""
Campaigns API Routes — Omnipath v2 Phase 3 (v6.2)

Provides endpoints for managing autonomous social media posting campaigns.
A campaign is a series of posts published by an agent on a target platform,
driven by the SocialMediaPostingSaga.

Endpoints:
    POST   /api/v1/campaigns           — Create and launch a campaign.
    GET    /api/v1/campaigns           — List campaigns for the current tenant.
    GET    /api/v1/campaigns/{id}      — Get campaign details and post history.
    POST   /api/v1/campaigns/{id}/run  — Trigger the next post in a campaign.

Built with Pride for Obex Blackvault
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from backend.core.execution.profile import require_runtime
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from backend.core.execution.profile import current, token
from backend.api.routes.auth import get_current_user
from backend.core.logging_config import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/campaigns", tags=["campaigns"])


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------


class CreateCampaignRequest(BaseModel):
    """Request body for creating a new campaign."""

    name: str = Field(..., min_length=1, max_length=200, description="Campaign name")
    platform: str = Field(
        ...,
        description="Target platform: twitter | reddit | linkedin",
        pattern="^(twitter|reddit|linkedin)$",
    )
    brief: str = Field(
        ...,
        min_length=10,
        max_length=2_000,
        description="Content brief for the LLM drafter",
    )
    agent_id: str = Field(..., description="Agent ID that will execute the campaign")
    total_posts: int = Field(
        default=1,
        ge=1,
        le=30,
        description="Total number of posts in the campaign",
    )
    post_interval_hours: float = Field(
        default=24.0,
        ge=0.1,
        le=168.0,
        description="Hours between posts (default 24h)",
    )
    auto_schedule: bool = Field(
        default=False,
        description="Automatically schedule subsequent posts",
    )
    report_run_id: Optional[str] = None
    content_mode: Optional[str] = Field(None, pattern="^aggregate_summary$")


class CampaignResponse(BaseModel):
    """Campaign summary response."""

    id: str
    name: str
    platform: str
    brief: str
    agent_id: str
    tenant_id: str
    total_posts: int
    posts_published: int
    status: str
    created_at: str
    last_post_at: Optional[str] = None
    fixture_posts_published: Optional[int] = None
    draft: Optional[Dict[str, Any]] = None
    fixture_publication: Optional[Dict[str, Any]] = None
    fixture_removed: Optional[bool] = None
    publication_command: Optional[str] = None


class CampaignRunRequest(BaseModel):
    approved_draft_digest: Optional[str] = None
    fixture_only: bool = False


class RunCampaignResponse(BaseModel):
    """Response from triggering a campaign post."""

    campaign_id: str
    post_index: int
    success: bool
    simulated: bool
    post_id: Optional[str] = None
    message: str
    publication_command: Optional[str] = None


# ---------------------------------------------------------------------------
# Dependency helpers
# ---------------------------------------------------------------------------


def _get_current_user_id(user: dict = Depends(get_current_user)) -> str:
    return user["user_id"]


def _get_tenant_id(user: dict = Depends(get_current_user)) -> str:
    return user["tenant_id"]


def _get_saga_orchestrator(request: Request) -> Any:
    """Get the SagaOrchestrator from app.state."""
    orchestrator = getattr(request.app.state, "saga_orchestrator", None)
    if orchestrator is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SagaOrchestrator not available",
        )
    return orchestrator


def _get_tool_bridge(request: Request) -> Any:
    """Get the MCPToolBridge from app.state."""
    from backend.integrations.mcp.tool_bridge import get_mcp_tool_bridge

    return get_mcp_tool_bridge()


# ---------------------------------------------------------------------------
# In-memory campaign store (Redis-backed in production via EventStore replay)
# ---------------------------------------------------------------------------
# Campaigns are stored in the EventStore as events. This in-memory dict is a
# read model rebuilt from events at startup. For Phase 3, we use a simple
# dict; Phase 4 will add a proper CQRS read model.

_campaigns: Dict[str, Dict[str, Any]] = {}


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post("", response_model=CampaignResponse, status_code=status.HTTP_201_CREATED)
async def create_campaign(
    body: CreateCampaignRequest,
    request: Request,
    user_id: str = Depends(_get_current_user_id),
    tenant_id: str = Depends(_get_tenant_id),
) -> CampaignResponse:
    """
    Create a new social media posting campaign.

    The campaign is registered in the EventStore and the first post
    is queued for execution. Subsequent posts are scheduled automatically
    if ``auto_schedule`` is True.
    """
    require_runtime()
    from backend.core.execution.campaign_application import CampaignApplication

    return CampaignResponse(
        **await CampaignApplication(current()).create(
            {"tenant_id": tenant_id, "user_id": user_id}, token(), body
        )
    )


@router.get("", response_model=List[CampaignResponse])
async def list_campaigns(
    request: Request,
    tenant_id: str = Depends(_get_tenant_id),
    user_id: str = Depends(_get_current_user_id),
) -> List[CampaignResponse]:
    """List all campaigns for the current tenant."""
    require_runtime()
    from backend.core.execution.campaign_application import CampaignApplication

    return [
        CampaignResponse(**r)
        for r in CampaignApplication(current()).list({"tenant_id": tenant_id, "user_id": user_id})
    ]


@router.get("/{campaign_id}", response_model=CampaignResponse)
async def get_campaign(
    campaign_id: str,
    request: Request,
    tenant_id: str = Depends(_get_tenant_id),
    user_id: str = Depends(_get_current_user_id),
) -> CampaignResponse:
    """Get campaign details by ID."""
    require_runtime()
    from backend.core.execution.campaign_application import CampaignApplication

    return CampaignResponse(
        **CampaignApplication(current()).view(
            {"tenant_id": tenant_id, "user_id": user_id}, campaign_id
        )
    )


@router.post("/{campaign_id}/run", response_model=RunCampaignResponse)
async def run_campaign_post(
    campaign_id: str,
    request: Request,
    user_id: str = Depends(_get_current_user_id),
    tenant_id: str = Depends(_get_tenant_id),
    body: Optional[CampaignRunRequest] = None,
) -> RunCampaignResponse:
    """
    Trigger the next post in a campaign via the SocialMediaPostingSaga.

    This endpoint executes one post synchronously and returns the result.
    For scheduled campaigns, the SchedulerService calls this internally.
    """
    require_runtime()
    if body is None:
        raise HTTPException(422, "Explicit fixture-only approval required")
    from backend.core.execution.campaign_application import CampaignApplication

    return RunCampaignResponse(
        **await CampaignApplication(current()).publish(
            {"tenant_id": tenant_id, "user_id": user_id},
            campaign_id,
            body.approved_draft_digest,
            body.fixture_only,
        )
    )


@router.post("/{campaign_id}/cancel")
async def cancel_fixture_campaign(campaign_id: str, user=Depends(get_current_user)):
    if not current():
        raise HTTPException(503, "Canonical campaign profile unavailable")
    from backend.core.execution.campaign_application import CampaignApplication

    return CampaignApplication(current()).cancel(user, campaign_id)


@router.post("/{campaign_id}/compensate")
async def compensate_fixture_campaign(
    campaign_id: str, body: CampaignRunRequest, user=Depends(get_current_user)
):
    if not current():
        raise HTTPException(503, "Canonical campaign profile unavailable")
    from backend.core.execution.campaign_application import CampaignApplication

    return CampaignApplication(current()).compensate(user, campaign_id, body.fixture_only)
