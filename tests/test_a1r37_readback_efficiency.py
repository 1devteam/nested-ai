"""Current readback memoization and historical catch-up are distinct contracts."""

import pytest
from backend.core.execution.readback import readback
from backend.core.execution.identity import identity, fingerprint
from backend.core.execution.contracts import ProviderReceipt
from backend.observation.verified_outcome import VerifiedOutcomeObserver
from backend.ile_engine.sql_store import HistoricalEntries


class Reader:
    profile = "configured-paper"
    source_mode = "fixture"

    def __init__(self):
        self.calls = []
        self.value = {"value": 1}

    def read(self, t, i):
        self.calls.append(("read", t, i))
        return self.value

    def artifact(self, t, i):
        self.calls.append(("artifact", t, i))
        return self.value

    def record(self, t, i):
        self.calls.append(("record", t, i))
        return self.value

    def payment(self, t, i):
        self.calls.append(("payment", t, i))
        return self.value

    def acceptance(self, t, i):
        self.calls.append(("acceptance", t, i))
        return self.value

    def payments_for_contract(self, t, i):
        self.calls.append(("inventory", t, i))
        return [self.value]


def test_readback_scope_is_bounded_fresh_and_tenant_specific():
    reader = Reader()
    a = readback(reader)
    assert readback(a) is a
    # Copy-on-read prevents consumers from mutating other checks' evidence.
    original = a.artifact("t", "a")
    original["value"] = 88
    reader.value = {"value": 2}
    assert a.artifact("t", "a") == {"value": 1}
    assert a.artifact("other", "a") == {"value": 2}
    assert a.read("t", "a") == {"value": 2}
    assert readback(reader).artifact("t", "a") == {"value": 2}
    assert reader.calls == [
        ("artifact", "t", "a"),
        ("artifact", "other", "a"),
        ("read", "t", "a"),
        ("artifact", "t", "a"),
    ]


def test_mutable_financial_and_public_source_reads_never_cached():
    reader = Reader()
    r = readback(reader)
    assert r.payment("t", "x") == {"value": 1}
    assert r.acceptance("t", "x") == {"value": 1}
    assert r.payments_for_contract("t", "x") == [{"value": 1}]
    reader.value = {"value": 2}
    assert r.payment("t", "x") == {"value": 2}
    assert r.acceptance("t", "x") == {"value": 2}
    assert r.payments_for_contract("t", "x") == [{"value": 2}]
    reader.source_mode = "austin_issued_permits"
    assert r.record("t", "public") == {"value": 2}
    reader.value = {"value": 3}
    assert r.record("t", "public") == {"value": 3}
    assert len(reader.calls) == 8


def test_missing_receipt_not_cached_and_cap_falls_back():
    reader = Reader()
    r = readback(reader)
    reader.value = None
    assert r.read("t", "x") is None
    reader.value = {"ok": True}
    assert r.read("t", "x") == {"ok": True}
    r.MAX_ENTRIES = 1
    r.read("t", "y")
    r.read("t", "y")
    assert len(reader.calls) == 4


def history():
    t = "tenant-a"
    key = identity(t, "command")
    payload = {
        "criteria": {
            "category": "plumbing companies",
            "city": "Austin",
            "quantity": 2,
            "capability": "researcher",
        }
    }
    intent = {"effects": {"work": payload}}
    p = ProviderReceipt(
        t,
        "user-a",
        key,
        "work",
        1,
        fingerprint(payload),
        "SUCCESS",
        "artifact",
        25,
        "receipt",
        "artifact",
    )
    acceptance = fingerprint({"work": p.artifact})
    row = {
        "tenant": t,
        "principal": "user-a",
        "state": "succeeded",
        "intent": intent,
        "intent_digest": fingerprint(intent),
        "acceptance": acceptance,
        "terminal_receipt": fingerprint([key, acceptance]),
    }
    rid = identity(t, p.provider_id)
    state = {
        "commands": {key: row},
        "receipts": {
            rid: {
                "command": key,
                "effect": "work",
                "outcome": "SUCCESS",
                "generation": 1,
                "digest": p.digest,
            }
        },
        "proofs": {rid: vars(p)},
        "journals": {
            identity(t, "usage:" + p.provider_id): {
                "tenant": t,
                "postings": {"cash": -25, "expense": 25},
            }
        },
    }
    return t, key, state, p, payload


@pytest.mark.asyncio
async def test_historical_catchup_does_not_treat_partial_or_invalid_binding_as_complete():
    t, key, state, p, payload = history()
    observer = VerifiedOutcomeObserver(None, None)
    expected = observer.delivery_frame(t, key, payload, p, True)

    async def entries(tenant, ids):
        assert tenant == t
        return HistoricalEntries(expected[:1], ())

    observer.history_entries = entries
    assert not await observer.completed_work_history(t, key, state)

    async def complete(tenant, ids):
        return HistoricalEntries(expected, (expected[0].identity,))

    observer.history_entries = complete
    # A withdrawal is not resurrected by historical recovery. This checks
    # publication completeness only; the active induction still sees withdrawal.
    assert await observer.completed_work_history(t, key, state)
    assert not await observer.completed_work_history("other", key, state)
    state["commands"][key]["acceptance"] = "tampered"
    assert not await observer.completed_work_history(t, key, state)
