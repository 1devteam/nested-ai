"""Failure boundaries of existing R5 owners without monkeypatching runtime authority."""

from backend.core.execution.acceptance import evaluate_work
from backend.core.execution.identity import fingerprint
from backend.core.execution.paper_gateway import PaperGateway, PaperUnavailable
from backend.core.execution.application import Application
import os
import pytest


pytestmark = pytest.mark.unit


class Reader:
    profile = "configured-paper"

    def __init__(self):
        self.row = {
            "id": "one",
            "name": "Company",
            "category": "hvac companies",
            "city": "Houston",
            "evidence": "https://example.invalid",
        }

    def record(self, tenant, rid):
        return self.row if rid == "one" else None


def test_native_receipt_binds_record_content_not_only_identifier():
    r = Reader()
    payload = {
        "criteria": {
            "category": "hvac companies",
            "city": "Houston",
            "quantity": 1,
            "capability": "researcher",
        },
        "execution": "ile_read_only",
    }
    intent = {"effects": {"work": payload}}
    a = {
        "ok": True,
        "ids": ["one"],
        "category": "hvac companies",
        "city": "Houston",
        "capability": "researcher",
        "no_contact": True,
        "execution": "ile_read_only",
        "records": [dict(r.row)],
        "records_digest": fingerprint([r.row]),
    }
    assert evaluate_work(intent, "work", a, r, "tenant")
    r.row["evidence"] = "https://example.invalid/changed"
    assert not evaluate_work(intent, "work", a, r, "tenant")
    a["ids"] = [{}]
    assert not evaluate_work(intent, "work", a, r, "tenant")


def test_untyped_configured_proof_rejected():
    assert not evaluate_work(
        {"effects": {"work": {"operation": "unknown"}}}, "work", {"ok": True}, Reader(), "tenant"
    )


def test_fifo_is_rejected_without_wait(tmp_path):
    p = tmp_path / "f"
    os.mkfifo(p, 0o600)
    with pytest.raises(PaperUnavailable):
        PaperGateway("http://127.0.0.1:9", p, ["tenant"])


def test_operation_resource_classification():
    app = Application.__new__(Application)
    native = {
        "effect_kind": "fixture_read_only",
        "execution": "ile_read_only",
        "criteria": {},
        "credit_budget": None,
    }
    assert not app.model_required({"effects": {"work": native}})
    assert app.model_required({"effects": {"work": {**native, "credit_budget": 5}}})
    assert app.model_required({"effects": {"work": {**native, "operation": "unknown"}}})
    assert app.model_required({"effects": {"work": {"criteria": {}}}})
    assert app.model_required({"workforce_plan": "x", "effects": {}})
    assert not app.model_required({"effects": {"compensate": {"operation": "fixture_remove_post"}}})
