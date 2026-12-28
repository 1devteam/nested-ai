"""One tenant's immutable archive, with selective reconstruction from its index."""

from __future__ import annotations
import json
from dataclasses import dataclass
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.exc import OperationalError
from backend.database.models import Tenant
from backend.ile_engine.ile.observations import Observation, ObservationLedger
from backend.ile_engine.ile.frames import expand, MARKER, ORIGIN
from backend.ile_engine.ile.induction import _RuleWorkExhausted, _InductionWorkExhausted
from backend.ile_engine.models import (
    ILEObservationRecord as Record,
    ILEObservationWithdrawal as Withdrawal,
    ILEObservationIndex as Metadata,
)
from backend.ile_engine.memory_index import (
    Catalog,
    Scope,
    Projection,
    MemoryPressure,
    decode_observation,
    structure,
    MAX_ARCHIVE_ROWS,
    MAX_ARCHIVE_BYTES,
    MAX_CATALOG_VIEWS,
    MAX_CATALOG_BYTES,
    MAX_WORKING_ROWS,
    MAX_WORKING_BYTES,
)

_MAX_LEDGER_BYTES = MAX_WORKING_BYTES


def replay_evidence(observations, withdrawn):
    # Explicit compatibility/full replay for bounded detached ledgers.
    ledger = ObservationLedger(
        tuple(expand(tuple(decode_observation(x) for x in observations))), tuple(withdrawn)
    )
    return ObservationLedger.replay(ledger.encode())


@dataclass(frozen=True)
class HistoricalEntries:
    """Exact original entries for equality checks, not a causal ledger or proof."""

    observations: tuple
    withdrawn: tuple


def historical_entries(conn, tenant, identities):
    ids = tuple(dict.fromkeys(identities))
    if len(ids) > 256 or any(not isinstance(i, str) or not i or len(i) > 256 for i in ids):
        raise ValueError("invalid historical identity lookup")
    if not ids:
        return HistoricalEntries((), ())
    selected = conn.execute(
        select(Record.identity, Record.payload, Metadata.structure)
        .outerjoin(
            Metadata,
            (Metadata.tenant_id == Record.tenant_id) & (Metadata.identity == Record.identity),
        )
        .where(Record.tenant_id == tenant, Record.identity.in_(ids))
        .order_by(Record.id)
    )
    rows = []
    for key, payload, meta in selected:
        row = decode_observation(payload)
        if row.identity != key or structure(row) != meta:
            raise ValueError("historic archive index differs from original evidence")
        rows.append(row)
    withdrawn = (
        conn.execute(
            select(Withdrawal.identity)
            .where(Withdrawal.tenant_id == tenant, Withdrawal.identity.in_(ids))
            .order_by(Withdrawal.id)
        )
        .scalars()
        .all()
    )
    return HistoricalEntries(tuple(rows), tuple(withdrawn))


def catalog(conn, tenant):
    records = conn.execute(
        select(Record.identity, Metadata.structure)
        .outerjoin(
            Metadata,
            (Metadata.tenant_id == Record.tenant_id) & (Metadata.identity == Record.identity),
        )
        .where(Record.tenant_id == tenant)
        .order_by(Record.id)
        .limit(MAX_ARCHIVE_ROWS + 1)
    )
    # Bound accumulation independent of physical payload bytes.
    rows = []
    for row in records:
        rows.append(row)
        if len(rows) > MAX_ARCHIVE_ROWS:
            raise MemoryPressure("archive row limit exceeded")
    withdrawn = (
        conn.execute(
            select(Withdrawal.identity)
            .where(Withdrawal.tenant_id == tenant)
            .order_by(Withdrawal.id)
        )
        .scalars()
        .all()
    )
    return Catalog(rows, withdrawn)


def payloads(conn, tenant, keys):
    result = {}
    for i in range(0, len(keys), 500):
        batch = keys[i : i + 500]
        for key, p in conn.execute(
            select(Record.identity, Record.payload).where(
                Record.tenant_id == tenant, Record.identity.in_(batch)
            )
        ):
            result[key] = p
    return result


def projection(conn, tenant, *, scopes=(), focuses=(), audit=False, policy=None, cat=None):
    try:
        cat = cat or catalog(conn, tenant)
        kwargs = {"policy": policy} if policy is not None else {}
        ids = cat.choose(scopes, focuses, all_rows=audit, **kwargs)
        if not audit and len(ids) > MAX_WORKING_ROWS:
            raise MemoryPressure("selected observation count exceeded")
        keys = cat.hydration_keys(ids)
        return cat.hydrate(ids, payloads(conn, tenant, keys), audit=audit)
    except (ValueError, AssertionError, _RuleWorkExhausted, _InductionWorkExhausted):
        if focuses:
            return (
                cat.empty_hold()
                if cat is not None
                else Projection(ObservationLedger(), 0, 0, 0, 0, 0, True)
            )
        raise


