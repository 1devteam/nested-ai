"""
Scheduler Service — Omnipath v6.1 (The Scheduled Agent)

APScheduler-backed service for managing recurring and one-off agent missions.
Integrates with the EventStore to emit scheduler lifecycle events.

Design:
  - Uses AsyncIOScheduler (APScheduler 3.x) — runs inside the FastAPI event loop.
  - Jobs are persisted in PostgreSQL via the ScheduledJob model.
  - On startup, all active jobs are loaded from the DB and re-registered with APScheduler.
  - Each job fires _trigger_job(), which creates a new mission via MissionExecutor.
  - Scheduler events (job.triggered, job.completed, job.failed) are written to EventStore.

Built with Pride for Obex Blackvault
"""

import uuid
import asyncio
from datetime import datetime
from typing import Any, Dict, List, Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from backend.core.logging_config import get_logger, LoggerMixin
from backend.database.models import ScheduledJob
from backend.ile_engine.language import MissionLanguageInput

logger = get_logger(__name__)


class SchedulerService(LoggerMixin):
    """
    Manages scheduled agent missions.

    Lifecycle:
        1. ``start()``  — called from FastAPI lifespan startup.
        2. ``stop()``   — called from FastAPI lifespan shutdown.
        3. ``create_job()``   — persists a new ScheduledJob and registers it.
        4. ``pause_job()``    — marks job inactive and removes from APScheduler.
        5. ``resume_job()``   — marks job active and re-registers with APScheduler.
        6. ``delete_job()``   — removes from DB and APScheduler.
        7. ``trigger_now()``  — fires a job immediately (outside its schedule).
        8. ``list_jobs()``    — returns all jobs for a tenant.
        9. ``get_job()``      — returns a single job by ID.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker,
        mission_executor: Any,
        event_store: Any,
        *,
        candidate=None,
    ) -> None:
        """
        Args:
            session_factory:  AsyncSessionLocal — opens per-operation sessions.
            mission_executor: MissionExecutor instance for running missions.
            event_store:      EventStore instance for lifecycle event emission.
        """
        self._session_factory = session_factory
        self._mission_executor = mission_executor
        self._event_store = event_store
        self._candidate = candidate
        self._candidate_tick_lock = asyncio.Lock()
        self._candidate_stopping = False
        self._scheduler = AsyncIOScheduler(timezone="UTC")

    # =========================================================================
    # Lifecycle
    # =========================================================================

    async def start(self) -> None:
        """
        Start the APScheduler and reload all active jobs from the database.

        Called once from the FastAPI lifespan startup handler.
        """
        self._candidate_stopping = False
        if self._candidate is None:
            raise RuntimeError("Canonical scheduler required")
        self._scheduler.start()
        if self._candidate is not None:
            # APScheduler is a wake hint; canonical persisted cursor owns nominal time.
            self._scheduler.add_job(
                self.tick_candidate,
                "interval",
                seconds=1,
                id="canonical_nominal_scan",
                max_instances=1,
                coalesce=True,
            )
            await self.tick_candidate()
        self.log_info("SchedulerService started")

    async def stop(self) -> None:
        """
        Gracefully shut down APScheduler.

        Called once from the FastAPI lifespan shutdown handler.
        """
        if self._scheduler.running:
            if self._candidate is not None:
                self._candidate_stopping = True
                self._scheduler.pause()
                # Existing scheduler owns its outstanding coroutine. Do not
                # terminate service sessions while an authorized reconciliation
                # is still reading independent settlement facts.
                async with self._candidate_tick_lock:
                    pass
            self._scheduler.shutdown(wait=False)
        self.log_info("SchedulerService stopped")

    # =========================================================================
    # Job Management
    # =========================================================================

    async def create_job(
        self,
        tenant_id: str,
        agent_id: str,
        created_by: str,
        name: str,
        trigger_type: str,
        mission_payload: Dict[str, Any],
        description: Optional[str] = None,
        cron_expression: Optional[str] = None,
        interval_seconds: Optional[int] = None,
        max_runs: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Retired direct producer; the existing canonical lifecycle owns actual work."""
        raise RuntimeError("Canonical admission/coordination is required")

    async def pause_job(self, job_id: str, tenant_id: str) -> Dict[str, Any]:
        """Retired direct producer; the existing canonical lifecycle owns actual work."""
        raise RuntimeError("Canonical admission/coordination is required")

    async def resume_job(self, job_id: str, tenant_id: str) -> Dict[str, Any]:
        """Retired direct producer; the existing canonical lifecycle owns actual work."""
        raise RuntimeError("Canonical admission/coordination is required")

    async def delete_job(self, job_id: str, tenant_id: str) -> None:
        """Retired direct producer; the existing canonical lifecycle owns actual work."""
        raise RuntimeError("Canonical admission/coordination is required")

    async def trigger_now(self, job_id: str, tenant_id: str) -> str:
        """Retired direct producer; the existing canonical lifecycle owns actual work."""
        raise RuntimeError("Canonical admission/coordination is required")

    async def list_jobs(
        self,
        tenant_id: str,
        active_only: bool = False,
    ) -> List[Dict[str, Any]]:
        """
        List all scheduled jobs for a tenant.

        Args:
            tenant_id:   Owning tenant.
            active_only: If True, return only active jobs.

        Returns:
            List of serialised job dicts.
        """
        async with self._session_factory() as session:
            query = select(ScheduledJob).where(ScheduledJob.tenant_id == tenant_id)
            if active_only:
                query = query.where(ScheduledJob.is_active.is_(True))
            query = query.order_by(ScheduledJob.created_at.desc())
            result = await session.execute(query)
            jobs = result.scalars().all()
            return [self._job_to_dict(j) for j in jobs]

    async def get_job(self, job_id: str, tenant_id: str) -> Optional[Dict[str, Any]]:
        """
        Get a single job by ID.

        Args:
            job_id:    Job identifier.
            tenant_id: Tenant guard.

        Returns:
            Serialised job dict, or None if not found.
        """
        job = await self._get_db_job(job_id, tenant_id)
        if job is None:
            return None
        return self._job_to_dict(job)

    # =========================================================================
    # Internal helpers
    # =========================================================================

    async def _reload_jobs(self) -> None:
        """Retired direct producer; the existing canonical lifecycle owns actual work."""
        raise RuntimeError("Canonical admission/coordination is required")

    def _register_job(
        self,
        job_id: str,
        trigger_type: str,
        cron_expression: Optional[str],
        interval_seconds: Optional[int],
    ) -> None:
        """Retired direct producer; the existing canonical lifecycle owns actual work."""
        raise RuntimeError("Canonical admission/coordination is required")

    async def tick_candidate(self, now=None, *, limit=32):
        """Serialize one existing scheduler's tick and graceful shutdown."""
        async with self._candidate_tick_lock:
            if self._candidate_stopping:
                return []
            return await self._tick_candidate(now, limit=limit)

    async def _tick_candidate(self, now=None, *, limit=32):
        """Bounded chronological catch-up; rejected occurrences remain pending."""
        from datetime import timezone
        from fastapi import HTTPException

        if self._candidate is None:
            raise RuntimeError("canonical candidate required")
        cutoff = now or datetime.now(timezone.utc).isoformat()
        from backend.core.execution.economic_cycle import EconomicCycle

        economic = EconomicCycle(self._candidate)
        await economic.reconcile_existing()
        results = []
        blocked = set()
        for _ in range(limit):
            due = [x for x in self._candidate.due_schedules(cutoff) if (x[0], x[1]) not in blocked]
            if not due:
                break
            t, job, p, slot = due[0]
            try:
                mission = await self._trigger_job(
                    job, tenant_id=t, owner=p, nominal_slot=slot, nominal_now=cutoff
                )
                results.append({"tenant": t, "job": job, "slot": slot, "mission": mission})
            except HTTPException as exc:
                blocked.add((t, job))
                results.append({"tenant": t, "job": job, "slot": slot, "blocked": exc.status_code})
        return results

    async def _trigger_job(
        self, job_id: str, *, tenant_id=None, owner=None, nominal_slot=None, nominal_now=None
    ) -> str:
        """
        Execute a scheduled job: create and run a mission.

        This is the callback invoked by APScheduler on each trigger.
        It is also called directly by ``trigger_now()``.

        Args:
            job_id: The ScheduledJob ID.

        Returns:
            Mission ID of the created mission.
        """
        if self._candidate is None:
            raise RuntimeError("Canonical scheduler required")
        if not all((tenant_id, owner, nominal_slot)):
            raise ValueError("Canonical occurrence requires tenant, owner and nominal slot")
        user = {"tenant_id": tenant_id, "user_id": owner}
        row = self._candidate.schedule_row(user, job_id)
        if "economic_cycle" in row["intent"]:
            from backend.core.execution.economic_cycle import EconomicCycle

            return (
                await EconomicCycle(self._candidate).fire(user, job_id, nominal_slot, nominal_now)
            )["mission_id"]
        return self._candidate.fire(
            user,
            job_id,
            "scheduled",
            nominal_slot,
            nominal_now=nominal_now,
        )["mission_id"]

    async def _get_db_job(self, job_id: str, tenant_id: str) -> Optional[ScheduledJob]:
        """Fetch a ScheduledJob from the DB, enforcing tenant isolation."""
        async with self._session_factory() as session:
            query = (
                select(ScheduledJob)
                .where(ScheduledJob.id == job_id)
                .where(ScheduledJob.tenant_id == tenant_id)
            )
            result = await session.execute(query)
            return result.scalar_one_or_none()

    async def _emit_event(
        self,
        aggregate_id: str,
        event_type: str,
        data: Dict[str, Any],
    ) -> None:
        """Emit a scheduler lifecycle event to the EventStore (non-fatal)."""
        if self._event_store is None:
            return
        try:
            await self._event_store.append(
                aggregate_id=aggregate_id,
                aggregate_type="scheduler",
                event_type=event_type,
                data=data,
            )
        except Exception as exc:
            self.log_error(
                f"Failed to emit scheduler event {event_type}: {exc}",
                exc_info=True,
            )

    @staticmethod
    def _validate_trigger(
        trigger_type: str,
        cron_expression: Optional[str],
        interval_seconds: Optional[int],
    ) -> None:
        """Validate trigger configuration before persisting."""
        if trigger_type not in ("cron", "interval"):
            raise ValueError(
                f"Invalid trigger_type '{trigger_type}'. Must be 'cron' or 'interval'."
            )
        if trigger_type == "cron":
            if not cron_expression:
                raise ValueError("cron_expression is required when trigger_type='cron'")
            # Validate the cron expression by constructing the trigger
            try:
                CronTrigger.from_crontab(cron_expression, timezone="UTC")
            except Exception as exc:
                raise ValueError(f"Invalid cron_expression '{cron_expression}': {exc}")
        else:
            if not interval_seconds or interval_seconds < 1:
                raise ValueError(
                    "interval_seconds must be a positive integer when trigger_type='interval'"
                )

    @staticmethod
    def _job_to_dict(job: ScheduledJob) -> Dict[str, Any]:
        """Serialise a ScheduledJob ORM object to a plain dict."""
        return {
            "id": job.id,
            "name": job.name,
            "description": job.description,
            "tenant_id": job.tenant_id,
            "agent_id": job.agent_id,
            "created_by": job.created_by,
            "trigger_type": job.trigger_type,
            "cron_expression": job.cron_expression,
            "interval_seconds": job.interval_seconds,
            "mission_payload": job.mission_payload,
            "is_active": job.is_active,
            "max_runs": job.max_runs,
            "run_count": job.run_count,
            "last_run_at": job.last_run_at.isoformat() if job.last_run_at else None,
            "next_run_at": job.next_run_at.isoformat() if job.next_run_at else None,
            "last_run_status": job.last_run_status,
            "last_run_mission_id": job.last_run_mission_id,
            "created_at": job.created_at.isoformat() if job.created_at else None,
            "updated_at": job.updated_at.isoformat() if job.updated_at else None,
        }
