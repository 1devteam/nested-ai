"""Focused proof preserves global rules and refutations; utilization binds causal IDs."""

import pytest

from backend.ile_engine.ile import (
    Observation,
    ObservationLedger,
    Relation,
    induce_relations,
)
from backend.observation.verified_outcome import VerifiedOutcomeObserver

pytestmark = pytest.mark.unit


def row(i, subject, predicate, object_, group=None, polarity="supports", **kwargs):
    return Observation(
        str(i),
        group or str(i),
        group or str(i),
        "origin:" + predicate,
        subject,
        predicate,
        object_,
        context=(group or str(i),),
        polarity=polarity,
        **kwargs,
    )


def frame(ledger, i):
    g = "lesson-" + str(i)
    return ledger.append_frame(
        (
            row(g + "a", "A", "p", "B", g),
            row(g + "b", "B", "q", "C", g),
        )
    )


def test_successful_use_is_causal_and_not_reused_after_replaced_support():
    relation = Relation("A", ("p", "q"), "C")
    deep = Relation("A", ("p", "q", "r"), "D")
    ledger = frame(frame(ObservationLedger().append(row("tail", "C", "r", "D")), 1), 2)
    assert induce_relations(ledger, focus=deep).find(deep) is None
    ids = tuple(x.identity for x in ledger.observations if x.identity != "tail")
    use = Observation(
        "use",
        "use",
        "use",
        "verified",
        "A",
        relation.predicate,
        "C",
        kind="utilization",
        outcome="success",
        dependencies=ids,
    )
    used = ledger.append(use)
    h = induce_relations(used, focus=deep).find(deep)
    assert h and "use" in h.dependencies
    for ident in ids:
        used = used.withdraw(ident)
    fresh = frame(frame(used, 3), 4)
    assert induce_relations(fresh, focus=deep).find(deep) is None
    new_ids = tuple(x.identity for x in fresh.active() if x.identity not in ("tail", "use"))
    fresh = fresh.append(
        Observation(
            "new-use",
            "new-use",
            "new-use",
            "verified",
            "A",
            relation.predicate,
            "C",
            kind="utilization",
            outcome="success",
            dependencies=new_ids,
        )
    )
    found = induce_relations(fresh, focus=deep).find(deep)
    assert found and "new-use" in found.dependencies and "use" not in found.dependencies
    assert induce_relations(fresh.withdraw("new-use"), focus=deep).find(deep) is None


def test_global_rule_examples_and_ambiguity_are_not_lost_by_focus():
    ledger = ObservationLedger()
    for i in range(2):
        g = "rule" + str(i)
        ledger = ledger.append_frame(
            (
                row(g + "a", g + "A", "p", g + "B", g),
                row(g + "b", g + "B", "q", g + "C", g),
                row(g + "c", g + "A", "label", g + "C", g),
            )
        )
    ledger = ledger.append_frame(
        (row("newa", "X", "p", "Y", "new"), row("newb", "Y", "q", "Z", "new"))
    )
    q = Relation("X", ("label",), "Z")
    global_result = induce_relations(ledger)
    targeted = induce_relations(ledger, focus=q)
    assert targeted.find(q) == global_result.find(q)
    conflicting = ledger.append_frame(
        (
            row("ba", "badA", "p", "badB", "bad"),
            row("bb", "badB", "q", "badC", "bad"),
            row("bc", "badA", "other_label", "badC", "bad"),
        )
    )
    assert induce_relations(conflicting, focus=q).find(q) is None
    assert induce_relations(conflicting.withdraw("bc"), focus=q).find(q) == targeted.find(q)
    # Global explicit correction outside the queried component also counts.
    correction = row(
        "correction",
        "outside",
        "notes",
        "outside-result",
        polarity="neutral",
        contradictions=("newa",),
    )
    assert induce_relations(ledger.append(correction), focus=q).find(q) is None


def test_unrelated_dense_graph_does_not_disable_valid_qualification():
    ledger = ObservationLedger().append_frame(
        (
            row("ability", "capability:researcher", "produces", "artifact", "actual"),
            row(
                "definition",
                "artifact",
                "matches",
                "category:roofing companies",
                "actual",
            ),
        )
    )
    q = VerifiedOutcomeObserver.qualification_from(ledger, "researcher", "roofing companies")
    assert q["mode"] == "qualified"
    for i in range(100):
        ledger = ledger.append(
            row(
                "density" + str(i),
                f"x{i//2}" if i % 2 == 0 else "hub",
                "edge",
                "hub" if i % 2 == 0 else f"x{i//2}",
            )
        )
    assert induce_relations(ledger).truncated
    assert (
        VerifiedOutcomeObserver.qualification_from(ledger, "researcher", "roofing companies") == q
    )
    connected = ledger.append(row("bridge", "capability:researcher", "edge", "hub"))
    assert (
        VerifiedOutcomeObserver.qualification_from(connected, "researcher", "roofing companies")
        == q
    )
    connected = connected.append(row("exit", "hub", "edge", "category:roofing companies"))
    assert (
        VerifiedOutcomeObserver.qualification_from(connected, "researcher", "roofing companies")[
            "mode"
        ]
        == "indeterminate"
    )
    assert (
        VerifiedOutcomeObserver.qualification_from(
            connected.withdraw("exit"), "researcher", "roofing companies"
        )
        == q
    )


def test_direct_bound_reports_incomplete_instead_of_raising():
    from backend.ile_engine.ile import InductionPolicy

    ledger = ObservationLedger()
    for i in range(20):
        ledger = ledger.append(row(i, "q", str(i), f"v{i}"))
    assert induce_relations(ledger, InductionPolicy(max_hypotheses=10)).truncated


def test_focused_induction_matches_complete_global_proofs_on_varied_graphs():
    """Differential controls include loops, branches, disconnected entities and refutations."""
    import random

    rng = random.Random(12027)
    compared = 0
    for case in range(40):
        ledger = ObservationLedger()
        entities = [f"entity-{i}" for i in range(9)]
        for i in range(24):
            source, destination = rng.sample(entities, 2)
            predicate = rng.choice(("p", "q", "r"))
            ledger = ledger.append(
                row(
                    f"{case}-{i}",
                    source,
                    predicate,
                    destination,
                    polarity="refutes" if rng.randrange(9) == 0 else "supports",
                )
            )
        full = induce_relations(ledger)
        if full.truncated:
            continue
        candidates = [h.relation for h in full.hypotheses]
        candidates += [
            Relation(rng.choice(entities), ("p", "q"), rng.choice(entities)) for _ in range(5)
        ]
        for target in rng.sample(candidates, min(12, len(candidates))):
            focused = induce_relations(ledger, focus=target)
            assert not focused.truncated
            assert focused.find(target) == full.find(target), (case, target)
            compared += 1
    assert compared >= 400
