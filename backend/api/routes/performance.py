"""
Agent Performance & Self-Improvement API Routes
Monitor agent learning and optimization

Built with Pride for Obex Blackvault
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import func
from typing import List, Optional, Dict
from datetime import datetime, timedelta

from backend.api.routes.auth import get_current_user
from backend.core.execution.profile import require_runtime
from backend.database.session import get_db
from backend.database.models import Agent, Mission
from backend.models.domain.user import User

router = APIRouter(prefix="/api/v1/performance", tags=["performance"])


# ============================================================================
# Response Models
# ============================================================================


class AgentPerformanceMetrics(BaseModel):
    """Performance metrics for an agent"""

    agent_id: str
    agent_type: str
    total_missions: int
    successful_missions: int
    failed_missions: int
    success_rate: float
    average_duration_seconds: Optional[float] = None
    average_cost: float
    total_improvements: Optional[int] = None
    last_improvement_date: Optional[datetime] = None
    current_strategy_version: Optional[int] = None
    pending_missions: int = 0
    cost_unit: str = "USD paper fixture"
    provenance: str = "verified canonical command outcomes"


class ImprovementEvent(BaseModel):
    """Self-improvement event record"""

    improvement_id: str
    agent_id: str
    timestamp: datetime
    trigger_reason: str
    old_strategy: str
    new_strategy: str
    performance_before: Dict[str, float]
    performance_after: Optional[Dict[str, float]] = None
    improvement_type: str  # "prompt_optimization", "model_switch", "parameter_tuning"


class PerformanceTrend(BaseModel):
    """Performance trend over time"""

    agent_id: str
    date: datetime
    success_rate: float
    average_cost: float
    average_duration: float
    missions_count: int


# ============================================================================
# Helpers
# ============================================================================


def _build_performance_metrics(agent: Agent, db: Session, user: dict) -> AgentPerformanceMetrics:
    rt = require_runtime()
    state = rt.repo.tenant_snapshot(user["tenant_id"])
    rows = {
        k: r
        for k, r in state["commands"].items()
        if r["principal"] == user["user_id"]
        and (r.get("authorization") or {}).get("scope", {}).get("actor") == agent.id
        and "workforce_plan" not in r["intent"]
    }
    successful = sum(r["state"] == "succeeded" for r in rows.values())
    failed = sum(r["state"] == "failed" for r in rows.values())
    pending = sum(r["state"] not in ("succeeded", "failed", "cancelled") for r in rows.values())
    actual_cents = sum(p["cost_cents"] for p in state["proofs"].values() if p["command"] in rows)
    measured = sum(r["state"] in ("succeeded", "failed") for r in rows.values())
    return AgentPerformanceMetrics(
        agent_id=agent.id,
        agent_type=agent.type,
        total_missions=len(rows),
        successful_missions=successful,
        failed_missions=failed,
        success_rate=round(successful / measured, 4) if measured else 0,
        average_cost=round(actual_cents / 100 / len(rows), 4) if rows else 0,
        pending_missions=pending,
    )


# ============================================================================
# Endpoints
# ============================================================================


@router.get("/agents", response_model=List[AgentPerformanceMetrics])
async def get_all_agent_performance(
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Get performance metrics for all agents in the tenant.

    Returns success rates, costs, and self-improvement activity computed
    directly from the missions table.
    """
    agents: List[Agent] = db.query(Agent).filter(Agent.tenant_id == current_user["tenant_id"]).all()

    return [_build_performance_metrics(agent, db, current_user) for agent in agents]


@router.get("/agents/{agent_id}", response_model=AgentPerformanceMetrics)
async def get_agent_performance(
    agent_id: str,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Get performance metrics for a specific agent.

    Raises 404 if the agent does not exist or belongs to a different tenant.
    """
    agent: Optional[Agent] = (
        db.query(Agent)
        .filter(
            Agent.id == agent_id,
            Agent.tenant_id == current_user["tenant_id"],
        )
        .first()
    )

    if agent is None:
        raise HTTPException(
            status_code=404,
            detail=f"Agent '{agent_id}' not found",
        )

    return _build_performance_metrics(agent, db, current_user)


@router.get("/improvements", response_model=List[ImprovementEvent])
async def get_improvement_history(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    agent_id: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_runtime()
    raise HTTPException(
        503, "Verified activation/time-series evidence is not yet available through this contract"
    )


@router.get("/trends/{agent_id}", response_model=List[PerformanceTrend])
async def get_performance_trends(
    agent_id: str,
    days: int = Query(default=30, ge=1, le=365),
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_runtime()
    raise HTTPException(
        503, "Verified activation/time-series evidence is not yet available through this contract"
    )


@router.post("/trigger-improvement/{agent_id}")
async def trigger_manual_improvement(
    agent_id: str,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_runtime()
    raise HTTPException(
        503, "Verified activation/time-series evidence is not yet available through this contract"
    )
