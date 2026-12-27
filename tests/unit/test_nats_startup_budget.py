"""Bounded real startup behavior and preserved local delivery on a missing server."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from backend.core.event_bus import nats_bus


@pytest.mark.unit
@pytest.mark.asyncio
async def test_unavailable_nats_startup_releases_client_and_delivers_locally(monkeypatch):
    client = MagicMock()
    client.connect = AsyncMock(side_effect=lambda **kwargs: asyncio.sleep(10))

    # AsyncMock returns a coroutine from a synchronous side effect without awaiting it.
    async def blocked(**kwargs):
        await asyncio.sleep(10)

    client.connect = AsyncMock(side_effect=blocked)
    client.close = AsyncMock()
    monkeypatch.setattr(nats_bus, "NATS", lambda: client)
    monkeypatch.setattr(nats_bus, "NATS_AVAILABLE", True)
    bus = nats_bus.NATSEventBus(connect_budget=0.02, max_reconnect_attempts=3)
    await asyncio.wait_for(bus.connect(), timeout=1)
    assert bus.nc is None and bus.js is None
    client.close.assert_awaited_once()
    assert client.connect.await_args.kwargs["max_reconnect_attempts"] == 3
    handler = AsyncMock()
    await bus.subscribe("mission.completed", handler)
    await bus.publish("mission.completed", {"mission_id": "fixture"})
    handler.assert_awaited_once()
    await bus.disconnect()
    assert not bus._connected
