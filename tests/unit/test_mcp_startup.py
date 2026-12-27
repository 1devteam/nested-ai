"""Real stdio startup, discovery and end-of-process cleanup."""

import sys
import json

import pytest

from backend.integrations.mcp.mcp_client import MCPClient, MCPServer
from backend.integrations.mcp.server_registry import _make_builtin_servers


@pytest.mark.unit
@pytest.mark.asyncio
async def test_builtin_calculator_uses_host_interpreter_and_discovers():
    cfg = next(c for c in _make_builtin_servers() if c.name == "builtin-calculator")
    assert cfg.server.command == sys.executable
    client = MCPClient()
    client.register_server(cfg.server)
    try:
        assert await client.start_server(cfg.name)
        assert client.list_tools()
        result = await client.call_tool("builtin-calculator:calculator", {"expression": "2+3"})
        assert json.loads(result[0]["text"])["result"] == 5
    finally:
        await client.shutdown()
    assert not client._processes
    assert not client.list_tools()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_exited_or_silent_server_is_not_discovered_or_retained():
    client = MCPClient(startup_timeout=0.2)
    for name, script in (("exited", "pass"), ("silent", "import time; time.sleep(10)")):
        client.register_server(MCPServer(name, sys.executable, ["-c", script]))
        assert not await client.start_server(name)
        assert name not in client._processes
    await client.shutdown()
