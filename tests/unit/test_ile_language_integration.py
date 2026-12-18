"""Tests exercising the realized reciprocal source on actual Nested work methods."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from backend.agents.implementations.researcher_agent import ResearcherAgent
from backend.database import session as database_session
from backend.database.base import Base
from backend.database.models import Tenant
from backend.ile_engine import AsyncILELearningRuntime, SQLAlchemyObservationStore
from backend.ile_engine.language import interpret_for_work, prepare_work_language
from backend.ile_engine.models import ILEObservationRecord, ILEObservationWithdrawal
from backend.orchestration import mission_executor as mission_module

pytestmark = pytest.mark.unit

SOURCE = "Find 2 HVAC contractors in Dallas. Actually, make it 3. Do not contact anyone."
DIRECTIVE = "Research 3 hvac companies in Dallas. Do not contact anyone."


@pytest.fixture
async def language_store(monkeypatch):
    """Use actual host persistence with two tenants and no network dependency."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(
            lambda conn: Base.metadata.create_all(
                conn,
                tables=[
                    Tenant.__table__,
                    ILEObservationRecord.__table__,
                    ILEObservationWithdrawal.__table__,
                ],
            )
        )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory.begin() as session:
        session.add_all(
            [
                Tenant(id="tenant-a", name="A", slug="tenant-a", settings={}),
                Tenant(id="tenant-b", name="B", slug="tenant-b", settings={}),
            ]
        )
    monkeypatch.setattr(database_session, "AsyncSessionLocal", factory)
    yield factory
    await engine.dispose()


def test_reciprocal_correction_preserves_scope():
    result = interpret_for_work(SOURCE, "mission")
    assert result.source == SOURCE
    assert result.directive == DIRECTIVE
    assert result.issues == ()
    operations = {
        (name, direction)
        for name, direction, status, _ in result.operations
        if status == "accepted"
    }
    for name in ("lexicon", "quantities", "geography", "restrictions"):
        assert (name, "interpret") in operations
        assert (name, "produce") in operations


@pytest.mark.parametrize(
    "source",
    [
        "Find 2 HVAC contractors in Dallas. Do not qualify prospects.",
        "Find 2 HVAC contractors in Dallas, not Dallas.",
        "Find 2 HVAC contractors in Dallas, excluding Mars.",
        "Write a Python function.",
        "x" * 501,
    ],
)
def test_unresolved_inputs_are_not_rewritten(source):
    result = interpret_for_work(source, "mission")
    assert result.source == source
    assert result.directive is None
    assert result.prompt_context() == ""
    assert result.issues


@pytest.mark.asyncio
async def test_language_observations_are_durable_neutral_and_tenant_scoped(language_store):
    await prepare_work_language(
        SOURCE, consumer="mission", tenant_id="tenant-a", operation_id="mission-a"
    )
    result = await AsyncILELearningRuntime(
        SQLAlchemyObservationStore(language_store, "tenant-a")
    ).current()
    assert result.ledger.observations
    assert all(row.polarity == "neutral" for row in result.ledger.observations)
    assert all(row.subject != SOURCE for row in result.ledger.observations)
    assert len({row.evidence_group for row in result.ledger.observations}) == 1
    collective = result.ledger.observations[-1]
    assert collective.relationship == "reciprocal_expression"
    assert collective.object == "resolved"
    assert collective.dependencies
    assert (
        await SQLAlchemyObservationStore(language_store, "tenant-b").snapshot()
    ).observations == ()


