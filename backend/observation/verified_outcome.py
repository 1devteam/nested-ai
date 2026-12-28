"""Read-only committed truth and provider-readback bridge to native ILE evidence.
No command, money, policy or activation writes; ILE's existing tenant ledger is
its sole evidence writer. Independently verified fixture facts only.
"""

from backend.core.execution.acceptance import evaluate_command
from backend.core.execution.lifecycle import fingerprint
from backend.core.execution.identity import identity
from backend.core.execution.contracts import ProviderReceipt
from backend.core.execution.readback import readback
from backend.ile_engine.ile import AsyncILELearningRuntime, Observation, Relation
from backend.ile_engine.sql_store import SQLAlchemyObservationStore
from backend.ile_engine.memory_index import Scope, Projection, selected_induction


def valid_required_proof(value):
    """A declarative proof query, never an instruction or authorization."""
    return (
        isinstance(value, dict)
        and set(value) == {"path", "category"}
        and isinstance(value["category"], str)
        and 0 < len(value["category"]) <= 128
        and isinstance(value["path"], list)
        and 1 <= len(value["path"]) <= 8
        and all(isinstance(x, str) and 0 < len(x) <= 128 for x in value["path"])
    )


def valid_service_classification(value):
    """A bounded label supplied by an independently settled paper contract."""
    import re

    return isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", value) is not None


