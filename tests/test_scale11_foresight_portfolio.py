"""Forecast H113 and bounded subset oracle against the actual Allocation owner."""

import itertools
import random
import unittest
from backend.economy.treasury.allocation import Allocation

import pytest


pytestmark = pytest.mark.unit


class PortfolioOracle(unittest.TestCase):
    def test_forecast_not_greedy(self):
        alts = [
            {"id": k, "eligible": True, "net": n} for k, n in (("A", 500), ("B", 400), ("C", 400))
        ]
        terms = {
            k: {"liability_cents": c, "workforce_id": k}
            for k, c in (("A", 600), ("B", 300), ("C", 300))
        }
        pick = Allocation.select_portfolio(alts, terms, capacity=600, max_members=2)
        self.assertEqual(
            (pick["selected"], pick["net_cents"], pick["liability_cents"]), (["B", "C"], 800, 600)
        )
        self.assertEqual(
            Allocation.select_portfolio(alts[::-1], terms, capacity=600, max_members=2), pick
        )

    def test_exhaustive_subset_oracle(self):
        rng = random.Random(118)
        for _ in range(300):
            n = rng.randrange(1, 10)
            capacity = rng.randrange(0, 1501)
            count = rng.randrange(0, 5)
            ids = [str(i) for i in range(n)]
            terms = {
                i: {
                    "liability_cents": rng.randrange(1, 8) * 100,
                    "workforce_id": str(rng.randrange(1, 5)),
                }
                for i in ids
            }
            scores = {i: rng.randrange(-100, 801) for i in ids}
            eligible = {i: rng.choice((True, True, False)) for i in ids}
            busy = {str(rng.randrange(1, 5))} if rng.random() < 0.3 else set()
            alts = [{"id": i, "eligible": eligible[i], "net": scores[i]} for i in ids]
            possible = []
            for m in range(min(count, n) + 1):
                for subset in itertools.combinations(ids, m):
                    wf = [terms[i]["workforce_id"] for i in subset]
                    total = sum(terms[i]["liability_cents"] for i in subset)
                    if (
                        total <= capacity
                        and len(wf) == len(set(wf))
                        and not busy.intersection(wf)
                        and all(eligible[i] and scores[i] > 0 for i in subset)
                    ):
                        possible.append(
                            (sum(scores[i] for i in subset), -total, tuple(sorted(subset)))
                        )
            expected = max(possible)
            rng.shuffle(alts)
            actual = Allocation.select_portfolio(
                alts, terms, capacity=capacity, max_members=count, busy_workforces=busy
            )
            self.assertEqual(
                (actual["net_cents"], -actual["liability_cents"], tuple(actual["selected"])),
                expected,
            )

    def test_bad_inputs_and_duplicate_identity(self):
        a = {"id": "a", "eligible": True, "net": 1}
        t = {"a": {"liability_cents": 1, "workforce_id": "w"}}
        for cap, num in [(-1, 1), (50001, 1), (1, 9), (True, 1)]:
            with self.assertRaises(ValueError):
                Allocation.select_portfolio([a], t, capacity=cap, max_members=num)
        with self.assertRaises(ValueError):
            Allocation.select_portfolio([a, a], t, capacity=1, max_members=1)
        with self.assertRaises(ValueError):
            Allocation.select_portfolio([a], {}, capacity=1, max_members=1)

    def test_no_action_and_workforce_conflict(self):
        a = [{"id": i, "eligible": True, "net": n} for i, n in (("x", 10), ("y", 12), ("z", 8))]
        t = {
            i: {"liability_cents": 1, "workforce_id": w}
            for i, w in (("x", "w"), ("y", "w"), ("z", "v"))
        }
        self.assertEqual(
            Allocation.select_portfolio(a, t, capacity=3, max_members=3)["selected"], ["y", "z"]
        )
        self.assertEqual(
            Allocation.select_portfolio(
                a, t, capacity=3, max_members=3, busy_workforces=["w", "v"]
            )["selected"],
            [],
        )


if __name__ == "__main__":
    unittest.main()
