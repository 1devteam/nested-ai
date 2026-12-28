"""Classifications are independent result evidence, not installed rules or authority."""

from dataclasses import replace

import pytest

from backend.core.execution.identity import fingerprint
from backend.economy.treasury.allocation import ReportOffer, opportunity_terms
from backend.economy.treasury.experience import service_scope_category
from backend.ile_engine.ile import Observation, ObservationLedger, Relation, induce_relations
from backend.observation.verified_outcome import VerifiedOutcomeObserver as Observer

pytestmark = pytest.mark.unit


def prepared(i, label=None):
    tenant = "t"
    command = f"parent-{i}"
    review = {
        "provider_id": f"provider-{i}",
        "command": f"child-{i}",
        "artifact_digest": f"digest-{i}",
    }
    event = "verified:" + fingerprint([tenant, review["provider_id"]])
    sig = ((f"service-{i}", f"city-{i}", 2),)
    scope = "category:" + service_scope_category(sig)
    state = {
        "plans": {
            command: {
                "nodes": {
                    "research": {
                        "criteria": {"category": sig[0][0], "city": sig[0][1], "quantity": 2}
                    }
                }
            }
        }
    }
    ctx = (review["command"], review["artifact_digest"], scope)
    node = "review:" + review["artifact_digest"]
    rows = (
        Observation(
            event + ":scope-review",
            event,
            event,
            "independent-fixture-review-receipt",
            "capability:reviewer",
            "reviewed_artifact",
            node,
            context=ctx,
            polarity="supports",
        ),
        Observation(
            event + ":scope-definition",
            event,
            event,
            "independent-fixture-report-inventory",
            node,
            "covers_service_scope",
            scope,
            context=ctx,
            polarity="supports",
        ),
    )
    evidence = {
        "status": "settled",
        "payment": {"provider_id": "payment-" + str(i)},
        "terms": {"service_classification": label},
        "review_binding": review,
        "decision": {
            "status": "ACCEPTED",
            "command": command,
            "artifact": review["artifact_digest"],
            "digest": "decision-" + str(i),
        },
    }
    return scope, rows, state, evidence


def test_native_producer_has_no_hardcoded_label_or_alias():
    ledger = ObservationLedger()
    target, rows, state, evidence = prepared(0)
    ledger = ledger.append_frame(rows)
    relation = Relation("capability:reviewer", ("class:unknown-business-label",), target)
    assert not Observer.commercial_classification_frame("t", state, evidence, ledger)
    assert induce_relations(ledger, focus=relation).find(relation) is None
    for i in (1, 2):
        _, rows, state, evidence = prepared(i, "unknown-business-label")
        ledger = ledger.append_frame(rows)
        label = Observer.commercial_classification_frame("t", state, evidence, ledger)[0]
        assert label.evidence_group == rows[0].evidence_group
        assert label.relationship == relation.path[0]
        assert label.dependencies == tuple(r.identity for r in rows)
        ledger = ledger.append(label)
        assert bool(induce_relations(ledger, focus=relation).find(relation)) == (i == 2)
    learned = induce_relations(ledger, focus=relation).find(relation)
    assert learned.depth > 0
    assert not any(
        r.object == target and r.relationship == relation.path[0] for r in ledger.active()
    )
    assert induce_relations(ledger.withdraw(label.identity), focus=relation).find(relation) is None
    _, rows, state, evidence = prepared(3, "other-label")
    ledger = ledger.append_frame(rows)
    conflict = Observer.commercial_classification_frame("t", state, evidence, ledger)[0]
    ledger = ledger.append(conflict)
    assert induce_relations(ledger, focus=relation).find(relation) is None
    assert induce_relations(ledger.withdraw(conflict.identity), focus=relation).find(relation)


def test_classification_only_after_verified_paid_matching_scope():
    _, rows, state, evidence = prepared(1, "market-label")
    good = ObservationLedger().append_frame(rows)
    assert Observer.commercial_classification_frame("t", state, evidence, good)
    assert not Observer.commercial_classification_frame("foreign", state, evidence, good)
    assert not Observer.commercial_classification_frame("t", state, evidence, ObservationLedger())
    assert not Observer.commercial_classification_frame(
        "t", state, {**evidence, "status": "declined", "payment": None}, good
    )
    assert not Observer.commercial_classification_frame(
        "t", state, {**evidence, "payment": None}, good
    )
    assert not Observer.commercial_classification_frame(
        "t", state, {**evidence, "terms": {"service_classification": "authorize:send"}}, good
    )
    assert not Observer.commercial_classification_frame(
        "t",
        state,
        {**evidence, "review_binding": {**evidence["review_binding"], "artifact_digest": "wrong"}},
        good,
    )
    invalid = ObservationLedger().append_frame((rows[0], replace(rows[1], object="wrong")))
    assert not Observer.commercial_classification_frame("t", state, evidence, invalid)

    for wrong in (
        replace(rows[0], origin="untrusted"),
        replace(rows[0], polarity="neutral"),
        replace(rows[0], context=("incorrect",)),
    ):
        altered = ObservationLedger().append_frame((wrong, rows[1]))
        assert not Observer.commercial_classification_frame("t", state, evidence, altered)


def test_report_classification_wire_backward_compatible_and_strict():
    offer = ReportOffer(
        "a", "t", "artifact:review", "reviewer", 1000, 400, 500, "p", "l", "w", "g", "paper:USD"
    )
    assert "service_classification" not in opportunity_terms(offer)
    term = replace(offer, service_classification="independent-label")
    assert opportunity_terms(term)["service_classification"] == "independent-label"
    for bad in ("", "Class", "send:email", "x" * 65, {"label": "foo"}):
        with pytest.raises(ValueError):
            replace(offer, service_classification=bad)
