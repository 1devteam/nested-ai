"""Pure contract control for bounded induction exhaustion; no model or runtime bypass."""

import pytest
from unittest.mock import AsyncMock
from backend.observation.verified_outcome import VerifiedOutcomeObserver
from backend.ile_engine.ile.induction import Relation
from types import SimpleNamespace


@pytest.mark.asyncio
async def test_support_is_not_positive_on_truncated_induction():
    observer = VerifiedOutcomeObserver(None, None)
    report = SimpleNamespace(induction=SimpleNamespace(truncated=True, find=lambda r: object()))
    observer.runtime = lambda tenant: SimpleNamespace(current=AsyncMock(return_value=report))
    assert await observer.supports("t", "researcher", "roofing companies") is False
    report.induction.truncated = False
    assert await observer.supports("t", "researcher", "roofing companies") is True
