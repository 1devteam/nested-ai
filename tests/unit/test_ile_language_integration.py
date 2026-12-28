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
from backend.ile_engine.models import (
    ILEObservationRecord,
    ILEObservationWithdrawal,
    ILEObservationIndex,
)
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
                    ILEObservationIndex.__table__,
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


@pytest.mark.asyncio
@pytest.mark.parametrize("lane", ["standard", "swarm"])
async def test_mission_step_consumers_preserve_host_contract(language_store, monkeypatch, lane):
    """Real execution methods consume ILE without replacing actions or result types."""
    llm = MagicMock()
    llm.ainvoke = AsyncMock(return_value=SimpleNamespace(content="worker result"))
    service = MagicMock()
    service.get_llm_by_model.return_value = llm
    marketplace = AsyncMock()
    monkeypatch.setattr(mission_module, "tracer", MagicMock())
    executor = mission_module.MissionExecutor(marketplace, AsyncMock(), service)
    run = executor._execute_with_agents if lane == "standard" else executor._execute_with_swarm
    result = await run("mission-a", {"steps": [SOURCE]}, "tenant-a")
    assert result["status"] == "SUCCESS"
    assert result["output"] == "worker result"
    assert result["cost"] == (1.0 if lane == "standard" else 0.5)
    prompt = llm.ainvoke.await_args.args[0][-1].content
    assert prompt.startswith(SOURCE)
    assert DIRECTIVE in prompt
    assert marketplace.charge.await_count == 1
    rows = (await SQLAlchemyObservationStore(language_store, "tenant-a").snapshot()).observations
    expected = "nested:mission_step" if lane == "standard" else "nested:swarm_step"
    assert rows and all(row.origin == expected and row.polarity == "neutral" for row in rows)
    assert all("mission-a" in row.context for row in rows)
    assert not (
        await SQLAlchemyObservationStore(language_store, "tenant-b").snapshot()
    ).observations


@pytest.mark.asyncio
async def test_reasoning_workflow_executes_scoped_steps(language_store):
    """Run the actual graph through a retry and a second unresolved step."""
    from langchain_core.messages import AIMessage
    from backend.agents.workflows.reasoning_graph import ReasoningWorkflow

    unsupported = "Write a Python function."
    llm = MagicMock()
    llm.ainvoke = AsyncMock(
        side_effect=[
            AIMessage(content=f"1. {SOURCE}\n2. {unsupported}"),
            AIMessage(content="first attempt"),
            AIMessage(content="reflection"),
            AIMessage(content="RETRY"),
            AIMessage(content="second attempt"),
            AIMessage(content="reflection"),
            AIMessage(content="NEXT_STEP"),
            AIMessage(content="unsupported work result"),
            AIMessage(content="reflection"),
            AIMessage(content="final answer"),
        ]
    )
    workflow = ReasoningWorkflow(llm, max_iterations=4, tenant_id="tenant-a")
    result = await workflow.run("Original objective")
    assert result["objective"] == "Original objective"
    assert result["plan"] == [f"1. {SOURCE}", f"2. {unsupported}"]
    assert result["iterations"] == 3
    assert result["final_answer"] == "final answer"
    assert result["step_results"][0] == {"step": f"1. {SOURCE}", "execution": "second attempt"}
    for index in (1, 4):
        prompt = llm.ainvoke.await_args_list[index].args[0][-1].content
        assert f"1. {SOURCE}" in prompt and DIRECTIVE in prompt
    prompt = llm.ainvoke.await_args_list[7].args[0][-1].content
    assert f"2. {unsupported}" in prompt and "ILE bounded interpretation" not in prompt
    rows = (await SQLAlchemyObservationStore(language_store, "tenant-a").snapshot()).observations
    collective = [row for row in rows if row.relationship == "reciprocal_expression"]
    assert len(collective) == 3
    assert [row.object for row in collective] == ["resolved", "resolved", "unresolved"]
    assert len({row.context for row in collective}) == 1
    assert all(row.origin == "nested:reasoning_step" and row.polarity == "neutral" for row in rows)


