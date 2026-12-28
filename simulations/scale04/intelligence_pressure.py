"""Progressive actual SQL/ASGI reasoning stress through the existing TGSE runner."""

from unittest.mock import patch
from simulations.a1r7.run import World as R7World
from simulations.scale04 import run as base
from simulations.scale04.intelligence_evidence import checkpoint
from simulations.scale02.run import T
from backend.ile_engine.ile import Observation, Relation, induce_relations
from backend.ile_engine.sql_store import SQLAlchemyObservationStore


class PressureWorld(R7World):
    async def pressure_ladder(self):
        await self.boot()
        status, response = await self.query(
            "Find 2 roofers in Austin. Do not contact anyone.", "pressure-actual-skill"
        )
        self.check("actual baseline work admitted", status, 201)
        view = await self.terminal(response["id"])
        self.check("actual baseline work completed", view["status"], "completed")
        await self.wait_observation(response["id"])
        relation = Relation(
            "capability:researcher", ("produces", "matches"), "category:roofing companies"
        )
        url = (
            "/api/v1/meta-learning/qualification?capability=researcher&category=roofing%20companies"
        )
        status, baseline = await self.observe_http("GET", url)
        self.check(
            "initial authentic skill qualified", (status, baseline["mode"]), (200, "qualified")
        )
        original = checkpoint(self, "pressure-before", T)
        store = SQLAlchemyObservationStore(self.sessions, T)
        rows = []
        total = 0

        async def measure(tier, stage, expected=None):
            current = await self.ledger()
            full = current.induction
            focused = induce_relations(current.ledger, focus=relation)
            status, q = await self.observe_http("GET", url)
            mode = (
                "indeterminate"
                if focused.truncated
                else "qualified" if focused.find(relation) else "unqualified"
            )
            self.check(
                f"{tier} {stage}: actual API agrees with complete focused proof",
                (status, q["mode"]),
                (200, mode),
            )
            if expected:
                self.check(f"{tier} {stage}: decisive expectation", q["mode"], expected)
            if q["mode"] == "qualified":
                self.check(
                    f"{tier} {stage}: original independently bound proof unchanged", q, baseline
                )
            if not full.truncated:
                self.check(
                    f"{tier} {stage}: focused and complete whole proof agree",
                    focused.find(relation) == full.find(relation),
                    True,
                )
            rows.append(
                {
                    "tier": tier,
                    "stage": stage,
                    "observations": len(current.ledger.observations),
                    "active": len(current.ledger.active()),
                    "bytes": len(current.ledger.encode()),
                    "whole": {
                        "work": full.work_used,
                        "hypotheses": len(full.hypotheses),
                        "truncated": full.truncated,
                    },
                    "focused": {
                        "work": focused.work_used,
                        "hypotheses": len(focused.hypotheses),
                        "truncated": focused.truncated,
                    },
                    "qualification": q,
                }
            )
            self.record_result("reasoning-pressure", rows)

        await measure(0, "baseline", "qualified")
        for level in (16, 48, 96, 192, 384):
            event = f"pressure-tier-{level}"
            new = tuple(
                Observation(
                    f"pressure-{i}",
                    event,
                    f"synthetic-{i}",
                    "synthetic-density",
                    f"pressure-x{i//2}" if i % 2 == 0 else "pressure-hub",
                    "stress_edge",
                    "pressure-hub" if i % 2 == 0 else f"pressure-x{i//2}",
                    polarity="supports",
                )
                for i in range(total, level)
            )
            await store.append_frame(new)
            total = level
            await measure(level, "disconnected", "qualified")
            entry = Observation(
                event + ":entry",
                event + ":entry",
                event + ":entry",
                "synthetic-density",
                relation.subject,
                "stress_edge",
                "pressure-hub",
                polarity="supports",
            )
            exit = Observation(
                event + ":exit",
                event + ":exit",
                event + ":exit",
                "synthetic-density",
                "pressure-hub",
                "stress_edge",
                relation.object,
                polarity="supports",
            )
            await store.append_frame((entry,))
            await measure(level, "one_way", "qualified")
            await store.append_frame((exit,))
            await measure(level, "relevant")
            await store.withdraw(exit.identity)
            await store.withdraw(entry.identity)
            await measure(level, "recovered", "qualified")
        self.check(
            "ladder actually exposed global and relevant pressure",
            any(x["whole"]["truncated"] for x in rows)
            and any(x["stage"] == "relevant" and x["focused"]["truncated"] for x in rows),
            True,
        )
        against = Observation(
            "external-explicit-counterevidence",
            "counterevidence",
            "counterevidence",
            "synthetic-correction",
            "outside",
            "notes",
            "unrelated",
            contradictions=(baseline["dependencies"][0],),
            polarity="neutral",
        )
        await store.append_frame((against,))
        await measure(total, "external_explicit_correction", "unqualified")
        await store.withdraw(against.identity)
        await measure(total, "correction_recovered", "qualified")
        await self.stop_api()
        await self.start_api()
        await measure(total, "restart_recovered", "qualified")
        final = checkpoint(self, "pressure-after", T)
        self.check(
            "pressure did not mutate canonical work",
            original["digests"]["state"],
            final["digests"]["state"],
        )
        self.check(
            "pressure did not mutate authority",
            original["digests"]["authority"],
            final["digests"]["authority"],
        )
        self.check(
            "pressure and readback generated no additional charges",
            original["cash_cents"],
            final["cash_cents"],
        )
        await self.no_model()


async def extras(w, i):
    try:
        if i != 281:
            raise ValueError(i)
        await w.pressure_ladder()
    finally:
        await w.halt()


if __name__ == "__main__":
    with patch.object(base, "PostgresWorld", PressureWorld), patch.object(base, "extras", extras):
        raise SystemExit(base.main())
