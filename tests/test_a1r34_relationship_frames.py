import pytest
from backend.ile_engine.ile.frames import source_frame, frame_read
from backend.ile_engine.ile import Relation
from backend.ile_engine.ile.induction import induce_relations
from backend.ile_engine.sql_store import replay_evidence


def test_reconstruct_and_correct_source_fact_views():
    record = {
        "id": "permit:42",
        "name": "Company A",
        "category": "HVAC",
        "city": "Austin",
        "evidence": "https://example.invalid/42",
    }
    anchor = source_frame(
        "read:42",
        "read",
        "read",
        ("command", "digest"),
        record,
        {"issue_date": "2026-12-24", "contractor_trade": "Mechanical Contractor"},
        "2026-12-27T00:00:00+00:00",
        "receipt",
    )
    assert frame_read(anchor)["record"] == record
    assert frame_read(anchor)["role_values"]["assertion:issue_date"] == "2026-12-24"
    ledger = replay_evidence([anchor.as_dict()], [])
    assert len(ledger.observations) == 1 + 2 * 7
    rel = Relation(anchor.identity, ("source-record:has:name",), anchor.identity + ":value:name")
    inverse = Relation(anchor.identity + ":value:name", ("source-record:in:name",), anchor.identity)
    assert induce_relations(ledger, focus=rel).find(rel)
    assert induce_relations(ledger, focus=inverse).find(inverse)
    assert not induce_relations(
        ledger, focus=Relation(anchor.identity, ("source-record:has:name",), "Company A")
    ).find(Relation(anchor.identity, ("source-record:has:name",), "Company A"))
    withdrawn = replay_evidence([anchor.as_dict()], [anchor.identity])
    assert induce_relations(withdrawn, focus=rel).find(rel) is None
    assert len(withdrawn.observations) == len(ledger.observations)


def test_invalid_stored_type_cannot_be_normalized_to_valid_evidence():
    anchor = source_frame(
        "source:1", "event", "event", ("c",), {"name": "X"}, None, None, "receipt"
    )
    bad = anchor.as_dict()
    bad["context"] = "x"
    with pytest.raises(ValueError):
        replay_evidence([bad], [])