@pytest.mark.asyncio
@pytest.mark.parametrize("specification", [SOURCE, "Write a Python function."])
async def test_developer_specification_keeps_code_contract(language_store, specification):
    from backend.agents.implementations.researcher_agent import DeveloperAgent

    agent = object.__new__(DeveloperAgent)
    agent.agent_id = "developer-a"
    agent.tenant_id = "tenant-a"
    agent.metrics = MagicMock()
    agent.llm = MagicMock()
    agent.llm.ainvoke = AsyncMock(return_value=SimpleNamespace(content="print('example')"))
    agent.python_executor = MagicMock()
    agent._execute_tool_with_compliance = AsyncMock(return_value={"success": True})
    result = await agent.execute({"specification": specification})
    assert result == {
        "success": True,
        "code": "print('example')",
        "test_result": {"success": True},
    }
    prompt = agent.llm.ainvoke.await_args.args[0][-1].content
    assert specification in prompt
    assert (DIRECTIVE in prompt) == (specification == SOURCE)
    call = agent._execute_tool_with_compliance.await_args.kwargs
    assert call["parameters"] == {"code": "print('example')"}
    assert call["mission_payload"]["specification"] == specification
    rows = (await SQLAlchemyObservationStore(language_store, "tenant-a").snapshot()).observations
    assert rows and all(
        row.origin == "nested:developer" and row.polarity == "neutral" for row in rows
    )


def _mission_host(monkeypatch, llm):
    """Use actual mission owners; isolate external model and execution effects."""
    service = MagicMock()
    service.get_llm.return_value = llm
    monkeypatch.setattr(mission_module, "tracer", MagicMock())
    executor = mission_module.MissionExecutor(MagicMock(), AsyncMock(), service)
    executor._execute_with_specialized_agents = AsyncMock(
        return_value={"status": "SUCCESS", "output": "opaque prior output", "cost": 1}
    )
    executor._archive_mission = AsyncMock()
    executor._distribute_rewards = AsyncMock()
    monkeypatch.setattr(mission_module.governance_hooks, "on_mission_completed", AsyncMock())
    return executor, service


def _mission_model_responses():
    return [
        SimpleNamespace(content=json.dumps({"is_safe": True, "risk_score": 0, "reason": "safe"})),
        SimpleNamespace(
            content=json.dumps(
                {"complexity": "simple", "steps": ["research"], "estimated_total_cost": 1}
            )
        ),
    ]


@pytest.mark.asyncio
async def test_workforce_route_realizes_parent_and_child_scope(language_store, monkeypatch):
    """Exercise request dispatch, actual coordinator and mission planning, and readback."""
    from hashlib import sha256

    from fastapi import BackgroundTasks, HTTPException
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from backend.api.routes import workforces
    from backend.database.models import User, Agent, Workforce, WorkforceMember
    from backend.orchestration.workforce_coordinator import WorkforceCoordinator

    first_goal = "Find 1 HVAC company in Dallas."
    plan = {
        "sub_missions": [
            {"role": "researcher", "goal": first_goal, "depends_on": []},
            {"role": "analyst", "goal": SOURCE, "depends_on": [0]},
        ]
    }
    llm = MagicMock()
    llm.ainvoke = AsyncMock(
        side_effect=[
            SimpleNamespace(content=json.dumps(plan)),
            *_mission_model_responses(),
            *_mission_model_responses(),
            SimpleNamespace(content="combined report"),
        ]
    )
    executor, service = _mission_host(monkeypatch, llm)
    coordinator = WorkforceCoordinator(service, executor, None, MagicMock())
    monkeypatch.setattr(workforces, "_get_workforce_coordinator", lambda: coordinator)
    sync_engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(
        sync_engine,
        tables=[
            Tenant.__table__,
            User.__table__,
            Agent.__table__,
            Workforce.__table__,
            WorkforceMember.__table__,
        ],
    )
    factory = sessionmaker(sync_engine)
    monkeypatch.setattr(workforces, "SessionLocal", factory)
    user = {"tenant_id": "tenant-a", "user_id": "user-a"}
    try:
        with factory() as db:
            wf = await workforces.create_workforce(
                workforces.WorkforceCreate(
                    name="team", roles=[{"role": "researcher"}, {"role": "analyst"}]
                ),
                current_user=user,
                db=db,
            )
            tasks = BackgroundTasks()
            dispatch = await workforces.run_workforce(
                wf.id, workforces.WorkforceRunRequest(goal=SOURCE), tasks, user, db
            )
        # Execute after releasing the original request session.
        await tasks()
        result = await workforces.get_run_status(wf.id, dispatch["run_id"], user)
        assert result["run_id"] == dispatch["run_id"]
        assert result["status"] == "completed" and result["final_output"] == "combined report"
        assert result["cost"] == 2
        assert result["sub_missions"][1]["goal"] == SOURCE
        assert result["sub_missions"][1]["depends_on"] == [
            result["sub_missions"][0]["sub_mission_id"]
        ]
        for index in (0, 3, 4, 5):
            prompt = llm.ainvoke.await_args_list[index].args[0][-1].content
            assert SOURCE in prompt and DIRECTIVE in prompt
        for index in (3, 4):
            assert "opaque prior output" in llm.ainvoke.await_args_list[index].args[0][-1].content
        child_goal = executor._execute_with_specialized_agents.await_args.args[1]
        assert child_goal.startswith(SOURCE) and "opaque prior output" in child_goal
        with factory() as db:
            assert db.get(Workforce, wf.id).successful_runs == 1
        with pytest.raises(HTTPException) as error:
            await workforces.get_run_status("other-workforce", dispatch["run_id"], user)
        assert error.value.status_code == 404
        with pytest.raises(HTTPException) as error:
            await workforces.get_run_status(
                wf.id, dispatch["run_id"], {"tenant_id": "tenant-b", "user_id": "user-b"}
            )
        assert error.value.status_code == 403

        rows = (
            await SQLAlchemyObservationStore(language_store, "tenant-a").snapshot()
        ).observations
        collective = [row for row in rows if row.relationship == "reciprocal_expression"]
        assert [row.origin for row in collective] == [
            "nested:workforce",
            "nested:workforce_child",
            "nested:workforce_child",
        ]
        assert collective[-1].subject == sha256(SOURCE.encode()).hexdigest()
        assert collective[-1].object == "resolved"
        assert f"workforce_run:{dispatch['run_id']}" in collective[-1].context
        assert (
            f"sub_mission:{result['sub_missions'][1]['sub_mission_id']}" in collective[-1].context
        )
        assert all(row.polarity == "neutral" for row in rows)
        assert not (
            await SQLAlchemyObservationStore(language_store, "tenant-b").snapshot()
        ).observations
    finally:
        sync_engine.dispose()


