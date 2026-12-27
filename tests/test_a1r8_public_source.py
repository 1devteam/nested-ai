"""Controlled structural/transport negatives, not live-source histories."""

import httpx
import pytest
from datetime import datetime, timezone, timedelta
from copy import deepcopy
from backend.core.execution.public_source import AustinPermits, MODE, URL, FIELDS
from backend.core.execution.paper_gateway import PaperUnavailable
from backend.core.execution.acceptance import evaluate_work
from backend.core.execution.identity import fingerprint
from backend.core.execution.application import Application
from backend.core.execution.contracts import read_only_effect


pytestmark = pytest.mark.unit

BASE = {
    "permit_number": "2026-000123 MP",
    "permittype": "MP",
    "contractor_trade": "Mechanical Contractor",
    "contractor_company_name": "Example Mechanical LLC",
    "contractor_city": "Austin",
    "issue_date": (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    + "T00:00:00.000",
    "work_class": "Change Out",
}
SCOPE = {"category": "hvac companies", "city": "Austin", "quantity": 1, "capability": "researcher"}


def source(handler):
    s = AustinPermits()
    s.client.close()
    s.client = httpx.Client(
        transport=httpx.MockTransport(handler), trust_env=False, follow_redirects=False
    )
    return s


def test_fixed_get_independent_readback_no_fallback():
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(200, json=[BASE])

    s = source(handle)
    try:
        rows = s.discover("t", SCOPE)
        assert len(rows) == 1
        expected = {k: v for k, v in rows[0].items() if k != "source_observed_at"}
        assert s.record("t", rows[0]["id"]) == expected
        assert len(calls) == 2
        assert s.record("t", rows[0]["id"]) == expected and len(calls) == 2
        assert s.status()["cache_hits"] == 1
        assert all(x.method == "GET" and str(x.url).startswith(URL + "?") for x in calls)
        assert all(x.url.params["$select"] == ",".join(FIELDS) for x in calls)
        assert "description" in calls[0].url.params["$where"]
        assert "permit_number=" in calls[1].url.params["$where"]
        assert s.record("t", "austin-permit:2026-000123 MP' OR 1=1") is None
        with pytest.raises(PaperUnavailable):
            s.discover("t", SCOPE | {"city": "Dallas"})
        assert len(calls) == 2
        # New discovery cannot reuse earlier cached readback.
        s.discover("t", SCOPE)
        s.record("t", rows[0]["id"])
        assert len(calls) == 4
    finally:
        s.close()


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(429, json={"error": "rate"}),
        httpx.Response(302, headers={"Location": "https://example.invalid"}),
        httpx.Response(200, json=[BASE | {"contractor_phone": "not selected"}]),
        httpx.Response(200, json={"invalid": "shape"}),
    ],
)
def test_unavailable_or_malformed_source_not_replaced(response):
    s = source(lambda r: response)
    try:
        with pytest.raises(PaperUnavailable):
            s.discover("t", SCOPE)
        assert s.status()["status"] == "unavailable"
    finally:
        s.close()


def test_actual_scope_and_distinct_company_bound_to_proof():
    s = source(lambda r: httpx.Response(200, json=[BASE]))
    try:
        r = s.record("t", "austin-permit:" + BASE["permit_number"])
        assert r is not None

        class Reader:
            source_mode = MODE

            def record(self, t, rid):
                return r

        reader = Reader()
        payload = {
            "criteria": SCOPE,
            "execution": "ile_read_only",
            "source_mode": MODE,
            "effect_kind": "public_source_read",
        }
        record = {k: r[k] for k in ("id", "name", "city", "category", "evidence")}
        a = {
            "ok": True,
            "ids": [r["id"]],
            "category": SCOPE["category"],
            "city": "Austin",
            "no_contact": True,
            "capability": "researcher",
            "execution": "ile_read_only",
            "records": [record],
            "records_digest": fingerprint([record]),
            "source_mode": MODE,
            "source_assertions": [r["source_assertion"]],
            "source_assertions_digest": fingerprint([r["source_assertion"]]),
            "source_observed_at": datetime.now(timezone.utc).isoformat(),
            "source_exhaustive": False,
            "real_income_verified": False,
        }
        intent = {"effects": {"work": payload}}
        assert evaluate_work(intent, "work", a, reader, "t")
        assert not evaluate_work(intent, "work", a | {"source_exhaustive": True}, reader, "t")
        assert not evaluate_work(intent, "work", a | {"source_assertions": []}, reader, "t")
        assert not evaluate_work(intent, "work", a | {"source_observed_at": None}, reader, "t")
        changed = deepcopy(r)
        changed["source_assertion"]["contractor_trade"] = "Other"
        r = changed
        assert not evaluate_work(intent, "work", a, reader, "t")
        assert read_only_effect(payload)
        assert not read_only_effect(payload | {"operation": "fixture_offer_submit"})
    finally:
        s.close()


def test_mode_and_provider_scope_sealed():
    class Provider:
        source_mode = MODE
        supports_research = staticmethod(AustinPermits.supports)

    app = Application.__new__(Application)
    app.provider = Provider()
    p = {
        "criteria": SCOPE,
        "execution": "ile_read_only",
        "source_mode": MODE,
        "effect_kind": "public_source_read",
    }
    assert app.source_intent_allowed({"effects": {"work": p}})
    assert not app.model_required({"effects": {"work": p}})
    assert not app.source_intent_allowed(
        {"effects": {"work": p | {"criteria": SCOPE | {"city": "Dallas"}}}}
    )
    assert not app.source_intent_allowed({"economic_cycle": {}, "effects": {}})
    assert not app.source_intent_allowed(
        {"effects": {"work": {"operation": "fixture_offer_submit"}}}
    )
    assert not app.source_intent_allowed({"effects": {"work": p | {"source_mode": "fixture"}}})
