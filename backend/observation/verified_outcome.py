"""Read-only committed truth and provider-readback bridge to native ILE evidence.
No command, money, policy or activation writes; ILE's existing tenant ledger is
its sole evidence writer. Independently verified fixture facts only.
"""

from backend.core.execution.acceptance import evaluate_command
from backend.core.execution.lifecycle import fingerprint
from backend.ile_engine.ile import AsyncILELearningRuntime, Observation, Relation
from backend.ile_engine.sql_store import SQLAlchemyObservationStore


class VerifiedOutcomeObserver:
    def __init__(self, repo, session_factory):
        self.repo = repo
        self.session_factory = session_factory

    def runtime(self, tenant):
        return AsyncILELearningRuntime(SQLAlchemyObservationStore(self.session_factory, tenant))

    async def _read(self, call, *args):
        if getattr(self.repo.proof_reader, "profile", None) == "configured-paper":
            import asyncio

            return await asyncio.to_thread(call, *args)
        return call(*args)

    def _work_frame(self, tenant, command):
        db = self.repo.tenant_snapshot(tenant)
        row = db["commands"].get(command)
        if (
            not row
            or row["tenant"] != tenant
            or row["state"] not in ("succeeded", "failed")
            or len(row["intent"]["effects"]) != 1
        ):
            return None
        effect, payload = next(iter(row["intent"]["effects"].items()))
        criteria = payload.get("criteria")
        contract = payload.get("artifact_contract") or payload.get("specialized_contract")
        if not criteria and not contract:
            return None
        receipts = [
            (rid, r)
            for rid, r in db["receipts"].items()
            if r["command"] == command and r["effect"] == effect and r["outcome"] == "SUCCESS"
        ]
        if len(receipts) != 1:
            return None
        rid, r = receipts[0]
        proof = db["proofs"].get(rid)
        if not proof:
            return None
        external = self.repo.proof_reader.read(tenant, proof["provider_id"])
        if (
            not external
            or external.digest != r["digest"]
            or external.command != command
            or external.effect != effect
            or external.principal != row["principal"]
            or external.payload_digest != fingerprint(payload)
        ):
            return None
        delivered = evaluate_command(db, command, self.repo.proof_reader)
        if (row["state"] == "succeeded") != delivered:
            return None
        if delivered and row["acceptance"] != fingerprint({effect: external.artifact}):
            return None
        native_failure = bool(
            payload.get("execution") in ("ile_read_only", "native_contract") and not delivered
        )
        public = bool(payload.get("source_mode"))
        ev = ("verified-native-failure:" if native_failure else "verified:") + fingerprint(
            [tenant, external.provider_id]
        )
        if criteria:
            kind = "verified:research:" + criteria["category"]
            cap = "capability:" + criteria["capability"]
            category = "category:" + criteria["category"]
        else:
            kind = "verified:artifact:" + contract
            cap = "capability:" + payload["role"]
            category = "category:artifact:" + contract
        # Failed native fulfillment does not establish incompetence. The
        # result can reflect an unavailable resource rather than a failed skill.
        frame = (
            Observation(
                ev + ":ability",
                ev,
                ev,
                "independent-public-source-delivery" if public else "independent-fixture-delivery",
                cap,
                "produces",
                kind,
                context=(command, external.digest),
                outcome="accepted" if delivered else "rejected",
                polarity="supports" if delivered else "neutral" if native_failure else "refutes",
            ),
            Observation(
                ev + ":definition",
                ev,
                ev,
                (
                    "independent-public-source-inventory"
                    if public
                    else "independent-fixture-inventory"
                ),
                kind,
                "matches",
                category,
                context=(command, external.digest),
                polarity="supports" if delivered else "neutral",
                dependencies=(ev + ":ability",),
            ),
        )
        if native_failure:
            frame += (
                Observation(
                    ev + ":scope",
                    ev,
                    ev,
                    "independent-fixture-task-fulfillment",
                    ("research-attempt:" if criteria else "artifact-attempt:")
                    + fingerprint(command),
                    "fulfillment",
                    "complete",
                    context=(command, external.digest),
                    outcome="not_fulfilled",
                    polarity="refutes",
                    dependencies=(ev + ":ability",),
                ),
            )
        return frame

    @staticmethod
    def research_scope(criteria):
        return "research-scope:" + fingerprint(
            [criteria["category"], criteria["city"], criteria["quantity"]]
        )

    def scoped_inventory(self, tenant, criteria):
        from backend.core.execution.artifacts import FIELDS

        return [
            {field: r[field] for field in FIELDS}
            for r in self.repo.proof_reader.records(tenant)
            if (r["category"], r["city"]) == (criteria["category"], criteria["city"])
        ][:10]

    def source_shortfall_frame(self, tenant, command, base):
        """Verify actual partial inventory against an independently read snapshot.
        The receipt binds the observed snapshot, not its perpetual present truth.
        """
        db = self.repo.tenant_snapshot(tenant)
        row = db["commands"].get(command, {})
        if row.get("state") != "failed":
            return ()
        payload = row["intent"]["effects"].get("work", {})
        if payload.get("execution") != "ile_read_only" or payload.get("source_mode"):
            return ()
        criteria = payload["criteria"]
        proofs = [v for v in db["proofs"].values() if v["command"] == command]
        if len(proofs) != 1:
            return ()
        ext = self.repo.proof_reader.read(tenant, proofs[0]["provider_id"])
        artifact = self.repo.proof_reader.artifact(tenant, proofs[0]["provider_id"])
        if (
            not ext
            or ext.digest != base[0].context[1]
            or fingerprint(artifact) != ext.artifact
            or not isinstance(artifact, dict)
            or artifact.get("ok") is not False
            or artifact.get("execution") != "ile_read_only"
            or artifact.get("no_contact") is not True
        ):
            return ()
        bound = artifact.get("source_inventory")
        actual = self.scoped_inventory(tenant, criteria)
        if (
            bound != {"count": len(actual), "digest": fingerprint(actual)}
            or len(actual) >= criteria["quantity"]
        ):
            return ()
        selected = artifact.get("records")
        if (
            not isinstance(selected, list)
            or any(r not in actual for r in selected)
            or artifact.get("records_digest") != fingerprint(selected)
        ):
            return ()
        import json

        ev = base[0].event
        return (
            Observation(
                ev + ":source-shortfall",
                ev,
                ev,
                "independent-fixture-source-shortfall",
                self.research_scope(criteria),
                "insufficient_inventory",
                "inventory:" + fingerprint(actual),
                context=base[0].context,
                outcome=json.dumps(
                    {"available": len(actual), "required": criteria["quantity"]}, sort_keys=True
                ),
                polarity="supports",
                dependencies=(ev + ":scope",),
            ),
        )

    def learning_storage(self, tenant):
        """Truthful pressure on the existing finite, immutable evidence ledger.
        Reserve room for admitted work/corrections; never delete evidence to
        keep a misleading healthy status. The exact append bound stays authoritative.
        """
        from backend.ile_engine.sql_store import committed_evidence, _MAX_LEDGER_BYTES

        try:
            with self.repo.engine.connect().execution_options(
                isolation_level="REPEATABLE READ"
            ) as conn:
                with conn.begin():
                    self.repo.scoped(conn, tenant)
                    from sqlalchemy import text

                    if not conn.execute(
                        text(
                            "SELECT has_table_privilege(current_user,'ile_observation_recor"
                            "ds','INSERT')"
                        )
                    ).scalar():
                        raise ValueError("evidence writer unavailable")
                    ledger = committed_evidence(conn, tenant)
            if ledger is None:
                raise ValueError("missing evidence owner")
            rows = len(ledger.observations)
            size = len(ledger.encode())
            return {
                "status": (
                    "ready"
                    if rows <= 4096 - 256 and size <= _MAX_LEDGER_BYTES - 131072
                    else "capacity_hold"
                ),
                "observations": rows,
                "bytes": size,
                "row_limit": 4096,
                "byte_limit": _MAX_LEDGER_BYTES,
                "retains_history": True,
            }
        except Exception:
            return {"status": "unavailable", "retains_history": True}

    def current_source_shortfall(self, tenant, criteria):
        """Consume previously verified scope evidence only when current source agrees.
        Read the existing ledger, not a second knowledge store or policy.
        """
        import json
        from backend.ile_engine.sql_store import committed_evidence

        if (
            not hasattr(self.repo, "engine")
            or getattr(self.repo.proof_reader, "source_mode", "fixture") != "fixture"
        ):
            return None
        with self.repo.engine.connect().execution_options(
            isolation_level="REPEATABLE READ"
        ) as conn:
            with conn.begin():
                self.repo.scoped(conn, tenant)
                ledger = committed_evidence(conn, tenant)
        if ledger is None:
            return None
        active = ledger.active()
        known = {r.identity for r in active}
        entries = [
            r
            for r in active
            if r.origin == "independent-fixture-source-shortfall"
            and r.subject == self.research_scope(criteria)
            and r.relationship == "insufficient_inventory"
            and r.polarity == "supports"
            and all(d in known for d in r.dependencies)
        ]
        if not entries:
            return None
        actual = self.scoped_inventory(tenant, criteria)
        current = "inventory:" + fingerprint(actual)
        for r in reversed(entries):
            if (
                r.object == current
                and json.loads(r.outcome)
                == {"available": len(actual), "required": criteria["quantity"]}
                and len(actual) < criteria["quantity"]
            ):
                return {
                    "reason": "verified_source_shortfall",
                    "available": len(actual),
                    "required": criteria["quantity"],
                    "observation": r.identity,
                }
        return None

    def observed_public_receipt(self, tenant, command, ledger):
        """An already committed competence observation is historical evidence,
        not an instruction to requery a mutable public provider every scan.
        A missing observation still requires actual independent readback.
        """
        state = self.repo.tenant_snapshot(tenant)
        row = state["commands"].get(command)
        if not row or row["state"] != "succeeded":
            return False
        payload = row["intent"].get("effects", {}).get("work", {})
        if not payload.get("source_mode"):
            return False
        matches = [
            (rid, r)
            for rid, r in state["receipts"].items()
            if r["command"] == command and r["effect"] == "work" and r["outcome"] == "SUCCESS"
        ]
        if len(matches) != 1:
            return False
        rid, receipt = matches[0]
        proof = state["proofs"].get(rid)
        if (
            not proof
            or proof["payload_digest"] != fingerprint(payload)
            or proof["principal"] != row["principal"]
            or row["acceptance"] != fingerprint({"work": proof["artifact"]})
        ):
            return False
        ev = "verified:" + fingerprint([tenant, proof["provider_id"]])
        known = {o.identity: o for o in ledger.observations}
        a, b = known.get(ev + ":ability"), known.get(ev + ":definition")
        return bool(
            a
            and b
            and a.origin == "independent-public-source-delivery"
            and b.origin == "independent-public-source-inventory"
            and a.context == b.context == (command, receipt["digest"])
            and a.polarity == b.polarity == "supports"
            and b.dependencies == (a.identity,)
        )

    async def observe(self, tenant, command):
        runtime = self.runtime(tenant)
        previous = None
        if getattr(self.repo.proof_reader, "source_mode", "fixture") != "fixture":
            previous = await runtime.current()
            if await self._read(self.observed_public_receipt, tenant, command, previous.ledger):
                return previous
        frame = await self._read(self._work_frame, tenant, command)
        if frame is None:
            return None
        if previous is None:
            previous = await runtime.current()
        # Upgrade prior R5 negative attribution without editing history. Exact
        # same independently verified receipt, old relation, and old polarity
        # are prerequisites; do not withdraw any valid competence evidence.
        if frame[0].event.startswith("verified-native-failure:"):
            from dataclasses import replace

            old_event = frame[0].event.replace("verified-native-failure:", "verified:", 1)
            old_ability = replace(
                frame[0],
                identity=old_event + ":ability",
                event=old_event,
                evidence_group=old_event,
                polarity="refutes",
            )
            old_definition = replace(
                frame[1],
                identity=old_event + ":definition",
                event=old_event,
                evidence_group=old_event,
                dependencies=(old_ability.identity,),
            )
            known = {x.identity: x for x in previous.ledger.observations}
            for old in (old_ability, old_definition):
                if known.get(old.identity) == old and old.identity not in previous.ledger.withdrawn:
                    previous = await runtime.withdraw(old.identity)
        known = {x.identity: x for x in previous.ledger.observations}
        if all(known.get(r.identity) == r for r in frame):
            result = previous
        else:
            if any(r.identity in known for r in frame):
                raise ValueError("conflicting evidence replay")
            result = await runtime.observe(frame)
        if any(r.origin == "independent-fixture-task-fulfillment" for r in frame):
            # A verified historical source shortfall is immutable; later inventory
            # additions invalidate its current use, not the old observation.
            sid = frame[0].event + ":source-shortfall"
            if not any(r.identity == sid for r in result.ledger.observations):
                shortage = await self._read(self.source_shortfall_frame, tenant, command, frame)
                if shortage:
                    result = await runtime.observe(shortage)
        return result

    @staticmethod
    def qualification_from(ledger, capability, category):
        from backend.ile_engine.ile.induction import induce_relations

        relation = Relation(
            "capability:" + capability, ("produces", "matches"), "category:" + category
        )
        induction = induce_relations(ledger)
        found = induction.find(relation)
        return {
            "capability": capability,
            "category": category,
            "mode": "qualified" if found and not induction.truncated else "unqualified",
            "dependencies": list(found.dependencies) if found and not induction.truncated else [],
        }

    async def qualification(self, tenant, capability, category):
        current = await self.runtime(tenant).current()
        return self.qualification_from(current.ledger, capability, category)

    async def supports(self, tenant, capability, category):
        current = await self.runtime(tenant).current()
        # Binary support and the bound qualification must agree when
        # induction exhausts its explicit work budget.
        return (
            not current.induction.truncated
            and current.induction.find(
                Relation(
                    "capability:" + capability, ("produces", "matches"), "category:" + category
                )
            )
            is not None
        )

    async def observe_commercial(self, tenant, contract):
        """Update current commercial evidence without refuting technical skill."""
        from backend.economy.treasury.experience import commercial_evidence
        from backend.economy.treasury.commercial import event_summary, book_events

        def read():
            state = self.repo.tenant_snapshot(tenant)
            return (
                state,
                commercial_evidence(state, self.repo.proof_reader, tenant, contract),
                event_summary(state, self.repo.proof_reader, tenant, contract),
            )

        state, evidence, summary = await self._read(read)
        runtime = self.runtime(tenant)
        current = await runtime.current()
        frame = commercial_frame(tenant, evidence) if evidence else ()
        next_ids = {x.identity for x in frame}
        # Earlier closure observations are history, not necessarily current truth.
        subject = "commercial:contract:" + fingerprint(contract)
        for old in current.ledger.observations:
            if (
                old.subject == subject
                and old.origin == "independent-fixture-financial-closure"
                and old.identity not in next_ids
                and old.identity not in current.ledger.withdrawn
            ):
                current = await runtime.withdraw(old.identity)
        if (
            summary
            and summary["refund_cents"] > 0
            and (not evidence or evidence["status"] != "settled")
        ):
            events = book_events(state, tenant, contract)
            known = {x.identity: x for x in current.ledger.observations}
            for x in events:
                if x["kind"] == "refund":
                    continue
                oid = "verified-payment:" + fingerprint([tenant, x["provider_id"]]) + ":ability"
                if oid in known and oid not in current.ledger.withdrawn:
                    current = await runtime.withdraw(oid)
            ev = "verified-adjustment:" + fingerprint([tenant, contract, summary["event_ids"]])
            if ev + ":net" not in {x.identity for x in current.ledger.observations}:
                current = await runtime.observe(
                    (
                        Observation(
                            ev + ":net",
                            ev,
                            ev,
                            "independent-fixture-financial-adjustment",
                            subject,
                            "net_collected",
                            "paper:net:" + str(summary["net_collected_cents"]),
                            context=(fingerprint(summary["event_ids"]),),
                            polarity="supports",
                        ),
                    )
                )
        if not frame:
            return current if summary else None
        known = {x.identity: x for x in current.ledger.observations}
        if all(known.get(x.identity) == x for x in frame):
            return current
        if any(x.identity in known for x in frame):
            raise ValueError("commercial evidence replay conflict")
        return await runtime.observe(frame)


