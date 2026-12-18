"""Tenant-scoped SQLAlchemy adapter for ILE's async evidence-store contract."""
from __future__ import annotations

import json
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.database.models import Tenant
from backend.ile_engine.ile.observations import Observation, ObservationLedger
from backend.ile_engine.models import ILEObservationRecord, ILEObservationWithdrawal

_MAX_LEDGER_BYTES = 2_000_000


class SQLAlchemyObservationStore:
    """Persist one tenant's immutable evidence history in Nested's database.

    The caller must construct this adapter with a tenant identifier obtained
    from Nested's authenticated request or execution context. This adapter
    keeps every query and mutation scoped to that identifier, but it is not an
    authentication mechanism and does not verify the observations themselves.
    PostgreSQL writes serialize on the tenant row; SQLite relies on its
    database-level writer serialization.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        tenant_id: str,
    ) -> None:
        if not isinstance(tenant_id, str) or not tenant_id or len(tenant_id) > 50:
            raise ValueError("tenant_id must be a nonempty Nested tenant identifier")
        self._session_factory = session_factory
        self._tenant_id = tenant_id

    async def _lock_tenant(self, session: AsyncSession) -> None:
        result = await session.execute(
            select(Tenant.id).where(Tenant.id == self._tenant_id).with_for_update()
        )
        if result.scalar_one_or_none() is None:
            raise ValueError("tenant does not exist")

    async def _snapshot(self, session: AsyncSession) -> ObservationLedger:
        rows = await session.execute(
            select(ILEObservationRecord.payload)
            .where(ILEObservationRecord.tenant_id == self._tenant_id)
            .order_by(ILEObservationRecord.id)
        )
        observations = [row[0] for row in rows.all()]
        withdrawals_result = await session.execute(
            select(ILEObservationWithdrawal.identity)
            .where(ILEObservationWithdrawal.tenant_id == self._tenant_id)
            .order_by(ILEObservationWithdrawal.id)
        )
        withdrawn = [row[0] for row in withdrawals_result.all()]
        canonical = json.dumps(
            {"observations": observations, "withdrawn": withdrawn},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return ObservationLedger.replay(canonical)

    async def snapshot(self) -> ObservationLedger:
        """Read and validate this tenant's complete ledger."""
        async with self._session_factory() as session:
            async with session.begin():
                await self._lock_tenant(session)
                return await self._snapshot(session)

    async def append_frame(self, rows: tuple[Observation, ...]) -> ObservationLedger:
        """Validate and atomically append a complete observation frame."""
        async with self._session_factory() as session:
            async with session.begin():
                await self._lock_tenant(session)
                current = await self._snapshot(session)
                updated = current.append_frame(rows)
                if len(updated.encode()) > _MAX_LEDGER_BYTES:
                    raise ValueError("observation ledger size bound exceeded")
                additions = updated.observations[len(current.observations):]
                session.add_all(
                    [
                        ILEObservationRecord(
                            tenant_id=self._tenant_id,
                            identity=row.identity,
                            event=row.event,
                            evidence_group=row.evidence_group,
                            origin=row.origin,
                            payload=row.as_dict(),
                        )
                        for row in additions
                    ]
                )
                await session.flush()
                return updated

    async def withdraw(self, identity: str) -> ObservationLedger:
        """Append a withdrawal marker without deleting the original evidence."""
        if not isinstance(identity, str) or not identity:
            raise ValueError("identity must be a nonempty string")
        async with self._session_factory() as session:
            async with session.begin():
                await self._lock_tenant(session)
                current = await self._snapshot(session)
                updated = current.withdraw(identity)
                if len(updated.encode()) > _MAX_LEDGER_BYTES:
                    raise ValueError("observation ledger size bound exceeded")
                session.add(
                    ILEObservationWithdrawal(tenant_id=self._tenant_id, identity=identity)
                )
                await session.flush()
                return updated
