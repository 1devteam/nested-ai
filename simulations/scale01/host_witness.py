"""Actual Nested mission/Guardian/Commander/Researcher and ILE, across new candidate storage.
Only model and external web provider are fixture boundaries, legacy virtual credits stay separate.
"""

from __future__ import annotations
import argparse, asyncio, json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from langchain_core.messages import AIMessage
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from backend.database import session as host_session
from backend.database.base import Base
from backend.database.models import Tenant
from backend.ile_engine.models import ILEObservationRecord, ILEObservationWithdrawal
from backend.orchestration.mission_executor import MissionExecutor
from backend.economy.resource_marketplace import ResourceMarketplace
from backend.agents.tools.tool_registry import WebSearchTool
from backend.core.execution.work_adapter import execute_existing_mission
from backend.ile_engine.sql_store import SQLAlchemyObservationStore
from .run import Case, seed, TENANT, USER, WORKER, Opportunity


async def one(out, mode):
    path = out / mode
    path.mkdir(parents=True)
    engine = create_async_engine(f'sqlite+aiosqlite:///{path / "host.sqlite"}')
    async with engine.begin() as c:
        await c.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory.begin() as s:
        s.add(Tenant(id=TENANT, name=TENANT, slug=TENANT))
    # Legacy governance hooks use the synchronous sessionmaker; bind the same isolated host database.
    from sqlalchemy import create_engine

    sync = create_engine(
        f'sqlite:///{path / "host.sqlite"}', connect_args={"check_same_thread": False}
    )
    host_session.SessionLocal.configure(bind=sync)
    host_session.AsyncSessionLocal = factory
    c = Case("host-mission", mode, path, factory)
    assert c.book()
    seed(c)
    prompts = []
    tool_calls = []

    async def model(messages):
        input = messages[-1].content
        prompts.append(input)
        if '"is_safe"' in input:
            return AIMessage(
                content=json.dumps({"is_safe": True, "risk_score": 0.1, "reason": "fixture safe"})
            )
        if '"complexity"' in input:
            return AIMessage(
                content=json.dumps(
                    {
                        "complexity": "simple",
                        "steps": ["read fixture inventory"],
                        "estimated_total_cost": 1,
                        "requires_tools": ["web_search"],
                    }
                )
            )
        return AIMessage(content="Synthetic synthesis; not independently verified.")

    llm = MagicMock()
    llm.ainvoke = AsyncMock(side_effect=model)
    llm.model_name = "fixture-model"
    models = MagicMock()
    models.get_llm.return_value = llm
    models.get_llm_by_model.return_value = llm

    async def search(self, query, max_results=5):
        tool_calls.append(query)
        rows = [
            {
                **r,
                "title": r["name"],
                "url": "https://example.invalid/" + r["id"],
                "snippet": "synthetic inventory",
            }
            for r in c.provider.records(TENANT)
        ]
        return {"success": True, "results": rows}

    executor = MissionExecutor(ResourceMarketplace(), AsyncMock(), models)
    c.check("valid_admission", c.cash(), 50000)
    criteria = c.research("roofing companies")
    intent = c.intent("Find 2 roofers in Dallas. Do not contact anyone.", 100, criteria)
    k = c.submit(intent, "host-full")
    g = c.claim(k)
    assert c.stage(k, intent, g)
    with patch.object(WebSearchTool, "execute", search):
        artifact, mission = await execute_existing_mission(
            executor, TENANT, k, USER, intent["effects"]["work"]
        )
    c.check("actual_mission_success", mission["status"], "SUCCESS")
    c.check("actual_tool_query", tool_calls, [intent["effects"]["work"]["goal"]])
    c.check("typed_assertion_count", len(mission["supplied_assertions"]), 60)
    c.check("typed_artifact", artifact["ids"], ["roofing-Dallas-1", "roofing-Dallas-2"])
    c.check("no_contact_preserved", artifact["no_contact"], True)
    p = c.issue(k, intent, g, artifact, 25)
    c.check("receipt", c.receipt(k, g, p), True)
    c.check("verified_terminal", c.finish(k, g, p), True)
    await c.observer.observe(TENANT, k)
    c.check(
        "learnt_capability",
        await c.observer.supports(TENANT, "researcher", "roofing companies"),
        True,
    )
    c.check("settled_fixture_cost", c.cash(), 49975)
    c.check("virtual_credit_not_paper_cost", mission["cost"] != 25, True)
    rows = (await SQLAlchemyObservationStore(factory, TENANT).snapshot()).observations
    origins = sorted(set(r.origin for r in rows))
    assert (
        "nested:mission" in origins
        and "nested:researcher" in origins
        and "nested:scale_work" in origins
        and "independent-fixture-delivery" in origins
    ), origins
    # Let existing nonblocking governance hooks complete before closing fixture DB.
    await asyncio.sleep(0.05)
    receipt = {
        "mode": mode,
        "status": "PASS",
        "checks": c.checks,
        "source_goal": intent["effects"]["work"]["goal"],
        "model_prompts": len(prompts),
        "origins": origins,
        "provider_receipt": p.digest,
        "state_digest": __import__(
            "backend.core.execution.identity", fromlist=["fingerprint"]
        ).fingerprint(c.repo.snapshot()),
    }
    (path / "receipt.json").write_text(json.dumps(receipt, indent=2))
    print(json.dumps(receipt, indent=2))
    await engine.dispose()
    sync.dispose()
    return receipt


async def main(out):
    out.mkdir(parents=True, exist_ok=False)
    receipts = [await one(out, mode) for mode in ("aggregate", "partitioned")]
    assert receipts[0]["state_digest"] == receipts[1]["state_digest"]
    (out / "summary.json").write_text(json.dumps(receipts, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    asyncio.run(main(a.out))
