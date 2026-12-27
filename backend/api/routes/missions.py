"""
Missions API Routes
Handles mission management and execution
Migrated to SQLAlchemy database persistence

Built with Pride for Obex Blackvault
"""

from backend.core.execution.profile import require_runtime
from fastapi import APIRouter, HTTPException, status, Query, Depends, BackgroundTasks
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any
from datetime import datetime
import uuid
import logging

from sqlalchemy.orm import Session
from backend.core.execution.profile import current, token, conflict
from backend.database import get_db
from backend.database.models import Mission, Agent
from backend.models.domain.mission import MissionStatus, MissionPriority

# Import authentication dependency
from backend.api.routes.auth import get_current_user

# Import mission executor

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/missions", tags=["missions"])


# ============================================================================
# Request/Response Models
# ============================================================================


class MissionCreate(BaseModel):
    """Schema for creating a new mission (supports both v4.5 and v5.0 formats)"""

    # v5.0 fields
    objective: Optional[str] = Field(None, min_length=1, description="Mission objective")
    agent_id: str = Field(..., description="Agent ID to execute the mission")
    priority: MissionPriority = Field(
        default=MissionPriority.NORMAL, description="Mission priority"
    )
    context: Dict[str, Any] = Field(default_factory=dict, description="Mission context")
    max_steps: int = Field(default=10, ge=1, le=100, description="Maximum execution steps")
    timeout_seconds: int = Field(default=300, ge=1, description="Execution timeout in seconds")
    budget: Optional[float] = Field(
        None,
        gt=0,
        description="Optional credit budget cap for this mission. "
        "Execution is aborted if costs exceed this value.",
    )

    # v4.5 backward compatibility fields
    command: Optional[str] = Field(None, description="[v4.5] Mission command")
    message: Optional[str] = Field(None, description="[v4.5] Mission message")
    payload: Optional[str] = Field(None, description="[v4.5] Mission payload (JSON string)")
    state: Optional[str] = Field(None, description="[v4.5] Initial state")


class MissionUpdate(BaseModel):
    """Schema for updating a mission"""

    status: Optional[MissionStatus] = None
    priority: Optional[MissionPriority] = None
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


class MissionResponse(BaseModel):
    """Mission response model"""

    id: str
    objective: str
    status: str
    priority: str
    agent_id: str
    tenant_id: str
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    steps: List[Dict[str, Any]] = []
    context: Dict[str, Any]
    max_steps: int
    timeout_seconds: int
    execution_time: Optional[float] = None
    tokens_used: int = 0
    cost: float = 0.0
    paper_cost_cents: Optional[int] = None
    budget: Optional[float] = None


# ============================================================================
# Helper Functions
# ============================================================================


def _update_agent_stats(db: Session, agent_id: str, success: bool):
    """Update agent mission statistics"""
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if agent:
        agent.total_missions += 1
        if success:
            agent.successful_missions += 1
        else:
            agent.failed_missions += 1
        agent.last_active = datetime.utcnow()
        db.commit()


# ============================================================================
# API Endpoints (ALL PROTECTED WITH AUTHENTICATION)
# ============================================================================


@router.post("", response_model=MissionResponse, status_code=status.HTTP_201_CREATED)
async def create_mission(
    mission: MissionCreate,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Create a new mission

    Creates a new mission for an agent to execute.
    Mission will be created under the authenticated user's tenant.
    Agent must belong to the same tenant.
    """
    # Verify agent exists and belongs to user's tenant
    agent = db.query(Agent).filter(Agent.id == mission.agent_id).first()

    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {mission.agent_id} not found",
        )

    # Enforce tenant isolation - can only create missions for own agents
    if agent.tenant_id != current_user["tenant_id"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: Agent belongs to different tenant",
        )

    require_runtime()
    rt = current()
    if mission.payload or mission.command or mission.state:
        raise HTTPException(422, "Legacy payload/state unsupported in candidate")
    goal = mission.objective or mission.message
    meta = dict(
        entry="mission",
        agent_id=mission.agent_id,
        priority=mission.priority.value,
        context=mission.context,
        max_steps=mission.max_steps,
        timeout_seconds=mission.timeout_seconds,
        budget=mission.budget,
    )
    key = await rt.submit(current_user, token(), goal, meta)
    return rt.mission(current_user, rt.public(key))


@router.get("/{mission_id}", response_model=MissionResponse)
async def get_mission(
    mission_id: str,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Get mission by ID

    Retrieves a specific mission's information.
    Users can only access missions in their own tenant.
    """
    require_runtime()
    return current().mission(current_user, mission_id)


@router.get("", response_model=List[MissionResponse])
async def list_missions(
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
    agent_id: Optional[str] = Query(None, description="Filter by agent ID"),
    status_filter: Optional[MissionStatus] = Query(
        None, alias="status", description="Filter by status"
    ),
    priority_filter: Optional[MissionPriority] = Query(
        None, alias="priority", description="Filter by priority"
    ),
    skip: int = Query(0, ge=0, description="Number of records to skip"),
    limit: int = Query(100, ge=1, le=1000, description="Max number of records to return"),
):
    """
    List all missions

    Returns a list of missions with optional filtering.
    Users can only see missions in their own tenant.
    """
    require_runtime()
    return current().list(
        current_user,
        agent_id,
        status_filter.value if status_filter else None,
        priority_filter.value if priority_filter else None,
        skip,
        limit,
    )


@router.put("/{mission_id}", response_model=MissionResponse)
async def update_mission(
    mission_id: str,
    mission: MissionUpdate,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Update mission

    Updates a mission's status or result.
    Users can only update missions in their own tenant.
    """
    require_runtime()
    conflict("Canonical execution cannot be overwritten through CRUD")


@router.delete("/{mission_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_mission(
    mission_id: str,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Delete mission

    Deletes a mission from the system.
    Users can only delete missions in their own tenant.
    """
    require_runtime()
    conflict("Canonical execution history is retained; cancel instead")


@router.post("/{mission_id}/start", response_model=MissionResponse)
async def start_mission(
    mission_id: str,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Start mission execution

    Begins executing a pending mission.
    Users can only start missions in their own tenant.
    """
    require_runtime()
    return current().mission(current_user, mission_id)


@router.post("/{mission_id}/complete", response_model=MissionResponse)
async def complete_mission(
    mission_id: str,
    result: Dict[str, Any],
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Complete mission execution

    Marks a mission as completed with results.
    Users can only complete missions in their own tenant.
    """
    require_runtime()
    conflict("Terminal state requires independent worker receipt")


@router.post("/{mission_id}/fail", response_model=MissionResponse)
async def fail_mission(
    mission_id: str,
    error: str,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Fail mission execution

    Marks a mission as failed with error details.
    Users can only fail missions in their own tenant.
    """
    require_runtime()
    conflict("Terminal state requires independent worker receipt")


@router.post("/{mission_id}/cancel", response_model=MissionResponse)
async def cancel_mission(
    mission_id: str,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Cancel mission execution

    Cancels a pending or running mission.
    Users can only cancel missions in their own tenant.
    """
    require_runtime()
    return current().cancel(current_user, mission_id)
