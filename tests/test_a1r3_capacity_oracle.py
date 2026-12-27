"""Independent subset oracle for resource-vector portfolio allocation."""

import itertools
import random
from backend.economy.treasury.allocation import Allocation

import pytest


pytestmark = pytest.mark.unit


def test_role_capacity_randomized_oracle():
    rng = random.Random(223229)
    for _ in range(240):
        ids = [str(i) for i in range(rng.randrange(1, 9))]
        roles = {
            str(i): {"reviewer": rng.randrange(1, 3), "researcher": rng.randrange(1, 3)}
            for i in range(5)
        }
        free = {"reviewer": rng.randrange(5), "researcher": rng.randrange(5)}
        terms = {
            i: {"liability_cents": rng.randrange(1, 5) * 100, "workforce_id": str(rng.randrange(5))}
            for i in ids
        }
        score = {i: rng.randrange(-50, 700) for i in ids}
        eligible = {i: rng.choice([True, True, False]) for i in ids}
        cash = rng.randrange(1, 12) * 100
        width = rng.randrange(1, 5)
        candidates = []
        for n in range(min(width, len(ids)) + 1):
            for subset in itertools.combinations(ids, n):
                teams = [terms[i]["workforce_id"] for i in subset]
                cost = sum(terms[i]["liability_cents"] for i in subset)
                if len(set(teams)) != len(teams) or cost > cash:
                    continue
                if not all(eligible[i] and score[i] > 0 for i in subset):
                    continue
                if not all(sum(roles[w][r] for w in teams) <= v for r, v in free.items()):
                    continue
                candidates.append((sum(score[i] for i in subset), -cost, tuple(sorted(subset))))
        expected = max(candidates)
        alts = [{"id": i, "net": score[i], "eligible": eligible[i]} for i in ids]
        rng.shuffle(alts)
        actual = Allocation.select_portfolio(
            alts, terms, capacity=cash, max_members=width, resources={"roles": roles, "free": free}
        )
        assert (
            actual["net_cents"],
            -actual["liability_cents"],
            tuple(actual["selected"]),
        ) == expected
        assert actual == Allocation.select_portfolio(
            alts[::-1],
            terms,
            capacity=cash,
            max_members=width,
            resources={"roles": roles, "free": free},
        )