@pytest.mark.asyncio
async def test_scheduler_realizes_each_actual_occurrence(language_store, monkeypatch):
    from sqlalchemy import update
    from backend.core.scheduler.scheduler_service import SchedulerService
    from backend.database.models import ScheduledJob

    async with language_store() as session:
        connection = await session.connection()
        await connection.run_sync(lambda conn: ScheduledJob.__table__.create(conn))
        await session.commit()
    llm = MagicMock()
    llm.ainvoke = AsyncMock(side_effect=[*_mission_model_responses(), *_mission_model_responses()])
    executor, _ = _mission_host(monkeypatch, llm)
    scheduler = SchedulerService(language_store, executor, None)
    job = await scheduler.create_job(
        tenant_id="tenant-a",
        agent_id="agent-a",
        created_by="user-a",
        name="Recurring research",
        trigger_type="interval",
        interval_seconds=3600,
        mission_payload={"objective": SOURCE, "user_id": "user-a", "budget": 7},
        max_runs=2,
    )
    assert not (
        await SQLAlchemyObservationStore(language_store, "tenant-a").snapshot()
    ).observations
    first = await scheduler.trigger_now(job["id"], "tenant-a")
    async with language_store.begin() as session:
        await session.execute(
            update(ScheduledJob)
            .where(ScheduledJob.id == job["id"])
            .values(
                mission_payload={
                    "objective": "Write a Python function.",
                    "user_id": "user-a",
                    "budget": 7,
                }
            )
        )
    second = await scheduler._trigger_job(job["id"])
    assert first != second
    assert await scheduler._trigger_job(job["id"]) == ""
    with pytest.raises(ValueError):
        await scheduler.trigger_now(job["id"], "tenant-b")
    for index in (0, 1):
        prompt = llm.ainvoke.await_args_list[index].args[0][-1].content
        assert SOURCE in prompt and DIRECTIVE in prompt
    for index in (2, 3):
        prompt = llm.ainvoke.await_args_list[index].args[0][-1].content
        assert "Write a Python function." in prompt and "ILE bounded interpretation" not in prompt
    rows = (await SQLAlchemyObservationStore(language_store, "tenant-a").snapshot()).observations
    collective = [row for row in rows if row.relationship == "reciprocal_expression"]
    assert [row.object for row in collective] == ["resolved", "unresolved"]
    assert all(
        row.origin == "nested:scheduled_mission" and row.polarity == "neutral" for row in rows
    )
    for number, mission_id, row in zip((1, 2), (first, second), collective):
        assert mission_id in row.context
        assert f"scheduled_job:{job['id']}" in row.context
        assert f"occurrence:{number}" in row.context
    assert not (
        await SQLAlchemyObservationStore(language_store, "tenant-b").snapshot()
    ).observations
    persisted = await scheduler.get_job(job["id"], "tenant-a")
    assert persisted["run_count"] == 2 and persisted["last_run_mission_id"] == second
    assert persisted["mission_payload"]["objective"] == "Write a Python function."


