"""Unit tests for Nested's tenant-scoped ILE persistence adapter."""

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from backend.database.base import Base
from backend.database.models import Tenant
from backend.ile_engine.ile import AsyncILELearningRuntime, Observation, Relation
from backend.ile_engine.models import (
    ILEObservationRecord,
    ILEObservationWithdrawal,
    ILEObservationIndex,
)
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
                    ILEObservationIndex.__table__,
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


@pytest.mark.asyncio
async def test_compact_frame_native_store_reopens_views_and_withdraws_source(ile_database):
    from sqlalchemy import select
    from backend.ile_engine.ile.frames import source_frame, ORIGIN
    from backend.ile_engine.sql_store import replay_evidence

    store = SQLAlchemyObservationStore(ile_database, "tenant-a")
    anchor = source_frame(
        "source-frame",
        "event",
        "group",
        ("command", "digest"),
        {"id": "permit", "name": "A"},
        None,
        None,
        "receipt",
    )
    result = await store.append_frame((anchor,))
    assert len(result.observations) == 5
    async with ile_database() as session:
        rows = (
            (
                await session.execute(
                    select(ILEObservationRecord).where(ILEObservationRecord.tenant_id == "tenant-a")
                )
            )
            .scalars()
            .all()
        )
        assert len(rows) == 1 and rows[0].identity == anchor.identity and rows[0].origin == ORIGIN
        sync = replay_evidence([r.payload for r in rows], [])
        assert sync.encode() == result.encode()
    reopened = SQLAlchemyObservationStore(ile_database, "tenant-a")
    assert (await reopened.snapshot()).encode() == result.encode()
    assert (
        await SQLAlchemyObservationStore(ile_database, "tenant-b").snapshot()
    ).observations == ()
    with pytest.raises(ValueError, match="source relationship frame"):
        await reopened.withdraw(anchor.identity + ":has:name")
    corrected = await AsyncILELearningRuntime(reopened).withdraw(anchor.identity)
    assert (
        corrected.induction.find(
            Relation(anchor.identity, ("source-record:has:name",), anchor.identity + ":value:name")
        )
        is None
    )
    assert corrected.ledger.withdrawn == (anchor.identity,)


@pytest.mark.asyncio
async def test_compact_source_batch_preserves_canonical_event_limit(ile_database):
    from sqlalchemy import select
    from backend.ile_engine.ile.frames import source_frame, ORIGIN

    store = SQLAlchemyObservationStore(ile_database, "tenant-a")
    frames = tuple(
        source_frame(
            f"batch:{i}",
            "event",
            "group",
            ("command", "digest"),
            {k: str(i) for k in ("id", "name", "city", "category", "evidence")},
            {f"field{j}": str(j) for j in range(10)},
            None,
            "receipt",
        )
        for i in range(10)
    )
    ledger = await store.append_frame(frames)
    assert len(ledger.observations) == 310
    async with ile_database() as session:
        stored = (
            (
                await session.execute(
                    select(ILEObservationRecord).where(ILEObservationRecord.tenant_id == "tenant-a")
                )
            )
            .scalars()
            .all()
        )
        assert len(stored) == 10 and all(r.origin == ORIGIN for r in stored)
    assert (await store.snapshot()).encode() == ledger.encode()


