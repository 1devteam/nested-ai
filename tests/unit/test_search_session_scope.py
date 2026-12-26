"""SCALE-01 failure-origin control: no shared query cache across independent work."""

import pytest
from backend.agents.tools.tool_registry import ToolRegistry, WebSearchTool


@pytest.mark.unit
@pytest.mark.asyncio
async def test_search_session_cache_isolation_and_bound(monkeypatch):
    calls = []

    async def provider(self, query, max_results=5):
        calls.append((query, max_results))
        return {"success": True, "results": [{"id": len(calls)}]}

    monkeypatch.setattr(WebSearchTool, "execute", provider)
    registry = ToolRegistry()
    a = registry.get_tool("web_search")
    b = registry.get_tool("web_search")
    assert a is not b
    r = await a.execute("same query", 5)
    assert r["results"][0]["id"] == 1
    r["results"][0]["id"] = 99
    cached = await a.execute("SAME  query", 5)
    assert cached["cached"] and cached["results"][0]["id"] == 1
    other = await b.execute("same query", 5)
    assert not other["cached"] and other["results"][0]["id"] == 2
    deeper = await a.execute("same query", 10)
    assert not deeper["cached"] and deeper["results"][0]["id"] == 3
    next_work = await a.new_session().execute("same query", 5)
    assert next_work["results"][0]["id"] == 4
    assert len(calls) == 4
