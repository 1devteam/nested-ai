"""Query-scoped candidate discovery is not another learning authority."""

from backend.ile_engine.ile import Observation, ObservationLedger, Relation, induce_relations
from backend.ile_engine.memory_index import Catalog, structure, selected_induction


def fact(i, g, s, p, o, polarity="supports", dependencies=(), contradictions=()):
    return Observation(
        i,
        g,
        g,
        "fixture:" + p,
        s,
        p,
        o,
        context=(g,),
        polarity=polarity,
        dependencies=dependencies,
        contradictions=contradictions,
    )


def project(rows, query, withdrawn=()):
    c = Catalog([(r.identity, structure(r)) for r in rows], withdrawn)
    ids = c.choose(focuses=(query,))
    by = {r.identity: r.as_dict() for r in rows}
    p = c.hydrate(ids, {k: by[k] for k in c.hydration_keys(ids)})
    return selected_induction(p, query), p


def test_dense_disconnected_group_cannot_hold_independent_proof():
    direct = fact("proof", "p", "a", "confirms", "b")
    dense = [
        fact(f"noise:{i}:{j}", "noise", f"n{i}", "noise", f"n{j}")
        for i in range(12)
        for j in range(12)
        if i != j
    ]
    result, p = project([direct] + dense, Relation("a", ("confirms",), "b"))
    assert not result.truncated and p.decoded == 1
    assert result.find(Relation("a", ("confirms",), "b")).dependencies == ("proof",)


def test_mixed_group_candidate_contributions_preserve_all_competing_aliases():
    def frame(g, label):
        return [
            fact(g + ":a", g, g + ":s", "p", g + ":m"),
            fact(g + ":b", g, g + ":m", "q", g + ":o"),
            fact(g + ":c", g, g + ":s", label, g + ":o"),
        ]

    a = frame("mixed", "alias")
    b = frame("second", "alias")
    dense = [
        fact(f"noise:{i}:{j}", "mixed", f"n{i}", "noise", f"n{j}")
        for i in range(12)
        for j in range(12)
        if i != j
    ]
    novel = frame("novel", "not_assigned")[:2]
    q = Relation("novel:s", ("alias",), "novel:o")
    result, p = project(a + dense + b + novel, q)
    expected = induce_relations(ObservationLedger(tuple(a + b + novel)), focus=q).find(q)
    assert not result.truncated and result.find(q) == expected and p.decoded == 8
    conflict = frame("conflict", "other")
    result, p = project(a + dense + b + novel + conflict, q)
    assert not result.truncated and result.find(q) is None
    assert p.decoded == 11
    result, _ = project(a + dense + b + novel + conflict, q, ("conflict:c",))
    assert not result.truncated and result.find(q) == expected


def test_lazy_alias_fixed_point_retains_second_rule_and_external_invalidation():
    # The query corridor initially contains p,q,t. First alias is x,
    # then x,t can make y; the second group must be reconsidered.
    def frame(g, p, q, label):
        return [
            fact(g + ":a", g, g + ":s", p, g + ":m"),
            fact(g + ":b", g, g + ":m", q, g + ":o"),
            fact(g + ":c", g, g + ":s", label, g + ":o"),
        ]

    rows = (
        frame("later1", "x", "t", "y")
        + frame("later2", "x", "t", "y")
        + frame("early1", "p", "q", "x")
        + frame("early2", "p", "q", "x")
    )
    rows += [
        fact("a", "test", "source", "p", "mid"),
        fact("b", "test", "mid", "q", "next"),
        fact("c", "test", "next", "t", "end"),
    ]
    q = Relation("source", ("y",), "end")
    # Compare exact canonical reference even when recursion is held by
    # reinforcement rules. Ensure both layers' eligible candidate IDs are kept.
    expected = induce_relations(ObservationLedger(tuple(rows)), focus=q)
    result, p = project(rows, q)
    assert result.truncated == expected.truncated and result.find(q) == expected.find(q)
    assert {"later1:c", "later2:c", "early1:c", "early2:c"} <= {
        o.identity for o in p.ledger.observations
    }
    # External invalidation is selected by explicit lineage, not shared topic.
    rows.append(
        fact("invalidator", "remote", "other", "notes", "outside", contradictions=("early1:c",))
    )
    expected = induce_relations(ObservationLedger(tuple(rows)), focus=q)
    actual, p = project(rows, q)
    assert actual.find(q) == expected.find(q) and actual.truncated == expected.truncated
    assert "invalidator" in {o.identity for o in p.ledger.observations}
