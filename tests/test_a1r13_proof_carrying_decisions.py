"""General relation requirement, provenance and legacy wire contract."""

import pytest
from backend.ile_engine.ile import Observation, ObservationLedger, Relation
from backend.observation.verified_outcome import (
    VerifiedOutcomeObserver,
    requirement_matches,
    valid_required_proof,
)
from backend.economy.treasury.allocation import ReportOffer, opportunity_terms

pytestmark = pytest.mark.unit

REQ = {"path": ["produces", "matches", "contributed_to"], "category": "commercial:report"}


def evidence():
    ledger = ObservationLedger()
    for i in range(2):
        group = f"work-{i}"
        ledger = ledger.append_frame(
            (
                Observation(
                    group + "a",
                    group,
                    group,
                    "delivery",
                    "capability:reviewer",
                    "produces",
                    "review-artifact",
                    context=(group,),
                    polarity="supports",
                ),
                Observation(
                    group + "b",
                    group,
                    group,
                    "comparison",
                    "review-artifact",
                    "matches",
                    "category:artifact:review",
                    context=(group,),
                    polarity="supports",
                    dependencies=(group + "a",),
                ),
            )
        )
    premise = Relation("capability:reviewer", ("produces", "matches"), "category:artifact:review")
    ledger = ledger.append(
        Observation(
            "application",
            "application",
            "application",
            "independent",
            "category:artifact:review",
            "contributed_to",
            "category:commercial:report",
            polarity="supports",
        )
    )
    bound = tuple(x.identity for x in ledger.observations if x.identity != "application")
    return ledger.append(
        Observation(
            "used",
            "used",
            "used",
            "verified",
            "capability:reviewer",
            premise.predicate,
            premise.object,
            kind="utilization",
            outcome="success",
            dependencies=bound,
        )
    )


def test_requirement_is_not_a_substitute_for_base_or_authority():
    ledger = evidence()
    q = VerifiedOutcomeObserver.qualification_from(ledger, "reviewer", "artifact:review", REQ)
    assert q["mode"] == "qualified" and "used" in q["required_proof"]["dependencies"]
    assert requirement_matches(q, {"required_proof": REQ})
    base = VerifiedOutcomeObserver.qualification_from(ledger, "reviewer", "artifact:review")
    assert base["mode"] == "qualified"
    assert not requirement_matches(base, {"required_proof": REQ})
    assert not requirement_matches(None, {"required_proof": REQ})
    assert not requirement_matches(q, {"required_proof": {**REQ, "category": "different"}})
    assert not requirement_matches(q, {})
    assert not requirement_matches(None, {"required_proof": None})
    revised = ledger.withdraw("used")
    assert (
        VerifiedOutcomeObserver.qualification_from(revised, "reviewer", "artifact:review") == base
    )
    assert (
        VerifiedOutcomeObserver.qualification_from(revised, "reviewer", "artifact:review", REQ)[
            "mode"
        ]
        == "unqualified"
    )
    unknown = {"path": ["produces", "matches", "unseen"], "category": "other"}
    assert (
        VerifiedOutcomeObserver.qualification_from(ledger, "reviewer", "artifact:review", unknown)[
            "mode"
        ]
        == "unqualified"
    )


def test_legacy_offers_serialize_without_optional_requirement():
    one = ReportOffer(
        "a",
        "t",
        "artifact:review",
        "reviewer",
        1000,
        400,
        500,
        "p",
        "lead",
        "wf",
        "goal",
        "paper:USD",
    )
    assert "required_proof" not in opportunity_terms(one)
    premium = ReportOffer(**opportunity_terms(one), required_proof=REQ)
    assert opportunity_terms(premium)["required_proof"] == REQ
    for malformed in (
        {"path": [], "category": "x"},
        {"path": ["ok"], "category": ""},
        {"path": ["a"], "category": "b", "authority": True},
    ):
        assert not valid_required_proof(malformed)
        with pytest.raises(ValueError):
            ReportOffer(**opportunity_terms(one), required_proof=malformed)