def committed_evidence(connection, tenant, *, scopes=(), focuses=()):
    """Caller owns repeatable-read transaction. No silent partial proof."""
    if (
        connection.execute(select(Tenant.id).where(Tenant.id == tenant)).scalar_one_or_none()
        is None
    ):
        return None
    p = projection(
        connection, tenant, scopes=scopes, focuses=focuses, audit=not scopes and not focuses
    )
    return p if focuses else p.ledger


def locked_evidence(connection, tenant, *, scopes=(), focuses=()):
    try:
        with connection.begin_nested():
            owner = connection.execute(
                text("SELECT id FROM tenants WHERE id=:tenant FOR NO KEY UPDATE NOWAIT"),
                {"tenant": tenant},
            ).scalar_one_or_none()
            if owner is None:
                return None
            p = projection(
                connection, tenant, scopes=scopes, focuses=focuses, audit=not scopes and not focuses
            )
            return p if focuses else p.ledger
    except OperationalError:
        return None


def archive_status(connection, tenant):
    if (
        connection.execute(select(Tenant.id).where(Tenant.id == tenant)).scalar_one_or_none()
        is None
    ):
        raise ValueError("missing evidence owner")
    c = catalog(connection, tenant)
    # Native source batches reserve actual canonical rows and archive storage;
    # unrelated reconstructible views do not exhaust this durable budget.
    return {
        "status": (
            "ready"
            if len(c.records) <= MAX_ARCHIVE_ROWS - 256
            and c.raw_bytes <= MAX_ARCHIVE_BYTES - 2_000_000
            and len(c.rows) <= MAX_CATALOG_VIEWS - 512
            and c.index_bytes <= MAX_CATALOG_BYTES - 524288
            else "capacity_hold"
        ),
        "observations": len(c.rows),
        "stored_observations": len(c.records),
        "bytes": c.raw_bytes,
        "row_limit": MAX_ARCHIVE_ROWS,
        "byte_limit": MAX_ARCHIVE_BYTES,
        "index_bytes": c.index_bytes,
        "index_byte_limit": MAX_CATALOG_BYTES,
        "working_row_limit": MAX_WORKING_ROWS,
        "working_byte_limit": MAX_WORKING_BYTES,
        "retains_history": True,
    }