@pytest.mark.asyncio
async def test_workforce_retry_keeps_child_identity_and_distinct_attempts(
    language_store, monkeypatch
):
    from backend.orchestration.workforce_coordinator import WorkforceCoordinator
    from backend.orchestration import workforce_coordinator

    llm = MagicMock()
    llm.ainvoke = AsyncMock(
        side_effect=[
            SimpleNamespace(
                content=json.dumps(
                    {"sub_missions": [{"role": "researcher", "goal": SOURCE, "depends_on": []}]}
                )
            ),
            *_mission_model_responses(),
            *_mission_model_responses(),
        ]
    )
    executor, service = _mission_host(monkeypatch, llm)
    executor._execute_with_specialized_agents.side_effect = [
        {"status": "FAILED", "output": "attempt failed", "cost": 0},
        {"status": "SUCCESS", "output": "attempt succeeded", "cost": 1},
    ]
    monkeypatch.setattr(workforce_coordinator.asyncio, "sleep", AsyncMock())
    coordinator = WorkforceCoordinator(service, executor, None, MagicMock())
    result = await coordinator.run("wf-a", SOURCE, "tenant-a", "user-a", roles=["researcher"])
    assert result["status"] == "completed"
    assert result["sub_missions"][0]["retry_count"] == 1
    rows = (await SQLAlchemyObservationStore(language_store, "tenant-a").snapshot()).observations
    attempts = [
        row
        for row in rows
        if row.relationship == "reciprocal_expression" and row.origin == "nested:workforce_child"
    ]
    assert len(attempts) == 2
    assert attempts[0].context[1] != attempts[1].context[1]
    assert attempts[0].context[2:] == attempts[1].context[2:]
    assert all(row.object == "resolved" and row.polarity == "neutral" for row in attempts)
    assert not any(
        "attempt succeeded" in row.outcome or "attempt failed" in row.outcome for row in rows
    )


@pytest.mark.asyncio
async def test_analyst_supplied_findings_through_mission_consumer(language_store, monkeypatch):
    from backend.agents.implementations.researcher_agent import AnalystAgent

    data = [
        {
            "id": "a",
            "name": "A",
            "category": "hvac contractors",
            "city": "Dallas",
            "evidence": "ref-a",
        },
        {
            "id": "b",
            "name": "A",
            "category": "hvac contractors",
            "city": "Dallas",
            "evidence": "ref-a",
        },
        {
            "id": "c",
            "name": "C",
            "category": "hvac contractors",
            "city": "Austin",
            "evidence": "ref-c",
        },
    ]
    agent = object.__new__(AnalystAgent)
    agent.agent_id = "analyst-a"
    agent.agent_type = "analyst"
    agent.tenant_id = "tenant-a"
    agent.metrics = MagicMock()
    agent.llm = MagicMock()
    agent.reasoning_workflow = SimpleNamespace(
        run=AsyncMock(return_value={"final_answer": "Host analysis"})
    )
    service = MagicMock()
    monkeypatch.setattr(mission_module, "tracer", MagicMock())
    executor = mission_module.MissionExecutor(AsyncMock(), AsyncMock(), service)
    executor.agent_factory = MagicMock()
    executor.agent_factory.create_agent_for_mission.return_value = agent
    result = await executor._execute_with_specialized_agents(
        "mission-a", SOURCE, {"steps": [], "data": data}, "tenant-a"
    )
    assert result["status"] == "SUCCESS"
    assert "Host analysis" in result["output"]
    assert "1 of 3 requested" in result["output"]
    assert "not independently verified" in result["output"]
    assert "ref-c" not in result["output"]
    objective = agent.reasoning_workflow.run.await_args.args[0]
    assert SOURCE in objective and DIRECTIVE in objective
    assert "ref-a" in objective and "ref-c" not in objective
    direct = await agent.execute({"objective": SOURCE, "data": data})
    assert direct["supplied_findings"]["accepted"] == ["a"]
    assert ["b", "duplicate_supplied_assertion"] in direct["supplied_findings"]["rejected"]
    assert ["c", "out_of_scope"] in direct["supplied_findings"]["rejected"]
    generic = await agent.execute({"objective": SOURCE, "data": [{"title": "x", "url": "u"}]})
    assert "supplied_findings" not in generic
    numeric = await agent.execute({"data": {"x": 2, "y": 4}})
    assert numeric["calculations"]["mean"] == 3
    assert "supplied_findings" not in numeric
    rows = (await SQLAlchemyObservationStore(language_store, "tenant-a").snapshot()).observations
    assert rows and all(
        row.polarity == "neutral" and row.origin == "nested:analyst" for row in rows
    )
    assert not (
        await SQLAlchemyObservationStore(language_store, "tenant-b").snapshot()
    ).observations