@pytest.mark.asyncio
async def test_selective_archive_rehydrates_competing_history_and_not_payload_noise(ile_database):
    from sqlalchemy import event
    from backend.ile_engine.memory_index import Scope
    from backend.ile_engine.ile.induction import induce_relations
    from backend.ile_engine.ile.observations import ObservationLedger
    from backend.ile_engine.ile.runtime import AsyncILELearningRuntime

    store = SQLAlchemyObservationStore(ile_database, "tenant-a")
    runtime = AsyncILELearningRuntime(store)

    def teaching(g, label):
        return tuple(
            Observation(g + str(i), g, g, "origin:" + p, s, p, o, context=(g,), polarity="supports")
            for i, (s, p, o) in enumerate(
                [(g + "a", "p", g + "b"), (g + "b", "q", g + "c"), (g + "a", label, g + "c")]
            )
        )

    teaching_a, teaching_b = teaching("a", "label"), teaching("b", "label")
    novel = teaching("novel", "unused")[:2]
    reference = ObservationLedger()
    for frame in (teaching_a, teaching_b, novel):
        reference = reference.append_frame(frame)
        await runtime.observe(frame, scope=Scope(events=(frame[0].event,)))
    noise = tuple(
        Observation(
            "noise" + str(i),
            "noise",
            "noise",
            "test",
            f"n{i}",
            "related",
            f"m{i}",
            outcome="private-test-data" * 20,
        )
        for i in range(60)
    )
    await runtime.observe(noise, scope=Scope(events=("noise",)))
    rel = Relation("novela", ("label",), "novelc")
    sql = []
    engine = ile_database.kw["bind"].sync_engine

    def track(conn, cursor, statement, params, ctx, many):
        sql.append((statement, params))

    event.listen(engine, "before_cursor_execute", track)
    try:
        found = await runtime.current(focus=rel)
    finally:
        event.remove(engine, "before_cursor_execute", track)
    assert found.induction.find(rel) == induce_relations(reference, focus=rel).find(rel)
    assert found.decoded_records == 8 and found.retained_observations == 68
    payload_queries = [(q, p) for q, p in sql if "ile_observation_records.payload" in q]
    assert len(payload_queries) == 1 and " IN (" in payload_queries[0][0]
    assert all("noise" not in str(p) for _, p in payload_queries)
    conflict = teaching("conflict", "other")
    await runtime.observe(conflict, scope=Scope(events=("conflict",)))
    contested = await runtime.current(focus=rel)
    assert contested.induction.find(rel) is None and not contested.induction.truncated
    assert contested.decoded_records == 11
    await runtime.withdraw(conflict[2].identity, scope=Scope(events=("conflict",)))
    assert (await runtime.current(focus=rel)).induction.find(rel) == found.induction.find(rel)
    foreign = AsyncILELearningRuntime(SQLAlchemyObservationStore(ile_database, "tenant-b"))
    assert (await foreign.current(focus=rel)).decoded_records == 0


@pytest.mark.asyncio
async def test_archive_missing_index_is_indeterminate_and_does_not_grant(ile_database):
    store = SQLAlchemyObservationStore(ile_database, "tenant-a")
    raw = relation_observation("unindexed", "event", "g", "A", "p", "B")
    # Simulate incomplete migration or damaged derived index; no new fact may
    # be authorized merely because the missing index concealed evidence.
    async with ile_database() as s:
        async with s.begin():
            s.add(
                ILEObservationRecord(
                    tenant_id="tenant-a",
                    identity=raw.identity,
                    event=raw.event,
                    evidence_group=raw.evidence_group,
                    origin=raw.origin,
                    payload=raw.as_dict(),
                )
            )
    p = await AsyncILELearningRuntime(store).current(focus=Relation("A", ("p",), "B"))
    assert p.induction.truncated and p.induction.find(Relation("A", ("p",), "B")) is None
    with pytest.raises(ValueError, match="index"):
        await store.snapshot()


@pytest.mark.asyncio
async def test_selected_work_limit_is_indeterminate_not_false(ile_database, monkeypatch):
    from backend.ile_engine.memory_index import Scope
    from backend.ile_engine import sql_store

    store = SQLAlchemyObservationStore(ile_database, "tenant-a")
    frame = tuple(relation_observation(str(i), "event", "group", "A", "p", "B") for i in range(4))
    await store.append_frame(frame, scope=Scope(events=("event",)))
    monkeypatch.setattr(sql_store, "MAX_WORKING_ROWS", 3)
    p = await AsyncILELearningRuntime(store).current(focus=Relation("A", ("p",), "B"))
    assert p.induction.truncated and p.decoded_records == 0
    assert len((await store.snapshot()).observations) == 4


@pytest.mark.asyncio
async def test_exact_factual_recall_without_anchor_identity(ile_database):
    from backend.ile_engine.memory_index import Scope, structure
    from backend.ile_engine.ile.frames import source_frame, frame_read

    store = SQLAlchemyObservationStore(ile_database, "tenant-a")
    records = tuple(
        source_frame(
            f"id{i}", "event", "group", (), {"name": "A", "region": v}, None, None, "receipt"
        )
        for i, v in enumerate(("TX", "AR"))
    )
    await store.append_frame(records)
    runtime = AsyncILELearningRuntime(store)
    x = await runtime.read(Scope(role_pairs=(("name", "A"), ("region", "TX"))))
    assert x.decoded_records == 1 and x.ledger.observations == (records[0],)
    assert frame_read(x.ledger.observations[0])["record"]["region"] == "TX"
    m = structure(records[0])
    assert m["roles"] == ["name", "region"] and len(m["role_keys"]) == 2 and "views" not in m
    await runtime.withdraw(records[0].identity, scope=Scope(identities=(records[0].identity,)))
    recalled = await runtime.read(Scope(role_pairs=(("name", "A"), ("region", "TX"))))
    assert recalled.ledger.withdrawn == (records[0].identity,)
    assert not (
        await runtime.read(Scope(role_pairs=(("name", "A"), ("region", "XX"))))
    ).ledger.observations
