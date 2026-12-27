"""
Scheduler API — Omnipath v6.1 (The Scheduled Agent)

REST endpoints for managing scheduled agent missions.

Endpoints:
    POST   /api/v1/scheduler/jobs              — Create a new scheduled job
    GET    /api/v1/scheduler/jobs              — List all jobs for the current tenant
    GET    /api/v1/scheduler/jobs/{job_id}     — Get a single job by ID
    PUT    /api/v1/scheduler/jobs/{job_id}     — Update job metadata (name, description)
    DELETE /api/v1/scheduler/jobs/{job_id}     — Delete a job permanently
    POST   /api/v1/scheduler/jobs/{job_id}/pause   — Pause a job
    POST   /api/v1/scheduler/jobs/{job_id}/resume  — Resume a paused job
    POST   /api/v1/scheduler/jobs/{job_id}/trigger — Fire a job immediately

All endpoints require authentication.  Tenant isolation is enforced — users can
only manage jobs belonging to their own tenant.

Built with Pride for Obex Blackvault
"""

from backend.core.execution.profile import require_runtime
from fastapi import APIRouter, HTTPException, status, Depends
from pydantic import BaseModel, Field
from typing import Any, Dict, List, Optional

from backend.api.routes.auth import get_current_user
from backend.core.logging_config import get_logger

from backend.core.execution.profile import current, token, conflict

logger = get_logger(__name__)


router = APIRouter(prefix="/api/v1/scheduler", tags=["scheduler"])


# =============================================================================
# Request / Response Models
# =============================================================================


class CreateJobRequest(BaseModel):
    """Request body for creating a new scheduled job."""

    name: str = Field(..., min_length=1, max_length=255, description="Human-readable job name")
    description: Optional[str] = Field(None, description="Optional description")
    agent_id: str = Field(..., description="Agent that will execute the missions")
    trigger_type: str = Field(..., description="'cron' or 'interval'")
    cron_expression: Optional[str] = Field(
        None, description="Cron expression (required when trigger_type='cron')"
    )
    interval_seconds: Optional[int] = Field(
        None,
        ge=1,
        description="Interval in seconds (required when trigger_type='interval')",
    )
    mission_payload: Dict[str, Any] = Field(
        ...,
        description="Mission specification submitted to MissionExecutor on each trigger",
    )
    max_runs: Optional[int] = Field(
        None, ge=1, description="Maximum number of runs (None = unlimited)"
    )
    nominal_start: Optional[str] = Field(
        None, description="UTC-aware first nominal interval occurrence, catch up in order"
    )


class UpdateJobRequest(BaseModel):
    """Request body for updating job metadata."""

    name: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = None
    mission_payload: Optional[Dict[str, Any]] = None
    max_runs: Optional[int] = Field(None, ge=1)
    expected_revision: Optional[int] = Field(None, ge=1)


class JobResponse(BaseModel):
    """Serialised scheduled job."""

    id: str
    name: str
    description: Optional[str]
    tenant_id: str
    agent_id: str
    created_by: str
    trigger_type: str
    cron_expression: Optional[str]
    interval_seconds: Optional[int]
    mission_payload: Dict[str, Any]
    is_active: bool
    max_runs: Optional[int]
    run_count: int
    revision: Optional[int] = None
    strategy_history: List[Dict[str, Any]] = []
    last_run_at: Optional[str]
    next_run_at: Optional[str]
    last_run_status: Optional[str]
    last_run_mission_id: Optional[str]
    created_at: Optional[str]
    updated_at: Optional[str]


class TriggerResponse(BaseModel):
    """Response from a manual trigger."""

    job_id: str
    mission_id: str
    message: str


# =============================================================================
# Dependency: get SchedulerService from main.py module-level ref
# =============================================================================


# =============================================================================
# Endpoints
# =============================================================================


@router.post(
    "/jobs",
    response_model=JobResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new scheduled job",
)
async def create_job(
    request: CreateJobRequest,
    current_user: dict = Depends(get_current_user),
):
    """
    Create a new scheduled job for the authenticated user's tenant.

    The job will be registered with APScheduler immediately and will fire
    according to the specified trigger (cron or interval).
    """
    require_runtime()
    return await current().create_schedule(current_user, token(), request)


@router.get(
    "/jobs",
    response_model=List[JobResponse],
    summary="List all scheduled jobs for the current tenant",
)
async def list_jobs(
    active_only: bool = False,
    current_user: dict = Depends(get_current_user),
):
    """
    List all scheduled jobs belonging to the authenticated user's tenant.

    Pass ``active_only=true`` to filter out paused jobs.
    """
    require_runtime()
    return current().schedule_list(current_user, active_only)


@router.get(
    "/jobs/{job_id}",
    response_model=JobResponse,
    summary="Get a single scheduled job by ID",
)
async def get_job(
    job_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Get the details of a single scheduled job."""
    require_runtime()
    return current().schedule_view(current_user, job_id)


@router.put(
    "/jobs/{job_id}",
    response_model=JobResponse,
    summary="Update job metadata",
)
async def update_job(
    job_id: str,
    request: UpdateJobRequest,
    current_user: dict = Depends(get_current_user),
):
    """
    Update the name, description, mission_payload, or max_runs of a job.

    Trigger configuration (cron_expression / interval_seconds) cannot be
    changed after creation — delete and recreate the job instead.
    """
    require_runtime()
    if request.expected_revision is not None:
        return current().revise_strategy(current_user, job_id, request)
    conflict("Immutable candidate schedule; explicit strategic revision required")


@router.delete(
    "/jobs/{job_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a scheduled job permanently",
)
async def delete_job(
    job_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Permanently delete a scheduled job from the DB and APScheduler."""
    require_runtime()
    return current().schedule_change(current_user, job_id, False, True)


@router.post(
    "/jobs/{job_id}/pause",
    response_model=JobResponse,
    summary="Pause a scheduled job",
)
async def pause_job(
    job_id: str,
    current_user: dict = Depends(get_current_user),
):
    """
    Pause a scheduled job.

    The job record is retained in the database but removed from APScheduler.
    It can be resumed at any time via the ``/resume`` endpoint.
    """
    require_runtime()
    return current().schedule_change(current_user, job_id, False)


@router.post(
    "/jobs/{job_id}/resume",
    response_model=JobResponse,
    summary="Resume a paused scheduled job",
)
async def resume_job(
    job_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Resume a previously paused scheduled job."""
    require_runtime()
    return current().schedule_change(current_user, job_id, True)


@router.post(
    "/jobs/{job_id}/trigger",
    response_model=TriggerResponse,
    summary="Fire a job immediately (outside its schedule)",
)
async def trigger_job(
    job_id: str,
    current_user: dict = Depends(get_current_user),
):
    """
    Trigger a scheduled job to run immediately, regardless of its schedule.

    This is useful for testing a job or for one-off manual execution.
    The job's run_count is incremented and last_run_at is updated.
    """
    require_runtime()
    return current().fire(current_user, job_id, "manual", token())


@router.get("/jobs/{job_id}/economic-history")
async def economic_history(job_id: str, current_user: dict = Depends(get_current_user)):
    if not current():
        raise HTTPException(503, "Canonical economic schedule profile unavailable")
    from backend.core.execution.economic_cycle import EconomicCycle

    return EconomicCycle(current()).history(current_user, job_id)