@pytest.mark.asyncio
async def test_existing_mission_path_consumes_ile_expression(language_store, monkeypatch):
    """Guardian and Commander receive the same real expression and original goal."""
    llm = MagicMock()
    llm.ainvoke = AsyncMock(
        side_effect=[
            SimpleNamespace(
                content=json.dumps({"is_safe": True, "risk_score": 0.1, "reason": "safe"})
            ),
            SimpleNamespace(
                content=json.dumps(
                    {
                        "complexity": "simple",
                        "steps": ["research"],
                        "estimated_total_cost": 1,
                        "requires_tools": [],
                    }
                )
            ),
        ]
    )
    service = MagicMock()
    service.get_llm.return_value = llm
    monkeypatch.setattr(mission_module, "tracer", MagicMock())
    executor = mission_module.MissionExecutor(MagicMock(), AsyncMock(), service)
    executor._execute_with_specialized_agents = AsyncMock(
        return_value={"status": "SUCCESS", "output": "host output", "cost": 1}
    )
    executor._archive_mission = AsyncMock()
    executor._distribute_rewards = AsyncMock()
    monkeypatch.setattr(mission_module.governance_hooks, "on_mission_completed", AsyncMock())
    result = await executor.execute_mission("mission-a", SOURCE, "tenant-a", "user-a")
    assert result["status"] == "SUCCESS"
    assert result["output"] == "host output"
    for call in llm.ainvoke.await_args_list:
        prompt = call.args[0][-1].content
        assert SOURCE in prompt
        assert DIRECTIVE in prompt
    assert len(llm.ainvoke.await_args_list) == 2
    assert executor._execute_with_specialized_agents.await_args.args[1] == SOURCE
    assert (await SQLAlchemyObservationStore(language_store, "tenant-a").snapshot()).observations


@pytest.mark.asyncio
async def test_direct_research_consumes_expression_without_rewriting_tool_input(language_store):
    agent = object.__new__(ResearcherAgent)
    agent.agent_id = "research-a"
    agent.tenant_id = "tenant-a"
    agent.metrics = MagicMock()
    agent.llm = MagicMock()
    agent.llm.ainvoke = AsyncMock(return_value=SimpleNamespace(content="Host research result."))
    agent.web_search = MagicMock()
    agent._execute_tool_with_compliance = AsyncMock(
        return_value={
            "success": True,
            "results": [
                {"title": "Source", "url": "https://example.com", "snippet": "Supplied claims"}
            ],
        }
    )
    result = await agent.execute({"query": SOURCE})
    assert result["success"] is True
    assert result["synthesis"] == "Host research result."
    assert agent._execute_tool_with_compliance.await_args.kwargs["parameters"]["query"] == SOURCE
    prompt = agent.llm.ainvoke.await_args.args[0][-1].content
    assert SOURCE in prompt and DIRECTIVE in prompt
    assert (await SQLAlchemyObservationStore(language_store, "tenant-a").snapshot()).observations


@pytest.mark.asyncio
async def test_unavailable_store_does_not_authorize_or_deny_language(monkeypatch):
    monkeypatch.setattr(database_session, "AsyncSessionLocal", None)
    result = await prepare_work_language(
        SOURCE, consumer="mission", tenant_id="tenant-a", operation_id="mission-a"
    )
    assert result.directive == DIRECTIVE


def test_native_advisory_unavailable_preserves_reciprocal_scope(monkeypatch):
    from backend.ile_engine import language

    monkeypatch.setattr(language, "EnglishSupport", MagicMock(side_effect=OSError("not installed")))
    result = interpret_for_work(SOURCE, "mission")
    assert result.directive == DIRECTIVE
    assert ("spelling", "advisory", "unavailable", 2) in result.operations


def test_findings_consumer_uses_same_pinned_mechanisms():
    from backend.ile_engine.ile.linguistic.findings_v2 import render_findings_v2
    from backend.ile_engine.ile.linguistic.linguistic_resources import ResourceSnapshot
    from backend.ile_engine.ile.linguistic.structural_reconciliation import ReconciledCooperation

    engine = ReconciledCooperation(ResourceSnapshot.load(), None)
    meaning = engine.interpret("Find 2 HVAC contractors in Dallas. Do not contact anyone.")
    records = [
        {
            "id": "a",
            "name": "A",
            "category": "hvac contractors",
            "city": "Dallas",
            "evidence": "supplied-a",
        },
        {
            "id": "duplicate",
            "name": "A",
            "category": "hvac contractors",
            "city": "Dallas",
            "evidence": "supplied-a",
        },
        {
            "id": "b",
            "name": "B",
            "category": "hvac contractors",
            "city": "Austin",
            "evidence": "supplied-b",
        },
    ]
    result = render_findings_v2(engine, meaning, records)
    assert result.status == "partial"
    assert result.accepted == ("a",)
    assert ("duplicate", "duplicate_supplied_assertion") in result.rejected
    assert ("b", "out_of_scope") in result.rejected
    assert "Do not contact anyone." in result.text
    assert "not independently verified" in result.text
