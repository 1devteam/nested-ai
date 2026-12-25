"""Unit tests for Nested's tenant-scoped ILE persistence adapter."""

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from backend.database.base import Base
from backend.database.models import Tenant
from backend.ile_engine.ile import AsyncILELearningRuntime, Observation, Relation
from backend.ile_engine.models import ILEObservationRecord, ILEObservationWithdrawal
from backend.ile_engine.sql_store import SQLAlchemyObservationStore


@pytest.fixture
async def ile_database():
    """Create an isolated SQLite database containing only the required tables."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(
            lambda sync_connection: Base.metadata.create_all(
                sync_connection,
                tables=[
                    Tenant.__table__,
                    ILEObservationRecord.__table__,
                    ILEObservationWithdrawal.__table__,
                ],
            )
        )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        async with session.begin():
            session.add_all(
                [
                    Tenant(id="tenant-a", name="A", slug="tenant-a", settings={}),
                    Tenant(id="tenant-b", name="B", slug="tenant-b", settings={}),
                ]
            )
    yield factory
    await engine.dispose()


def relation_observation(identity, event, group, subject, relationship, obj):
    """Build explicit symbolic evidence for a test event."""
    return Observation(
        identity=identity,
        event=event,
        evidence_group=group,
        origin="test-mechanism",
        subject=subject,
        relationship=relationship,
        object=obj,
        context=("test-context",),
        polarity="supports",
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_runtime_persists_composition_and_withdrawal_by_tenant(ile_database):
    """A reopened host store retains induction and correction without cross-tenant reads."""
    factory = ile_database
    store = SQLAlchemyObservationStore(factory, "tenant-a")
    runtime = AsyncILELearningRuntime(store)
    frame = (
        relation_observation("a1", "event-a", "group-a", "alpha", "links", "beta"),
        relation_observation("a2", "event-a", "group-a", "beta", "contains", "gamma"),
    )

    observed = await runtime.observe(frame)
    composed = Relation("alpha", ("links", "contains"), "gamma")
    assert observed.induction.find(composed) is not None

    reopened = AsyncILELearningRuntime(SQLAlchemyObservationStore(factory, "tenant-a"))
    assert (await reopened.current()).induction.find(composed) is not None
    assert (
        await AsyncILELearningRuntime(SQLAlchemyObservationStore(factory, "tenant-b")).current()
    ).ledger.observations == ()

    corrected = await reopened.withdraw("a1")
    assert corrected.induction.find(composed) is None
    assert len(corrected.ledger.observations) == 2
    assert corrected.ledger.withdrawn == ("a1",)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_invalid_frame_rolls_back_without_partial_persistence(ile_database):
    """A failed dependency check leaves the tenant ledger unchanged."""
    store = SQLAlchemyObservationStore(ile_database, "tenant-a")
    rows = (
        relation_observation("valid", "event", "group", "alpha", "links", "beta"),
        Observation(
            identity="invalid",
            event="event",
            evidence_group="group",
            origin="test-mechanism",
            subject="beta",
            relationship="contains",
            object="gamma",
            dependencies=("missing-evidence",),
            polarity="supports",
        ),
    )

    with pytest.raises(ValueError, match="unknown references"):
        await store.append_frame(rows)

    assert (await store.snapshot()).observations == ()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_withdrawal_cannot_cross_tenant_scope(ile_database):
    """A tenant-scoped adapter cannot withdraw another tenant's evidence."""
    tenant_a = SQLAlchemyObservationStore(ile_database, "tenant-a")
    await tenant_a.append_frame(
        (relation_observation("private", "event", "group", "secret", "is", "tenant-a"),)
    )
    tenant_b = SQLAlchemyObservationStore(ile_database, "tenant-b")

    with pytest.raises(ValueError, match="unknown or already withdrawn"):
        await tenant_b.withdraw("private")
    assert len((await tenant_a.snapshot()).observations) == 1
    assert (await tenant_b.snapshot()).observations == ()