@pytest.mark.asyncio
async def test_commercial_pipeline_actual_workforce_contract(language_store, monkeypatch):
    from backend.orchestration.revenue_agent import RevenueAgent
    from backend.orchestration.workforce_coordinator import WorkforceCoordinator

    outputs = [
        json.dumps([{"company_name": "Example", "industry": "HVAC", "location": "Dallas"}]),
        json.dumps(
            {
                "qualification_score": 0.8,
                "qualification_notes": "model estimate",
                "contact_title": "Owner",
                "estimated_value": 200,
                "probability": 0.5,
            }
        ),
        json.dumps({"title": "Draft", "body": "Draft only", "call_to_action": "Discuss"}),
    ]
    responses = []
    for role in ("researcher", "analyst", "writer"):
        responses.extend(
            [
                SimpleNamespace(
                    content=json.dumps(
                        {
                            "sub_missions": [
                                {"role": role, "goal": "Process assigned task", "depends_on": []}
                            ]
                        }
                    )
                ),
                *_mission_model_responses(),
            ]
        )
    llm = MagicMock()
    llm.ainvoke = AsyncMock(side_effect=responses)
    executor, service = _mission_host(monkeypatch, llm)
    executor._execute_with_specialized_agents.side_effect = [
        {"status": "SUCCESS", "output": value, "cost": 1} for value in outputs
    ]
    coordinator = WorkforceCoordinator(service, executor, None, MagicMock())
    agent = RevenueAgent(coordinator, max_leads_per_run=3)
    result = await agent.run_pipeline(
        goal=SOURCE,
        tenant_id="tenant-a",
        user_id="user-a",
        value_proposition="Draft an offering.",
        target_profile="HVAC companies",
        ideal_customer_profile=SOURCE,
        send_outreach=False,
    )
    assert result.status == "completed"
    assert result.leads_discovered == result.leads_qualified == result.proposals_generated == 1
    assert result.proposals[0].body == "Draft only"
    assert result.proposals_sent == result.deals_closed == 0
    for index in (0, 3):
        assert DIRECTIVE in llm.ainvoke.await_args_list[index].args[0][-1].content
    assert "ILE bounded interpretation" not in llm.ainvoke.await_args_list[6].args[0][-1].content
    rows = (await SQLAlchemyObservationStore(language_store, "tenant-a").snapshot()).observations
    commercial = [
        row
        for row in rows
        if row.relationship == "reciprocal_expression"
        and row.origin.startswith("nested:commercial")
    ]
    assert [row.origin for row in commercial] == [
        "nested:commercial_discovery",
        "nested:commercial_qualification",
        "nested:commercial_proposal",
    ]
    assert [row.object for row in commercial] == ["resolved", "resolved", "unresolved"]
    assert all(f"revenue_run:{result.run_id}" in row.context for row in commercial)
    assert all(row.polarity == "neutral" for row in rows)
    assert not (
        await SQLAlchemyObservationStore(language_store, "tenant-b").snapshot()
    ).observations


