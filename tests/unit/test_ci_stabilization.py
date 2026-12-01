"""Regression coverage for bounded startup and restricted numeric/file tools."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from backend.agents.tools.safe_calculator import evaluate_expression
from backend.agents.tools.tool_registry import FileReaderTool, FileWriterTool
from backend.core.event_bus import nats_bus

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "expression,expected",
    [("2 + 2 * 3", 8), ("sqrt(16)", 4), ("sum([1, 2, 3])", 6), ("round(pi, 2)", 3.14)],
)
def test_calculator_supported_arithmetic(expression, expected):
    assert evaluate_expression(expression) == expected


@pytest.mark.parametrize(
    "expression",
    ["().__class__", "__import__('os')", "np.load('file')", "2 ** 1000000", "[1] * 1000000"],
)
def test_calculator_rejects_unapproved_operations(expression):
    with pytest.raises(ValueError):
        evaluate_expression(expression)


@pytest.mark.asyncio
async def test_file_tools_enforce_directory_boundaries(tmp_path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "allowed-other"
    outside.mkdir()
    secret = outside / "secret.txt"
    secret.write_text("outside")
    (allowed / "link").symlink_to(outside, target_is_directory=True)
    reader = FileReaderTool([str(allowed)])
    writer = FileWriterTool([str(allowed)])
    assert (await writer.execute(str(allowed / "ok.txt"), "safe"))["success"]
    assert (await reader.execute(str(allowed / "ok.txt")))["content"] == "safe"
    assert not (await reader.execute(str(secret)))["success"]
    assert not (await reader.execute(str(allowed / "link" / "secret.txt")))["success"]
    assert not (await writer.execute(str(secret), "changed"))["success"]
    assert secret.read_text() == "outside"
    assert not (await FileReaderTool([]).execute(str(secret)))["success"]


@pytest.mark.asyncio
async def test_nats_initial_connection_is_bounded_and_cleaned_up():
    client = AsyncMock()

    async def unavailable(**kwargs):
        await asyncio.sleep(60)

    client.connect.side_effect = unavailable
    bus = nats_bus.NATSEventBus(connect_timeout=0.01)
    with patch.object(nats_bus, "NATS_AVAILABLE", True):
        with patch.object(nats_bus, "NATS", return_value=client):
            await asyncio.wait_for(bus.connect(), timeout=1)
    client.close.assert_awaited_once()
    assert bus.nc is None
    assert bus.js is None
    assert bus.is_connected()
    received = AsyncMock()
    await bus.subscribe("test.event", received)
    await bus.publish("test.event", {"ok": True})
    received.assert_awaited_once()
    await bus.disconnect()
    assert not bus.is_connected()
