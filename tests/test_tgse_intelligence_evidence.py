"""The simulation judge itself must reject changed non-intervention evidence."""

import copy
import pytest

from simulations.scale04.intelligence_evidence import (
    EvidenceError,
    compare_terms,
    digest,
    verify_intervention,
    validate_checkpoint,
)

pytestmark = pytest.mark.unit


def checkpoint_fixture():
    row = {"identity": "use", "dependencies": [], "contradictions": []}
    state = [{"bucket": "journals", "body": {"postings": {"cash": 100}}}]
    cp = {
        "tenant": "t",
        "state": state,
        "ledger": {"observations": [row], "withdrawn": []},
        "authority": {"fixture_governance": {"scope": "read"}},
        "cash_cents": 100,
    }
    cp["digests"] = {k: digest(cp[k]) for k in ("state", "ledger", "authority")}
    return cp


def test_exact_intervention_and_tampering():
    before = checkpoint_fixture()
    after = copy.deepcopy(before)
    after["ledger"]["withdrawn"] = ["use"]
    after["digests"]["ledger"] = digest(after["ledger"])
    assert verify_intervention(before, after, ["use"])["only_declared_intervention"]
    with pytest.raises(EvidenceError, match="unexpected withdrawal"):
        verify_intervention(before, after, [])
    for field, value in (
        ("state", [{"bucket": "journals", "body": {"postings": {"cash": 200}}}]),
        ("authority", {"fixture_governance": {"scope": "write"}}),
        (
            "ledger",
            {
                "observations": [
                    {"identity": "use", "dependencies": [], "contradictions": [], "changed": True}
                ],
                "withdrawn": ["use"],
            },
        ),
    ):
        changed = copy.deepcopy(after)
        changed[field] = value
        changed["digests"][field] = digest(value)
        if field == "state":
            changed["cash_cents"] = 200
        with pytest.raises(EvidenceError):
            verify_intervention(before, changed, ["use"])
    corrupted = copy.deepcopy(after)
    corrupted["digests"]["ledger"] = "false"
    with pytest.raises(EvidenceError, match="digest mismatch"):
        validate_checkpoint(corrupted)


def test_only_verified_resource_mappings_can_differ():
    a = {
        "identity": "offer",
        "tenant": "t",
        "principal": "p",
        "lead_id": "one",
        "workforce_id": "w1",
        "collectible_cents": 100,
    }
    b = {**a, "lead_id": "two", "workforce_id": "w2"}

    def receipt(offer):
        return {
            "http": [
                {
                    "method": "POST",
                    "url": "/api/v1/revenue/leads",
                    "status": 201,
                    "principal": "p",
                    "body": {"company_name": "fixture"},
                    "response": {
                        "id": offer["lead_id"],
                        "tenant_id": "t",
                        "company_name": "fixture",
                        "status": "new",
                        "source": "manual",
                    },
                },
                {
                    "method": "POST",
                    "url": "/api/v1/workforces",
                    "status": 201,
                    "principal": "p",
                    "body": {"roles": [{"role": "reviewer"}]},
                    "response": {
                        "id": offer["workforce_id"],
                        "tenant_id": "t",
                        "roles": [{"role": "reviewer"}],
                        "pipeline_type": "sequential",
                        "is_active": True,
                    },
                },
            ]
        }

    assert len(compare_terms([a], [b], receipt(a), receipt(b))) == 2
    with pytest.raises(EvidenceError, match="business term mismatch"):
        compare_terms([a], [{**b, "collectible_cents": 200}], receipt(a), receipt(b))
    with pytest.raises(EvidenceError, match="unverified created identity"):
        compare_terms([a], [b], receipt(a), {"http": []})
    c = receipt(b)
    c["http"][0]["response"]["tenant_id"] = "foreign"
    with pytest.raises(EvidenceError, match="scope mismatch"):
        compare_terms([a], [b], receipt(a), c)


def test_dump_order_is_not_ledger_sequence():
    from simulations.scale04.intelligence_evidence import ordered_tenant_rows

    dump = (
        "COPY public.ile_observation_records (id, tenant_id, identity) FROM stdin;\n"
        "4\tt\tdescendant\n2\tt\tparent\n3\tother\tforeign\n\\.\n"
    )
    assert [r["identity"] for r in ordered_tenant_rows(dump, "ile_observation_records", "t")] == [
        "parent",
        "descendant",
    ]
    with pytest.raises(EvidenceError):
        ordered_tenant_rows(dump.replace("4\tt", "2\tt"), "ile_observation_records", "t")