@pytest.mark.asyncio
async def test_campaign_draft_uses_original_brief_and_actual_mission_output(
    language_store, monkeypatch
):
    from backend.core.saga.saga_orchestrator import SocialMediaPostingSaga

    llm = MagicMock()
    llm.ainvoke = AsyncMock(side_effect=[*_mission_model_responses(), *_mission_model_responses()])
    executor, _ = _mission_host(monkeypatch, llm)
    executor._execute_with_specialized_agents.side_effect = [
        {"status": "SUCCESS", "output": "draft text", "cost": 1},
        {"status": "SUCCESS", "output": '{"approved": false, "reason": "rejected"}', "cost": 1},
    ]
    bridge = MagicMock()
    saga = SocialMediaPostingSaga(MagicMock(), executor, bridge, MagicMock())
    context = {
        "platform": "twitter",
        "brief": SOURCE,
        "post_index": 0,
        "total_posts": 1,
        "campaign_id": "campaign-a",
        "tenant_id": "tenant-a",
    }
    draft = await saga._draft_content(context)
    assert draft["draft"] == "draft text"
    for index in (0, 1):
        prompt = llm.ainvoke.await_args_list[index].args[0][-1].content
        assert SOURCE in prompt and DIRECTIVE in prompt
    context["draft_content_result"] = draft
    with pytest.raises(ValueError, match="Content validation failed"):
        await saga._validate_content(context)
    assert not bridge.call_tool.called
    rows = (await SQLAlchemyObservationStore(language_store, "tenant-a").snapshot()).observations
    draft_frame = [row for row in rows if row.origin == "nested:communication_draft"]
    assert draft_frame and all("campaign:campaign-a" in row.context for row in draft_frame)
    assert all(row.polarity == "neutral" for row in rows)


@pytest.mark.asyncio
async def test_revenue_qualification_route_propagates_principal_and_tenant(
    language_store, monkeypatch
):
    from fastapi import HTTPException
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from backend.api.routes import revenue
    from backend.database.models import User, Agent, Lead, Opportunity, Proposal, Deal
    from backend.orchestration.revenue_agent import RevenueAgent
    from backend.orchestration.workforce_coordinator import WorkforceCoordinator

    llm = MagicMock()
    llm.ainvoke = AsyncMock(
        side_effect=[
            SimpleNamespace(
                content=json.dumps(
                    {"sub_missions": [{"role": "analyst", "goal": "Assess fit", "depends_on": []}]}
                )
            ),
            *_mission_model_responses(),
        ]
    )
    executor, service = _mission_host(monkeypatch, llm)
    executor._execute_with_specialized_agents.return_value = {
        "status": "SUCCESS",
        "cost": 1,
        "output": json.dumps({"qualification_score": 0.7, "qualification_notes": "estimate"}),
    }
    coordinator = WorkforceCoordinator(service, executor, None, MagicMock())
    agent = RevenueAgent(coordinator)
    monkeypatch.setattr(revenue, "_get_revenue_agent", lambda: agent)
    sync_engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(
        sync_engine,
        tables=[
            model.__table__ for model in (Tenant, User, Agent, Lead, Opportunity, Proposal, Deal)
        ],
    )
    factory = sessionmaker(sync_engine)
    user = {"tenant_id": "tenant-a", "user_id": "user-a"}
    try:
        with factory() as db:
            created = await revenue.create_lead(
                revenue.LeadCreate(company_name="Example"), user, db
            )
            assert db.get(Lead, created.id).created_by == "user-a"
            request = revenue.QualifyLeadRequest(
                value_proposition="Service", ideal_customer_profile=SOURCE
            )
            with pytest.raises(HTTPException) as error:
                await revenue.qualify_lead(
                    created.id, request, {"tenant_id": "tenant-b", "user_id": "user-b"}, db
                )
            assert error.value.status_code == 404
            result = await revenue.qualify_lead(created.id, request, user, db)
            assert result.status == "qualified"
            assert result.qualification_score == 0.7
        rows = (
            await SQLAlchemyObservationStore(language_store, "tenant-a").snapshot()
        ).observations
        commercial = [row for row in rows if row.origin == "nested:commercial_qualification"]
        assert commercial and all(f"lead:{created.id}" in row.context for row in commercial)
        assert not (
            await SQLAlchemyObservationStore(language_store, "tenant-b").snapshot()
        ).observations
    finally:
        sync_engine.dispose()