class SQLAlchemyObservationStore:
    """All reads, writes and index materialization share source ownership and tenant lock."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession], tenant_id: str):
        if not isinstance(tenant_id, str) or not tenant_id or len(tenant_id) > 50:
            raise ValueError("tenant_id must be a nonempty Nested tenant identifier")
        self._session_factory = session_factory
        self._tenant_id = tenant_id

    async def _lock_tenant(self, session, *, write=False):
        if write and session.bind.dialect.name == "sqlite":
            await session.execute(text("BEGIN IMMEDIATE"))
        result = await session.execute(
            select(Tenant.id).where(Tenant.id == self._tenant_id).with_for_update(key_share=True)
        )
        if result.scalar_one_or_none() is None:
            raise ValueError("tenant does not exist")

    async def _read_transaction(self, session):
        if session.bind.dialect.name == "postgresql":
            await session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
            if (
                await session.execute(select(Tenant.id).where(Tenant.id == self._tenant_id))
            ).scalar_one_or_none() is None:
                raise ValueError("tenant does not exist")
        else:
            await self._lock_tenant(session)

    async def select_evidence(self, *, scopes=(), focuses=(), audit=False, policy=None):
        async with self._session_factory() as session:
            async with session.begin():
                await self._read_transaction(session)
                return await session.run_sync(
                    lambda s: projection(
                        s.connection(),
                        self._tenant_id,
                        scopes=scopes,
                        focuses=focuses,
                        audit=audit,
                        policy=policy,
                    )
                )

    async def read_historical_entries(self, identities):
        """Bounded original-row lookup for existing historical evidence equality.
        Never used to qualify or infer: missing/virtual refs are absent.
        """
        async with self._session_factory() as session:
            async with session.begin():
                await self._read_transaction(session)
                return await session.run_sync(
                    lambda s: historical_entries(s.connection(), self._tenant_id, identities)
                )

    async def snapshot(self):
        """Explicit complete historic audit, not a working proof."""
        return (await self.select_evidence(audit=True)).ledger

    async def append_frame(self, rows: tuple[Observation, ...], *, scope=None):
        if (
            type(rows) is not tuple
            or not rows
            or len(rows) > 256
            or any(not isinstance(r, Observation) for r in rows)
        ):
            raise ValueError("invalid or oversized observation frame")
        if len({r.identity for r in rows}) != len(rows) or any(
            r.event != rows[0].event for r in rows
        ):
            raise ValueError("frame identities must be unique and share one event")
        if any(r.origin == ORIGIN and r.relationship != MARKER for r in rows):
            raise ValueError("source frame views are not independently persisted")
        async with self._session_factory() as session:
            async with session.begin():
                await self._lock_tenant(session, write=True)
                c = await session.run_sync(lambda s: catalog(s.connection(), self._tenant_id))
                known = set(c.owner)
                pending = list(rows)
                additions = []
                # Validate raw incoming event against complete historic identity
                # metadata; no reconstruction of unrelated stored payloads.
                while pending:
                    ready = next(
                        (r for r in pending if set(r.dependencies + r.contradictions) <= known),
                        None,
                    )
                    if ready is None:
                        raise ValueError("frame contains unknown references or a dependency cycle")
                    for view in expand((ready,)):
                        if (
                            view.identity in known
                            or len(view.encode()) > 16384
                            or not set(view.dependencies + view.contradictions) <= known
                        ):
                            raise ValueError("duplicate observation identity or invalid evidence")
                        known.add(view.identity)
                    additions.append((ready, structure(ready)))
                    pending.remove(ready)
                if (
                    len(c.records) + len(additions) > MAX_ARCHIVE_ROWS
                    or len(known) > MAX_CATALOG_VIEWS
                    or c.raw_bytes + sum(m["bytes"] for _, m in additions) > MAX_ARCHIVE_BYTES
                    or c.index_bytes
                    + sum(
                        len(json.dumps(m, sort_keys=True, separators=(",", ":")).encode())
                        for _, m in additions
                    )
                    > MAX_CATALOG_BYTES
                ):
                    raise MemoryPressure("archive capacity exceeded")
                session.add_all(
                    [
                        Record(
                            tenant_id=self._tenant_id,
                            identity=r.identity,
                            event=r.event,
                            evidence_group=r.evidence_group,
                            origin=r.origin,
                            payload=r.as_dict(),
                        )
                        for r, _ in additions
                    ]
                )
                await session.flush()
                session.add_all(
                    [
                        Metadata(tenant_id=self._tenant_id, identity=r.identity, structure=m)
                        for r, m in additions
                    ]
                )
                await session.flush()
                if scope is None:
                    return (
                        await session.run_sync(
                            lambda s: projection(s.connection(), self._tenant_id, audit=True)
                        )
                    ).ledger
                # Return the scoped new/current evidence atomically. Append
                # itself does not depend on global induction capacity.
                return (
                    await session.run_sync(
                        lambda s: projection(
                            s.connection(),
                            self._tenant_id,
                            scopes=(
                                scope,
                                Scope(identities=tuple(r.identity for r, _ in additions)),
                            ),
                        )
                    )
                ).ledger

    async def withdraw(self, identity, *, scope=None):
        if not isinstance(identity, str) or not identity:
            raise ValueError("identity must be a nonempty string")
        async with self._session_factory() as session:
            async with session.begin():
                await self._lock_tenant(session, write=True)
                c = await session.run_sync(lambda s: catalog(s.connection(), self._tenant_id))
                if identity in c.owner and c.owner[identity] != identity:
                    raise ValueError("withdraw the source relationship frame, not its virtual view")
                if identity not in c.records or identity in c.withdrawn:
                    raise ValueError("unknown or already withdrawn evidence")
                # Independently rebind the actual source before correction.
                await session.run_sync(
                    lambda s: projection(
                        s.connection(),
                        self._tenant_id,
                        scopes=(Scope(identities=(identity,)),),
                        cat=c,
                    )
                )
                session.add(Withdrawal(tenant_id=self._tenant_id, identity=identity))
                await session.flush()
                return (
                    await session.run_sync(
                        lambda s: projection(
                            s.connection(),
                            self._tenant_id,
                            scopes=(
                                (scope, Scope(identities=(identity,))) if scope is not None else ()
                            ),
                            audit=scope is None,
                        )
                    )
                ).ledger
