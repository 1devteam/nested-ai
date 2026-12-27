"""Model-free document scope and independent website evidence controls."""

from copy import deepcopy
import socket
import pytest

from backend.ile_engine.language import interpret_for_work
from backend.core.execution.public_source import PublicWebsite
from backend.core.execution.paper_gateway import PaperUnavailable
from backend.core.execution.acceptance import evaluate_work
from backend.core.execution.application import Application
from backend.core.execution.work_adapter import perform_research


pytestmark = pytest.mark.unit

GOAL = (
    "Read the public homepage of https://first-company.com and report what services First "
    "Company offers. Do not contact anyone or submit any forms."
)
C = {
    "website": "https://first-company.com/",
    "category": "website services",
    "quantity": 1,
    "capability": "researcher",
}
HTML = (
    b"<html><head><title>Example</title></head><main><section><h2>Services</h2><h3>Engineer"
    b"ing</h3><p>Build systems.</p></section><form><p>Do not "
    b"include.</p></form></main></html>"
)


def test_document_reciprocal_and_retained_permit():
    language = interpret_for_work(GOAL, "scale02_ingress")
    assert language.document_scope == (C["website"], C["category"])
    assert language.research_scope is None
    replay = interpret_for_work(language.directive, "scale02_ingress")
    assert replay.document_scope == language.document_scope
    # The typed document operation is inherently read-only; standing authority
    # does not require re-stating contact restrictions on every request.
    assert (
        interpret_for_work(GOAL.split(". Do not")[0] + ".", "scale02_ingress").document_scope
        == language.document_scope
    )
    assert "Do not submit forms." in replay.directive
    assert interpret_for_work(
        "Find 2 HVAC companies in Austin. Do not contact anyone.", "scale02_ingress"
    ).research_scope == ("hvac companies", "Austin", 2)
    assert (
        interpret_for_work(
            GOAL.replace("first-company.com", "different-company.net").replace(
                "First Company", "Different Company"
            ),
            "scale02_ingress",
        ).document_scope[0]
        == "https://different-company.net/"
    )


@pytest.mark.parametrize(
    "source",
    [
        GOAL + " Send an email.",
        GOAL.replace("First Company", "Different Company"),
        GOAL.replace("https://first-company.com", "http://first-company.com"),
        GOAL.replace("https://first-company.com", "https://127.0.0.1"),
        GOAL.replace("https://first-company.com", "https://first-company.com:444"),
        GOAL.replace("https://first-company.com", "https://first-company.com/private"),
        GOAL.replace("https://first-company.com", "https://first-company.com?token=secret"),
        GOAL.replace("https://first-company.com", "https://first-company.com@other.example.com"),
        GOAL.replace("Do not contact anyone or submit any forms.", "Submit a form."),
    ],
)
def test_reject_unsupported_or_unsafe_language(source):
    assert interpret_for_work(source, "scale02_ingress").document_scope is None


def test_public_address_dns_and_pinned_tls(monkeypatch):
    import urllib3

    class Response:
        status = 200
        headers = {"Content-Type": "text/html"}

        def read(self, n, decode_content=False):
            return HTML

        def close(self):
            pass

    calls = []

    class Pool:
        def __init__(self, host, **kw):
            calls.append((host, kw))

        def urlopen(self, method, path, **kw):
            assert method == "GET" and path == "/"
            assert kw["headers"]["Host"] == "first-company.com" and kw["redirect"] is False
            return Response()

        def close(self):
            pass

    monkeypatch.setattr(urllib3, "HTTPSConnectionPool", Pool)
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
    )
    assert PublicWebsite._download(C["website"]) == HTML
    assert calls[0][0] == "93.184.216.34" and calls[0][1]["server_hostname"] == "first-company.com"
    assert calls[0][1]["assert_hostname"] == "first-company.com"
    for addr in (
        "127.0.0.1",
        "10.0.0.1",
        "169.254.169.254",
        "192.168.0.1",
        "0.0.0.0",
        "224.0.0.1",
        "100.64.0.1",
        "::1",
        "::ffff:127.0.0.1",
        "fc00::1",
        "fe80::1",
    ):
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (addr, 443))],
        )
        with pytest.raises(PaperUnavailable):
            PublicWebsite.addresses("first-company.com")
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_document_proof_bound_and_readback_not_discovery(monkeypatch):
    from backend.ile_engine.language import interpret_for_work

    async def language(goal, **kw):
        return interpret_for_work(goal, kw["consumer"], records=kw.get("records"))

    monkeypatch.setattr("backend.core.execution.work_adapter.prepare_work_language", language)
    source = PublicWebsite()
    calls = []

    def read(origin):
        calls.append(origin)
        return HTML

    monkeypatch.setattr(source, "_download", read)
    rows = source.discover("t", C, 1)
    payload = {
        "goal": GOAL,
        "criteria": C,
        "source_mode": "public_website",
        "execution": "ile_read_only",
        "effect_kind": "public_source_read",
    }
    artifact = await perform_research("t", "cmd", payload, rows)

    class Reader:
        website_source = source

        def record(self, t, rid):
            return source.record(t, rid)

    assert (
        artifact["ok"] and artifact["source_assertions"][0]["sections"][0][0]["text"] == "Services"
    )
    intent = {"effects": {"work": payload}}
    assert evaluate_work(intent, "work", artifact, Reader(), "t") and len(calls) == 2
    assert not evaluate_work(
        intent, "work", dict(artifact, website="https://other.com/"), Reader(), "t"
    )
    altered = deepcopy(artifact)
    altered["source_assertions"][0]["sections"][0][0]["text"] = "invented"
    assert not evaluate_work(intent, "work", altered, Reader(), "t")
    assert source.status()["cache_hits"] >= 1
    source.discover("t", C, 1)
    assert evaluate_work(intent, "work", artifact, Reader(), "t") and len(calls) == 4


def test_same_canonical_authority_requires_new_marker():
    class Provider:
        source_mode = "austin_issued_permits"

        def source_for(self, c):
            return "public_website" if PublicWebsite.supports(c) else None

        def supports_research(self, c):
            return self.source_for(c) is not None

    app = Application.__new__(Application)
    app.provider = Provider()
    payload = {
        "criteria": C,
        "execution": "ile_read_only",
        "source_mode": "public_website",
        "effect_kind": "public_source_read",
    }
    intent = {"metadata": {"entry": "mission"}, "effects": {"work": payload}}
    assert app.source_intent_allowed(intent) and not app.model_required(intent)
    assert not app.source_intent_allowed(
        dict(intent, effects={"work": dict(payload, source_mode="austin_issued_permits")})
    )
    assert not app.source_intent_allowed(dict(intent, metadata={"entry": "schedule"}))