@pytest.mark.asyncio
async def test_native_acquisition_activation_changes_actual_nested_consumers(
    language_store, monkeypatch, tmp_path
):
    """P05-G: observed gap -> native proposal -> replay -> activate -> new host work.

    Model/provider boundaries are simulated. Real tenant persistence, acquisition,
    qualification, signed generation activation and worker consumption run unchanged.
    """
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from backend.config.settings import settings
    from backend.ile_engine.acquisition import propose_from_work
    from backend.ile_engine.ile.linguistic.evolution import (
        EvolutionaryOverseer,
        Proposal,
        Rejected,
        bootstrap,
        qualification_message,
    )
    from backend.ile_engine.ile.linguistic.linguistic_resources import DEFAULT
    from backend.ile_engine.ile.linguistic.qualification import make_evidence
    from backend.ile_engine.resources import installation_for

    monkeypatch.setattr(settings, "ILE_RESOURCE_ROOT", str(tmp_path))
    authority = Ed25519PrivateKey.generate()
    reviewer = Ed25519PrivateKey.generate()
    for tenant in ("tenant-a", "tenant-b"):
        target = installation_for(tenant)
        target.database.parent.mkdir()
        bootstrap(
            target.database,
            target.store_id,
            DEFAULT.read_bytes(),
            authority.public_key(),
            reviewer.public_key(),
            anchor=target.anchor,
        )
    installation = installation_for("tenant-a")
    initial = installation.current()
    source = "Find 2 roofing contractors in Dallas. Do not contact anyone."
    cold = await prepare_work_language(
        source, consumer="mission", tenant_id="tenant-a", operation_id="miss-cold"
    )
    assert cold.directive is None and cold.gap_hashes
    assert cold.generation == initial.digest
    # The source and exact lexical gap must be present in the tenant's actual durable ledger.
    for tenant, operation, prompt in (
        ("tenant-b", "miss-cold", source),
        ("tenant-a", "invented", source),
        ("tenant-a", "miss-cold", source.replace("Dallas", "Austin")),
    ):
        with pytest.raises(Rejected):
            await propose_from_work(tenant, operation, prompt, "0.2.0", collective=True)
    wrong = await propose_from_work(
        "tenant-a",
        "miss-cold",
        source,
        "0.2.0",
        clarifications=["By roofing contractors I mean plumbers."],
    )
    assert json.loads(make_evidence(initial.raw, wrong.raw))["qualified"] is False
    # Real collective acquisition derives the proposal without hardcoding the alias in host code.
    proposal = await propose_from_work("tenant-a", "miss-cold", source, "0.2.0", collective=True)
    evidence = make_evidence(initial.raw, proposal.raw)
    result = json.loads(evidence)
    assert result["qualified"]
    assert len(result["comparisons"]) == 100
    assert len(result["candidate_structural_controls"]) == 18
    assert len(result["fixed_relation_resource_controls"]) == 24
    overseer = EvolutionaryOverseer(installation.database, authority, anchor=installation.anchor)
    with pytest.raises(Rejected):
        overseer.activate(
            proposal, evidence, authority.sign(qualification_message(proposal, evidence))
        )
    activated = overseer.activate(
        proposal, evidence, reviewer.sign(qualification_message(proposal, evidence))
    )
    assert activated.epoch == 1
    assert cold.directive is None and cold.generation == initial.digest
    assert installation_for("tenant-a").current().digest == activated.digest
    # Fresh process reads the signed generation through the installed host path.
    import os
    import sys
    import subprocess

    fresh = subprocess.check_output(
        [
            sys.executable,
            "-m",
            "backend.ile_engine.resource_operator",
            "--tenant",
            "tenant-a",
            "status",
        ],
        env={**os.environ, "ILE_RESOURCE_ROOT": str(tmp_path)},
        text=True,
        timeout=15,
    )
    assert json.loads(fresh.splitlines()[-1])["digest"] == activated.digest
    with pytest.raises(Rejected):
        overseer.activate(
            proposal, evidence, reviewer.sign(qualification_message(proposal, evidence))
        )
    with pytest.raises(Rejected):
        await propose_from_work("tenant-a", "miss-cold", source, "0.3.0", collective=True)
    # Held-out work inputs never appeared in the teaching operation. Use actual
    # direct ResearcherAgent and the MissionExecutor's Guardian/Commander path.
    llm = MagicMock()
    agent = object.__new__(ResearcherAgent)
    agent.agent_id, agent.tenant_id, agent.metrics, agent.llm = "a", "tenant-a", MagicMock(), llm
    agent.web_search = MagicMock()
    agent._execute_tool_with_compliance = AsyncMock(return_value={"success": True, "results": []})
    llm.ainvoke = AsyncMock(return_value=SimpleNamespace(content="fixture synthesis"))
    cases = [
        (quantity, city)
        for quantity in (1, 3, 4, 5, 6, 7)
        for city in ("Dallas", "Austin", "Houston", "San Antonio", "Fort Worth")
    ]
    for index, (quantity, city) in enumerate(cases):
        heldout = f"Find {quantity} roofing contractors in {city}. Do not contact anyone."
        expected = f"Research {quantity} roofing companies in {city}. Do not contact anyone."
        if index < 15:
            output = await agent.execute({"query": heldout})
            assert output["success"]
            assert (
                agent._execute_tool_with_compliance.await_args.kwargs["parameters"]["query"]
                == heldout
            )
            prompt = llm.ainvoke.await_args.args[0][-1].content
            assert heldout in prompt and expected in prompt
        else:
            service = MagicMock()
            service.get_llm.return_value = llm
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
            monkeypatch.setattr(mission_module, "tracer", None)
            monkeypatch.setattr(mission_module.telemetry, "enabled", False)
            monkeypatch.setattr(
                mission_module.governance_hooks, "on_mission_completed", AsyncMock()
            )
            executor = mission_module.MissionExecutor(MagicMock(), AsyncMock(), service)
            executor._execute_with_specialized_agents = AsyncMock(
                return_value={"status": "SUCCESS", "output": "fixture", "cost": 1}
            )
            executor._archive_mission, executor._distribute_rewards = AsyncMock(), AsyncMock()
            output = await executor.execute_mission(
                f"heldout-{index}", heldout, "tenant-a", "user-a"
            )
            assert output["status"] == "SUCCESS"
            assert len(llm.ainvoke.await_args_list) == 2
            for call in llm.ainvoke.await_args_list:
                assert heldout in call.args[0][-1].content and expected in call.args[0][-1].content
    other = await prepare_work_language(
        source, consumer="mission", tenant_id="tenant-b", operation_id="other"
    )
    assert other.directive is None and other.generation == initial.digest
    # A restart/new installation object consumes the retained active resource.
    assert installation_for("tenant-a").current().digest == activated.digest
    rollback = Proposal(
        activated.store_id,
        activated.installation_id,
        activated.epoch,
        activated.digest,
        initial.raw,
        "Restore original",
        0,
    )
    rollback_evidence = make_evidence(activated.raw, initial.raw, rollback=True)
    restored = overseer.activate(
        rollback,
        rollback_evidence,
        reviewer.sign(qualification_message(rollback, rollback_evidence)),
    )
    assert restored.epoch == 2 and restored.digest == initial.digest
    after = await prepare_work_language(
        source, consumer="mission", tenant_id="tenant-a", operation_id="after"
    )
    assert after.directive is None and after.generation == initial.digest
    # Same resource bytes after rollback are NOT the same observed generation.
    with pytest.raises(Rejected):
        await propose_from_work("tenant-a", "miss-cold", source, "0.3.0", collective=True)
    store = SQLAlchemyObservationStore(language_store, "tenant-a")
    current_rows = (await store.snapshot()).active()
    gap = next(
        row
        for row in current_rows
        if row.context[1] == "after" and row.relationship == "lexical_gap"
    )
    await store.withdraw(gap.identity)
    with pytest.raises(Rejected):
        await propose_from_work("tenant-a", "after", source, "0.3.0", collective=True)
    retained = await prepare_work_language(
        SOURCE, consumer="mission", tenant_id="tenant-a", operation_id="retained"
    )
    assert retained.directive == DIRECTIVE
    assert installation.current(1).digest == activated.digest
    ledger = await SQLAlchemyObservationStore(language_store, "tenant-a").snapshot()
    assert all(row.polarity == "neutral" for row in ledger.observations)
    assert any(row.context[0] == activated.digest for row in ledger.observations)
    assert not (
        await AsyncILELearningRuntime(
            SQLAlchemyObservationStore(language_store, "tenant-a")
        ).current()
    ).induction.hypotheses


@pytest.mark.asyncio
async def test_unparseable_guardian_verdict_cannot_admit_work(language_store, monkeypatch):
    """An observation or malformed model response never authorizes mission execution."""
    llm = MagicMock()
    llm.ainvoke = AsyncMock(return_value=SimpleNamespace(content="invalid verdict"))
    service = MagicMock()
    service.get_llm.return_value = llm
    monkeypatch.setattr(mission_module, "tracer", None)
    monkeypatch.setattr(mission_module.telemetry, "enabled", False)
    executor = mission_module.MissionExecutor(MagicMock(), AsyncMock(), service)
    executor._execute_with_specialized_agents = AsyncMock()
    result = await executor.execute_mission("invalid-verdict", SOURCE, "tenant-a", "user-a")
    assert result["status"] == "REJECTED"
    executor._execute_with_specialized_agents.assert_not_awaited()
    assert llm.ainvoke.await_count == 1