def commercial_frame(tenant, evidence):
    """Preserve existing paid observation identity; refusal is a commercial outcome,
    not a refutation of the reviewer's demonstrated technical ability."""
    accepted = evidence["decision"]
    payment = evidence["payment"]
    if evidence.get("closure"):
        closure = evidence["closure"]
        ev = "verified-closure:" + fingerprint([tenant, closure["closure_id"]])
        subject = "commercial:contract:" + fingerprint(accepted["contract"])
        return (
            Observation(
                ev + ":net",
                ev,
                ev,
                "independent-fixture-financial-closure",
                subject,
                "final_net_collected",
                "paper:net:" + str(evidence["received_cents"]),
                context=(
                    accepted["command"],
                    closure["inventory_digest"],
                    str(evidence["cost_cents"]),
                ),
                outcome="closed_adjusted",
                polarity="supports",
            ),
        )
    if payment:
        ev = "verified-payment:" + fingerprint([tenant, payment["provider_id"]])
        return (
            Observation(
                ev + ":ability",
                ev,
                ev,
                "independent-fixture-payment",
                "capability:reviewer",
                "produces",
                "verified:commercial:report",
                context=(accepted["command"], fingerprint(payment)),
                outcome="settled",
                polarity="supports",
            ),
            Observation(
                ev + ":definition",
                ev,
                ev,
                "independent-fixture-payment",
                "verified:commercial:report",
                "matches",
                "category:commercial:report",
                context=(accepted["command"], fingerprint(payment)),
                polarity="supports",
                dependencies=(ev + ":ability",),
            ),
        )
    ev = "verified-decline:" + fingerprint([tenant, accepted["contract"], accepted["digest"]])
    cohort = evidence["terms"]["goal_digest"]
    return (
        Observation(
            ev + ":customer",
            ev,
            ev,
            "independent-fixture-customer-decline",
            "commercial:goal:" + cohort,
            "has_outcome",
            "commercial:declined",
            context=(accepted["command"], accepted["digest"]),
            outcome="rejected",
            polarity="supports",
        ),
        Observation(
            ev + ":cost",
            ev,
            ev,
            "independent-fixture-commercial-cost",
            "commercial:declined",
            "incurred",
            "paper:expense:" + str(evidence["cost_cents"]),
            context=(accepted["command"], accepted["digest"]),
            polarity="supports",
            dependencies=(ev + ":customer",),
        ),
    )