def requirement_matches(binding, term):
    """The committed proof requirement must be the independent term, not a substitute."""
    expected = term.get("required_proof") if isinstance(term, dict) else None
    if expected is None:
        return (not isinstance(term, dict) or "required_proof" not in term) and (
            binding is None or (isinstance(binding, dict) and "required_proof" not in binding)
        )
    if not valid_required_proof(expected) or not isinstance(binding, dict):
        return False
    actual = binding.get("required_proof")
    return (
        isinstance(actual, dict)
        and set(actual) == {"path", "category", "mode", "dependencies"}
        and {k: actual[k] for k in ("path", "category")} == expected
        and actual["mode"] == "qualified"
        and isinstance(actual["dependencies"], list)
        and bool(actual["dependencies"])
        and all(isinstance(x, str) for x in actual["dependencies"])
    )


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
        reader = readback(self.repo.proof_reader)
        external = reader.read(tenant, proof["provider_id"])
        if (
            not external
            or external.digest != r["digest"]
            or external.command != command
            or external.effect != effect
            or external.principal != row["principal"]
            or external.payload_digest != fingerprint(payload)
        ):
            return None
        delivered = evaluate_command(db, command, reader)
        if (row["state"] == "succeeded") != delivered:
            return None
        if delivered and row["acceptance"] != fingerprint({effect: external.artifact}):
            return None
        frame = self.delivery_frame(tenant, command, payload, external, delivered)
        ev = frame[0].event
        native_failure = ev.startswith("verified-native-failure:")
        # The independently accepted Austin record is a richer source
        # experience, not additional capability qualification. Retain the
        # literal values once, reconstruct their directions at read. Do not
        # widen the provider's asserted scope (license, quality, contact etc).
        if delivered and criteria and payload.get("source_mode") == "austin_issued_permits":
            from backend.ile_engine.ile.frames import source_frame

            # Provider receipts commit an artifact digest, not its content.
            # Read through the same scoped provider artifact boundary and
            # rebind the bytes before deriving a factual source frame.
            artifact = reader.artifact(tenant, proof["provider_id"])
            if not isinstance(artifact, dict) or fingerprint(artifact) != external.artifact:
                return None
            records = artifact["records"]
            assertions = artifact["source_assertions"]
            for i, (record, assertion) in enumerate(zip(records, assertions, strict=True)):
                frame += (
                    source_frame(
                        ev + ":record:" + str(i),
                        ev,
                        ev,
                        (command, external.digest),
                        record,
                        assertion,
                        artifact["source_observed_at"],
                        external.provider_id,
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
    def delivery_frame(tenant, command, payload, external, delivered):
        """One original base observation representation; callers verify authority."""
        criteria = payload.get("criteria")
        contract = payload.get("artifact_contract") or payload.get("specialized_contract")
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
        return frame

    @staticmethod
    def historical_receipt(state, tenant, command):
        """Verify the committed local binding, not current provider truth.
        Only historical equality checks may use this helper.
        """
        try:
            row = state["commands"].get(command)
            if (
                not row
                or row["tenant"] != tenant
                or row["state"] != "succeeded"
                or set(row["intent"]["effects"]) != {"work"}
                or fingerprint(row["intent"]) != row["intent_digest"]
                or row["terminal_receipt"] != fingerprint([command, row["acceptance"]])
            ):
                return None
            payload = row["intent"]["effects"]["work"]
            matches = [
                (rid, r)
                for rid, r in state["receipts"].items()
                if r["command"] == command and r["effect"] == "work" and r["outcome"] == "SUCCESS"
            ]
            if len(matches) != 1:
                return None
            rid, receipt = matches[0]
            p = ProviderReceipt(**state["proofs"][rid])
            p.validate_shape()
            if (
                rid != identity(tenant, p.provider_id)
                or p.tenant != tenant
                or p.principal != row["principal"]
                or p.command != command
                or p.effect != "work"
                or p.outcome != "SUCCESS"
                or p.generation != receipt["generation"]
                or p.digest != receipt["digest"]
                or p.payload_digest != fingerprint(payload)
                or p.artifact != p.result_digest
                or row["acceptance"] != fingerprint({"work": p.artifact})
            ):
                return None
            j = state["journals"].get(identity(tenant, "usage:" + p.provider_id))
            if (
                not j
                or j["tenant"] != tenant
                or j["postings"] != {"cash": -p.cost_cents, "expense": p.cost_cents}
            ):
                return None
            return row, p, payload
        except (KeyError, TypeError, ValueError):
            return None

    async def history_entries(self, tenant, ids):
        return await SQLAlchemyObservationStore(
            self.session_factory, tenant
        ).read_historical_entries(ids)

    async def completed_work_history(self, tenant, command, state):
        """Existing successful fixture work already independently observed.
        No conclusion, acceptance, capability grant, or new observation.
        """
        local = self.historical_receipt(state, tenant, command)
        if not local:
            return False
        row, p, payload = local
        if payload.get("source_mode") or not (
            payload.get("criteria")
            or payload.get("artifact_contract")
            or payload.get("specialized_contract")
        ):
            return False
        expected = self.delivery_frame(tenant, command, payload, p, True)
        if expected[0].subject == "capability:reviewer":
            from backend.economy.treasury.experience import service_signature

            parent = row["intent"].get("parent")
            signature = service_signature(state, parent) if parent else ()
            if not signature:
                return False
            expected += self.scope_observations(expected[0].event, command, p.artifact, signature)
        archived = await self.history_entries(tenant, [r.identity for r in expected])
        known = {r.identity: r for r in archived.observations}
        return all(known.get(r.identity) == r for r in expected)

    async def catch_up(self, tenant, command, *, state=None):
        # Only maintenance; actual work completion still verifies provider.
        state = self.repo.tenant_snapshot(tenant) if state is None else state
        if getattr(
            self.repo.proof_reader, "profile", None
        ) == "configured-paper" and await self.completed_work_history(tenant, command, state):
            return True
        return await self.observe(tenant, command)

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
        from backend.ile_engine.sql_store import archive_status

        try:
            with self.repo.engine.connect().execution_options(
                isolation_level="REPEATABLE READ"
            ) as conn:
                with conn.begin():
                    self.repo.scoped(conn, tenant)
                    from sqlalchemy import text

                    for table in (
                        "ile_observation_records",
                        "ile_observation_index",
                        "ile_observation_withdrawals",
                    ):
                        if not conn.execute(
                            text("SELECT has_table_privilege(current_user,:table,'INSERT')"),
                            {"table": table},
                        ).scalar():
                            raise ValueError("evidence writer unavailable")
                    return archive_status(conn, tenant)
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
                ledger = committed_evidence(
                    conn, tenant, scopes=(Scope(subjects=(self.research_scope(criteria),)),)
                )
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

    def review_scope_frame(self, tenant, command, base):
        """A concrete, independently verified review conveys its exact service scope.

        This is not a customer classification or a prediction. The existing
        review receipt and its verified family establish these two edges.
        """
        from backend.core.execution.artifacts import proof_binding
        from backend.economy.treasury.experience import service_signature

        if base[0].subject != "capability:reviewer" or base[0].polarity != "supports":
            return ()
        state = self.repo.tenant_snapshot(tenant)
        row = state["commands"].get(command, {})
        parent = row.get("intent", {}).get("parent")
        if not parent or row["tenant"] != tenant:
            return ()
        observed = proof_binding(state, command, self.repo.proof_reader, tenant, row["principal"])
        if not observed or observed[1].get("kind") != "review":
            return ()
        binding, artifact = observed
        signature = service_signature(state, parent)
        groups = artifact.get("groups", [])
        if not signature or not groups:
            return ()
        actual = []
        for g in groups:
            records = g.get("records", [])
            if not records:
                return ()
            pairs = {(r["category"], r["city"]) for r in records}
            if len(pairs) != 1:
                return ()
            category, city = next(iter(pairs))
            actual.append((category, city, len(records)))
        if tuple(sorted(actual)) != signature:
            return ()
        return self.scope_observations(
            base[0].event, command, binding["artifact_digest"], signature
        )

    @staticmethod
    def scope_observations(event, command, artifact_digest, signature):
        from backend.economy.treasury.experience import service_scope_category

        scope = "category:" + service_scope_category(signature)
        artifact_node = "review:" + artifact_digest
        ctx = (command, artifact_digest, scope)
        return (
            Observation(
                event + ":scope-review",
                event,
                event,
                "independent-fixture-review-receipt",
                "capability:reviewer",
                "reviewed_artifact",
                artifact_node,
                context=ctx,
                polarity="supports",
            ),
            Observation(
                event + ":scope-definition",
                event,
                event,
                "independent-fixture-report-inventory",
                artifact_node,
                "covers_service_scope",
                scope,
                context=ctx,
                polarity="supports",
            ),
        )

    @staticmethod
    def commercial_classification_frame(tenant, state, evidence, ledger):
        """Join a separately declared customer label only after verified settlement.

        The classification is as supplied by the independent contract, not a
        hardcoded path-to-label rule. Its evidence group is the exact review
        episode: receipt, scope and customer assessment are correlated views.
        """
        from backend.economy.treasury.experience import service_signature, service_scope_category

        if (
            not evidence
            or evidence["status"] != "settled"
            or not evidence["payment"]
            or evidence["decision"].get("status") != "ACCEPTED"
        ):
            return ()
        label = evidence["terms"].get("service_classification")
        if label is None or not valid_service_classification(label):
            return ()
        review = evidence.get("review_binding")
        if not review or review["artifact_digest"] != evidence["decision"]["artifact"]:
            return ()
        signature = service_signature(state, evidence["decision"]["command"])
        if not signature:
            return ()
        scope = "category:" + service_scope_category(signature)
        group = "verified:" + fingerprint([tenant, review["provider_id"]])
        known = {x.identity: x for x in ledger.observations}
        a, b = known.get(group + ":scope-review"), known.get(group + ":scope-definition")
        artifact_node = "review:" + review["artifact_digest"]
        ctx = (review["command"], review["artifact_digest"], scope)
        if (
            not a
            or not b
            or (a.subject, a.relationship, a.object)
            != ("capability:reviewer", "reviewed_artifact", artifact_node)
            or (b.subject, b.relationship, b.object)
            != (artifact_node, "covers_service_scope", scope)
            or a.evidence_group != group
            or b.evidence_group != group
            or a.event != group
            or b.event != group
            or a.origin != "independent-fixture-review-receipt"
            or b.origin != "independent-fixture-report-inventory"
            or a.context != ctx
            or b.context != ctx
            or a.kind != "relation"
            or b.kind != "relation"
            or a.polarity != "supports"
            or b.polarity != "supports"
        ):
            return ()  # existing verified child observation may still be catching up
        event = "verified-service-class:" + fingerprint(
            [tenant, evidence["decision"]["digest"], evidence["payment"]["provider_id"]]
        )
        return (
            Observation(
                event + ":classification",
                event,
                group,
                "independent-fixture-customer-classification",
                "capability:reviewer",
                "class:" + label,
                scope,
                context=(
                    review["command"],
                    evidence["decision"]["digest"],
                    fingerprint(evidence["payment"]),
                ),
                polarity="supports",
                outcome="independently_settled_classified_service",
                dependencies=(a.identity, b.identity),
            ),
        )

    async def observe(self, tenant, command):
        runtime = self.runtime(tenant)
        previous = None
        scope = Scope(context=(command,))
        if getattr(self.repo.proof_reader, "source_mode", "fixture") != "fixture":
            previous = await runtime.read(scope)
            if await self._read(self.observed_public_receipt, tenant, command, previous.ledger):
                return previous
        frame = await self._read(self._work_frame, tenant, command)
        if frame is None:
            return None
        event = frame[0].event
        scope = Scope(
            context=(command,),
            events=(event, event.replace("verified-native-failure:", "verified:", 1)),
        )
        previous = await runtime.read(scope)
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
                    previous = await runtime.withdraw(old.identity, scope=scope)
        known = {x.identity: x for x in previous.ledger.observations}
        if all(known.get(r.identity) == r for r in frame):
            result = previous
        else:
            if any(r.identity in known for r in frame):
                raise ValueError("conflicting evidence replay")
            result = await runtime.observe(frame, scope=scope)
        # Append the new perspective separately: old exact observation frames
        # remain replayable and never acquire a fabricated historical label.
        if (
            frame[0].subject == "capability:reviewer"
            and frame[0].origin == "independent-fixture-delivery"
            and frame[0].event + ":scope-review"
            not in {x.identity for x in result.ledger.observations}
        ):
            review_scope = await self._read(self.review_scope_frame, tenant, command, frame)
            if review_scope:
                result = await runtime.observe(review_scope, scope=scope)
        if any(r.origin == "independent-fixture-task-fulfillment" for r in frame):
            # A verified historical source shortfall is immutable; later inventory
            # additions invalidate its current use, not the old observation.
            sid = frame[0].event + ":source-shortfall"
            if not any(r.identity == sid for r in result.ledger.observations):
                shortage = await self._read(self.source_shortfall_frame, tenant, command, frame)
                if shortage:
                    result = await runtime.observe(shortage, scope=scope)
        return result

    @staticmethod
    def qualification_relation(capability, category):
        return Relation("capability:" + capability, ("produces", "matches"), "category:" + category)

    @staticmethod
    def qualification_result(induction, capability, category):
        found = induction.find(VerifiedOutcomeObserver.qualification_relation(capability, category))
        return {
            "capability": capability,
            "category": category,
            "mode": (
                "indeterminate" if induction.truncated else "qualified" if found else "unqualified"
            ),
            "dependencies": (list(found.dependencies) if found and not induction.truncated else []),
        }

    @staticmethod
    def proof_relation(capability, requirement):
        if not valid_required_proof(requirement):
            raise ValueError("Invalid relation proof requirement")
        return Relation(
            "capability:" + capability,
            tuple(requirement["path"]),
            "category:" + requirement["category"],
        )

    @staticmethod
    def bind_required_proof(ledger, result, requirement):
        if requirement is None:
            return result
        from backend.ile_engine.ile.relevance import focused_induction

        relation = VerifiedOutcomeObserver.proof_relation(result["capability"], requirement)
        induction = (
            selected_induction(ledger, relation)
            if isinstance(ledger, Projection)
            else focused_induction(ledger, relation)[0]
        )
        found = induction.find(relation)
        mode = "indeterminate" if induction.truncated else "qualified" if found else "unqualified"
        result["required_proof"] = {
            **requirement,
            "mode": mode,
            "dependencies": list(found.dependencies) if found and not induction.truncated else [],
        }
        # Both premises must be complete; unknown never becomes a grant.
        if "indeterminate" in (result["mode"], mode):
            result["mode"] = "indeterminate"
        elif mode != "qualified" or result["mode"] != "qualified":
            result["mode"] = "unqualified"
        return result

    @staticmethod
    def qualification_from(ledger, capability, category, required_proof=None):
        from backend.ile_engine.ile.relevance import focused_induction

        relation = VerifiedOutcomeObserver.qualification_relation(capability, category)
        base = VerifiedOutcomeObserver.qualification_result(
            (
                selected_induction(ledger, relation)
                if isinstance(ledger, Projection)
                else focused_induction(ledger, relation)[0]
            ),
            capability,
            category,
        )
        return VerifiedOutcomeObserver.bind_required_proof(ledger, base, required_proof)

    async def qualification(self, tenant, capability, category, required_proof=None):
        relation = self.qualification_relation(capability, category)
        focuses = (relation,) + (
            (self.proof_relation(capability, required_proof),) if required_proof is not None else ()
        )
        projected = await self.runtime(tenant).proof_snapshot(focuses)
        return self.qualification_from(projected, capability, category, required_proof)

    async def supports(self, tenant, capability, category):
        relation = self.qualification_relation(capability, category)
        current = await self.runtime(tenant).current(focus=relation)
        return not current.induction.truncated and current.induction.find(relation) is not None

    async def completed_settlement_history(self, tenant, contract, state, *, require_active=False):
        """Only historical v1 fully paid observations; no current business proof.
        New or incomplete frames, v2 events and ambiguous inputs fall through.
        """
        try:
            decision = state["acceptances"].get(identity(tenant, contract))
            if not decision or decision["status"] != "ACCEPTED":
                return False
            key = decision["command"]
            row = state["commands"][key]
            plan = state["plans"][key]
            terms = row["intent"]["metadata"]["commercial_offer"]
            q = row["intent"]["metadata"].get("qualification") or {}
            if (
                row["tenant"] != tenant
                or row["state"] != "succeeded"
                or row["intent_digest"] != fingerprint(row["intent"])
                or row["terminal_receipt"] != fingerprint([key, row["acceptance"]])
                or row["intent"].get("workforce_plan") != fingerprint(plan["nodes"])
                or (plan["tenant"], plan["principal"]) != (tenant, row["principal"])
                or terms["identity"] != contract
                or terms["tenant"] != tenant
                or q.get("mode") != "qualified"
                or not requirement_matches(q, terms)
                or decision["digest"]
                != fingerprint({k: v for k, v in decision.items() if k != "digest"})
            ):
                return False
            raw = {k: v for k, v in decision.items() if k != "digest"}
            if raw != {
                "tenant": tenant,
                "contract": contract,
                "command": key,
                "artifact": decision["artifact"],
                "amount_cents": terms["collectible_cents"],
                "status": "ACCEPTED",
            }:
                return False
            payments = [
                p
                for p in state["payment_receipts"].values()
                if (p["tenant"], p["contract"]) == (tenant, contract)
            ]
            if len(payments) != 1:
                return False
            payment = payments[0]
            rid = payment["provider_id"]
            if payment != {
                "tenant": tenant,
                "contract": contract,
                "acceptance": decision["digest"],
                "amount_cents": decision["amount_cents"],
                "book": "paper:USD",
                "provider_id": rid,
                "status": "SETTLED",
            }:
                return False
            j = state["journals"].get(identity(tenant, "payment:" + rid))
            if (
                not j
                or j["tenant"] != tenant
                or j["postings"]
                != {"cash": payment["amount_cents"], "revenue": -payment["amount_cents"]}
            ):
                return False
            reserve = state["reservations"].get(key)
            if (
                not reserve
                or reserve["open"]
                or reserve["remaining"]
                or reserve["authorized"] != terms["liability_cents"]
            ):
                return False
            review = None
            used = {}
            receipts = {}
            for task, node in plan["nodes"].items():
                child = state["bindings"].get(identity(key, task))
                local = self.historical_receipt(state, tenant, child)
                if not local:
                    return False
                c, p, payload = local
                if (
                    c["principal"] != row["principal"]
                    or c["intent"].get("parent") != key
                    or c["intent"].get("task") != task
                ):
                    return False
                used[child] = p.cost_cents
                receipts[task] = c["terminal_receipt"]
                if node.get("artifact_contract") == "review":
                    if review is not None or payload.get("artifact_contract") != "review":
                        return False
                    review = {
                        "command": child,
                        "receipt": c["terminal_receipt"],
                        "provider_id": p.provider_id,
                        "artifact_digest": p.artifact,
                    }
            if (
                not review
                or review["artifact_digest"] != decision["artifact"]
                or row["acceptance"] != fingerprint(receipts)
                or reserve["used"] != used
                or sum(used.values()) > reserve["authorized"]
            ):
                return False
            # Only compare already-existing exact representations, never write from this local view.
            evidence = {
                "terms": terms,
                "decision": decision,
                "payment": payment,
                "review_binding": review,
                "status": "settled",
            }
            base = commercial_frame(tenant, evidence)
            group = "verified:" + fingerprint([tenant, review["provider_id"]])
            use_event = "verified-commercial-use:" + fingerprint([tenant, key, decision["digest"]])
            classification_event = "verified-service-class:" + fingerprint(
                [tenant, decision["digest"], rid]
            )
            ids = [o.identity for o in base] + [
                group + ":scope-review",
                group + ":scope-definition",
                classification_event + ":classification",
            ]
            ids += [
                use_event + suffix
                for suffix in (":use", ":application", ":required-use", ":required-application")
            ]
            ids += q.get("dependencies") or []
            ids += (q.get("required_proof") or {}).get("dependencies") or []
            archive = await self.history_entries(tenant, ids)
            classification = self.commercial_classification_frame(tenant, state, evidence, archive)
            if terms.get("service_classification") is not None and not classification:
                return False
            use = self.commercial_utilization_frame(tenant, state, evidence, archive)
            if not use:
                return False
            known = {r.identity: r for r in archive.observations}
            return all(known.get(r.identity) == r for r in base + classification + use) and (
                not require_active or all(r.identity not in archive.withdrawn for r in base)
            )
        except (ValueError, TypeError, KeyError):
            return False

    async def catch_up_commercial(self, tenant, contract, *, state=None):
        state = self.repo.tenant_snapshot(tenant) if state is None else state
        if getattr(
            self.repo.proof_reader, "profile", None
        ) == "configured-paper" and await self.completed_settlement_history(
            tenant, contract, state
        ):
            return True
        return await self.observe_commercial(tenant, contract)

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
        frame = commercial_frame(tenant, evidence) if evidence else ()
        next_ids = {x.identity for x in frame}
        # Scope the raw historic inspection to this contract, its exact review
        # evidence group and the bound utilization premises (which may be cold).
        subject = "commercial:contract:" + fingerprint(contract)
        payment_events = book_events(state, tenant, contract)
        ids = set(next_ids)
        for event in payment_events:
            if event.get("kind") != "refund":
                ids.add(
                    "verified-payment:" + fingerprint([tenant, event["provider_id"]]) + ":ability"
                )
        commands = ()
        groups = ()
        if evidence:
            key = evidence["decision"]["command"]
            commands = (key,)
            if evidence.get("review_binding"):
                review = evidence["review_binding"]
                groups = ("verified:" + fingerprint([tenant, review["provider_id"]]),)
                commands += (review["command"],)
            binding = (
                state["commands"]
                .get(key, {})
                .get("intent", {})
                .get("metadata", {})
                .get("qualification")
                or {}
            )
            ids.update(binding.get("dependencies") or [])
            ids.update((binding.get("required_proof") or {}).get("dependencies") or [])
        scope = Scope(identities=tuple(ids), subjects=(subject,), context=commands, groups=groups)
        current = await runtime.read(scope)
        # Earlier closure observations are history, not necessarily current truth.
        for old in current.ledger.observations:
            if (
                old.subject == subject
                and old.origin == "independent-fixture-financial-closure"
                and old.identity not in next_ids
                and old.identity not in current.ledger.withdrawn
            ):
                current = await runtime.withdraw(old.identity, scope=scope)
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
                    current = await runtime.withdraw(oid, scope=scope)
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
                    ),
                    scope=scope,
                )
        if not frame:
            return current if summary else None
        known = {x.identity: x for x in current.ledger.observations}
        if not all(known.get(x.identity) == x for x in frame):
            if any(x.identity in known for x in frame):
                raise ValueError("commercial evidence replay conflict")
            current = await runtime.observe(frame, scope=scope)
        classification = self.commercial_classification_frame(
            tenant, state, evidence, current.ledger
        )
        if classification:
            known = {x.identity: x for x in current.ledger.observations}
            if not all(known.get(x.identity) == x for x in classification):
                if any(x.identity in known for x in classification):
                    raise ValueError("commercial classification replay conflict")
                current = await runtime.observe(classification, scope=scope)
        use = self.commercial_utilization_frame(tenant, state, evidence, current.ledger)
        if not use:
            return current
        known = {x.identity: x for x in current.ledger.observations}
        # Withdrawal is an immutable correction; an old accepted receipt must
        # never resurrect the withdrawn use or make a second reinforcement group.
        if all(known.get(x.identity) == x for x in use):
            return current
        if any(x.identity in known for x in use):
            raise ValueError("commercial utilization replay conflict")
        return await runtime.observe(use, scope=scope)

    @staticmethod
    def commercial_utilization_frame(tenant, state, evidence, ledger):
        """Project independently verified settlement's actual bound skill use.

        Evidence is from commercial_evidence (accepted report, complete family,
        provider and journals); a proposal or payment by itself is not enough.
        The immutable qualification was checked at canonical admission and effect.
        Historic use remains audit evidence; ILE checks *current* causal support.
        """
        if not evidence or evidence["status"] != "settled" or not evidence["payment"]:
            return ()
        decision = evidence["decision"]
        key = decision["command"]
        row = state["commands"].get(key)
        if not row or row["tenant"] != tenant or row["state"] != "succeeded":
            return ()
        meta = row["intent"].get("metadata", {})
        q = meta.get("qualification")
        term = meta.get("commercial_offer")
        if (
            not isinstance(q, dict)
            or q.get("mode") != "qualified"
            or not term
            or term != evidence["terms"]
            or (q.get("capability"), q.get("category")) != (term["capability"], term["category"])
            or (q.get("capability"), q.get("category")) != ("reviewer", "artifact:review")
            or not requirement_matches(q, term)
            or decision["status"] != "ACCEPTED"
            or row["intent_digest"] != fingerprint(row["intent"])
        ):
            return ()
        deps = q.get("dependencies")
        if not isinstance(deps, list) or not deps or not all(isinstance(x, str) for x in deps):
            return ()
        if len(set(deps)) != len(deps) or len(deps) > 64:
            raise ValueError("utilization lineage exceeds native observation bound")
        if not set(deps) <= {x.identity for x in ledger.observations}:
            return ()  # verified source observations may still be catching up
        relation = VerifiedOutcomeObserver.qualification_relation(q["capability"], q["category"])
        ev = "verified-commercial-use:" + fingerprint([tenant, key, decision["digest"]])
        ctx = (key, decision["digest"], fingerprint(q))
        frame = (
            Observation(
                ev + ":use",
                ev,
                ev,
                "independent-fixture-qualified-fulfillment",
                relation.subject,
                relation.predicate,
                relation.object,
                context=ctx,
                kind="utilization",
                outcome="success",
                dependencies=tuple(sorted(deps)),
            ),
            # This second perspective is a historical relationship verified by
            # the accepted report's exact review child, not a forecast of profit.
            Observation(
                ev + ":application",
                ev,
                ev,
                "independent-fixture-accepted-review",
                relation.object,
                "contributed_to",
                "category:commercial:report",
                context=ctx,
                outcome="accepted_historical_report",
                polarity="supports",
            ),
        )
        required = q.get("required_proof")
        if not required:
            return frame
        req_deps = required["dependencies"]
        if len(req_deps) > 64 or len(set(req_deps)) != len(req_deps):
            raise ValueError("required utilization lineage exceeds native observation bound")
        if not set(req_deps) <= {x.identity for x in ledger.observations}:
            return ()
        premise = VerifiedOutcomeObserver.proof_relation(
            q["capability"], {k: required[k] for k in ("path", "category")}
        )
        # Both uses are two perspectives on the same independently verified
        # episode, not two observations of independent business fulfillment.
        return frame + (
            Observation(
                ev + ":required-use",
                ev,
                ev,
                "independent-fixture-qualified-fulfillment",
                premise.subject,
                premise.predicate,
                premise.object,
                context=ctx,
                kind="utilization",
                outcome="success",
                dependencies=tuple(sorted(req_deps)),
            ),
            Observation(
                ev + ":required-application",
                ev,
                ev,
                "independent-fixture-accepted-review",
                premise.object,
                "contributed_to_contract",
                "commercial:contract:" + fingerprint(decision["contract"]),
                context=ctx,
                polarity="supports",
                outcome="accepted_historical_contract",
            ),
        )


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
