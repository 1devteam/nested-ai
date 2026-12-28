"""SCALE-02 isolated application bridge. Existing Admission/Lifecycle are authority;
the command event stream and scan-based delivery are recoverable projections.
External provider and model bindings are supplied by the simulation composition root.
"""

from datetime import datetime, timezone
import asyncio
from .identity import fingerprint, identity
from .lifecycle import Admission, Grant, Lifecycle, Scheduling
from .workforce import Workforce
from .work_adapter import execute_existing_mission
from backend.ile_engine.language import prepare_work_language
from backend.observation.verified_outcome import VerifiedOutcomeObserver
from .profile import conflict
from .contracts import read_only_effect
from fastapi import HTTPException

STATUS = {
    "queued": "pending",
    "executing": "running",
    "succeeded": "completed",
    "failed": "failed",
    "cancelled": "cancelled",
    "reconciliation_required": "paused",
}


class Application:
    def __init__(
        self,
        repo,
        provider,
        executor_factory,
        sessions,
        tenants,
        agent_lookup,
        *,
        principal_lookup,
        performer=execute_existing_mission,
    ):
        self.repo, self.provider = repo, provider
        self.executor_factory, self.tenants, self.agent_lookup = (
            executor_factory,
            tuple(tenants),
            agent_lookup,
        )
        self.admit, self.life = Admission(repo), Lifecycle(repo)
        self.schedules, self.workforce = Scheduling(repo, self.admit), Workforce(repo)
        self.observer = VerifiedOutcomeObserver(repo, sessions)
        self.performer = performer
        self.principal_lookup = principal_lookup
        self.trace = []
        self.governance = None

    @staticmethod
    def scope(user):
        return user["tenant_id"], user["user_id"]

    def enable_governance(self, existing_hooks):
        """Bind the existing governance owner to this isolated runtime."""
        self.governance = existing_hooks
        self.repo.governance_check = existing_hooks.verify_operation_decision
        if not getattr(self, "_performer_bound", False):
            factory = self.executor_factory

            def native_performer():
                executor = factory()
                executor.canonical_performer = True
                executor.event_store = None
                executor.status_callback = None
                return executor

            self.executor_factory = native_performer
            self._performer_bound = True

    def model_required(self, intent):
        # A sealed native research operation may execute independently. All
        # unspecified work remains model-dependent unless its existing owner
        # already performs deterministic paper reconciliation/offer operations.
        if "economic_cycle" in intent:
            return intent.get("execution") != "ile_economic_cycle"
        if "workforce_plan" in intent:
            # Only the existing canonical parent intent can carry this seal.
            return (
                intent.get("execution") != "ile_verified_plan"
                or bool(intent.get("effects"))
                or intent.get("metadata", {}).get("entry") != "workforce"
            )
        for effect, payload in intent.get("effects", {}).items():
            if effect == "compensate" and payload.get("operation") == "fixture_remove_post":
                continue
            if payload.get("operation") in ("fixture_offer_draft", "fixture_offer_submit"):
                continue
            if effect == "work" and payload.get("execution") == "native_contract":
                from .artifacts import model_free_contract

                if model_free_contract(payload, parent=intent.get("parent")):
                    continue
            if (
                effect == "work"
                and payload.get("execution") == "ile_read_only"
                and read_only_effect(payload)
                and "criteria" in payload
                and payload.get("credit_budget") is None
                and not any(
                    k in payload
                    for k in (
                        "operation",
                        "artifact_contract",
                        "campaign_contract",
                        "specialized_contract",
                    )
                )
            ):
                continue
            return True
        return False

    def require_model(self):
        if getattr(self, "configured_paper", False) and not self.model_ready():
            raise HTTPException(503, "Model-dependent operation unavailable; no substitute")

    async def model_verdict(self, executor, *args, **kwargs):
        from backend.orchestration.mission_executor import PaperModelUnavailable

        try:
            return await executor._validate_mission(*args, **kwargs)
        except PaperModelUnavailable:
            raise HTTPException(
                503, "Configured model response unavailable; no substitute"
            ) from None

    def source_mode(self):
        return getattr(self.provider, "source_mode", "fixture")

    def source_intent_allowed(self, intent):
        mode = self.source_mode()
        payload = intent.get("effects", {}).get("work", {})
        marker = payload.get("source_mode") or intent.get("source_mode")
        if mode == "fixture":
            return marker is None
        if marker == "public_website":
            return (
                set(intent.get("effects", {})) == {"work"}
                and payload.get("execution") == "ile_read_only"
                and read_only_effect(payload)
                and not intent.get("parent")
                and intent.get("metadata", {}).get("entry") == "mission"
                and self.provider.source_for(payload.get("criteria")) == marker
            )
        if marker != mode:
            return False
        if "workforce_plan" in intent:
            meta = intent.get("metadata", {})
            return (
                intent.get("execution") == "ile_verified_plan"
                and not intent.get("effects")
                and not any(
                    k in meta for k in ("commercial_offer", "internal_offer", "derived_trial")
                )
                and not any(
                    k in intent for k in ("commercial", "economic_cycle", "compensation_of")
                )
            )
        return (
            set(intent.get("effects", {})) == {"work"}
            and read_only_effect(payload)
            and (
                (
                    self.provider.source_for(payload.get("criteria")) == mode
                    if hasattr(self.provider, "source_for")
                    else self.provider.supports_research(payload.get("criteria"))
                )
                if payload.get("execution") == "ile_read_only"
                else bool(intent.get("parent") and payload.get("artifact_contract"))
            )
        )

    def grant(self, t, p, intent, *, actor=None, binding=None):
        if getattr(self, "configured_paper", False) and not self.source_intent_allowed(intent):
            raise HTTPException(
                403,
                "Explicit read-only source contract required; no commercial or publication effect",
            )
        if getattr(self, "configured_paper", False) and not self.dependency_ready(t):
            raise HTTPException(503, "Configured paper gateway unavailable")
        if self.model_required(intent):
            self.require_model()
        decision = None
        if self.governance is not None:
            if actor is None:
                actor = intent.get("metadata", {}).get("agent_id")
                payload = next(iter(intent.get("effects", {}).values()), {})
                actor = payload.get("agent_id") or actor
                if actor == "researcher":
                    actor = None  # resolve trusted tenant service actor
                parent = intent.get("parent") or intent.get("compensation_of", {}).get("source")
                if parent:
                    row = self.repo.tenant_snapshot(t)["commands"].get(parent, {})
                    inherited = row.get("authorization", {}).get("scope", {}).get("actor")
                    if not inherited or row.get("principal") != p or (actor and actor != inherited):
                        raise HTTPException(403, "Unresolved delegated governance actor")
                    actor = inherited
            decision = self.governance.authorize_operation(
                t, p, intent, actor=actor, binding=binding
            )
            if decision.get("status") != "allowed":
                raise HTTPException(
                    409 if decision.get("status") == "pending" else 403, {"governance": decision}
                )
        # New native roots must not pretend to learn when the finite store is
        # already exhausted. Child/recovery reconciliation must remain possible.
        native = intent.get("execution") in ("ile_verified_plan", "ile_economic_cycle") or (
            intent.get("effects", {}).get("work", {}).get("execution")
            in ("ile_read_only", "native_contract")
        )
        if getattr(self, "configured_paper", False) and native and not intent.get("parent"):
            capacity = self.observer.learning_storage(t)
            if capacity["status"] != "ready":
                raise HTTPException(
                    503,
                    {"reason": "ile_learning_storage_" + capacity["status"], "learning": capacity},
                )
        return Grant(t, p, fingerprint(intent), intent["deadline"], decision)

    def authorized_to_act(self, key, row):
        if self.governance is None:
            return True
        t, p = row["tenant"], row["principal"]
        if getattr(self, "configured_paper", False) and not self.source_intent_allowed(
            row["intent"]
        ):
            return False
        if getattr(self, "configured_paper", False) and not self.dependency_ready(t):
            return False
        if (
            getattr(self, "configured_paper", False)
            and self.model_required(row["intent"])
            and not self.model_ready()
        ):
            self.trace.append({"command": key, "result": "model_dependency_held"})
            return False
        previous = row.get("authorization")
        if row["intent"].get("metadata", {}).get("strategy_acquisition"):
            from .economic_cycle import acquisition_current

            if not acquisition_current(
                self.repo.tenant_snapshot(t), self.provider, t, p, row["intent"], repo=self.repo
            ):
                return False
        if self.governance.verify_operation_decision(t, p, row["intent"], previous):
            if row["intent"].get("parent"):
                parent = self.repo.tenant_snapshot(t)["commands"].get(row["intent"]["parent"])
                if not parent or not self.governance.verify_operation_decision(
                    t, p, parent["intent"], parent.get("authorization")
                ):
                    self.trace.append(
                        {"command": key, "governance": "delegation no longer authorized"}
                    )
                    return False
            return True
        actor = (previous or {}).get("scope", {}).get("actor")
        decision = self.governance.authorize_operation(
            t,
            p,
            row["intent"],
            actor=actor,
            binding=(previous or {}).get("scope", {}).get("binding"),
        )
        self.trace.append({"command": key, "governance": decision, "result": "held"})
        return False

    def get(self, user, public_id):
        t, p = self.scope(user)
        for key, row in self.repo.tenant_snapshot(t)["commands"].items():
            if row["principal"] == p and self.public(key) == public_id:
                return key, row
        raise HTTPException(404, "command not found")

    @staticmethod
    def public(key):
        return "mission_" + fingerprint(key)[:32]

    async def criteria(self, user, goal, operation, *, native=False):
        t, p = self.scope(user)
        lang = await prepare_work_language(
            goal, consumer="scale02_ingress", tenant_id=t, operation_id=operation
        )
        if lang and lang.document_scope:
            from backend.ile_engine.ile.linguistic.document_scope import PURPOSES, MODE

            website, purpose = lang.document_scope
            c = {"website": website, "category": purpose, "quantity": 1, "capability": "researcher"}
            if (
                not native
                or purpose not in PURPOSES
                or not getattr(self.provider, "source_for", lambda _: None)(c) == MODE
            ):
                raise HTTPException(422, "Public website research is not delegated or unavailable")
            return c
        if lang is None or not lang.research_scope:
            if lang and lang.candidate_assessment:
                raise HTTPException(
                    422,
                    {"reason": "lexical_review_required", "assessment": lang.candidate_assessment},
                )
            if lang and len(lang.research_objectives) > 1:
                raise HTTPException(
                    422,
                    {
                        "reason": "multiple_resolved_objectives",
                        "required": "matching verified-report workforce",
                    },
                )
            raise HTTPException(422, "Unresolved or unsupported bounded read-only research scope")
        category, city, qty = lang.research_scope
        if qty > (10 if native else 100):
            raise HTTPException(422, "Bounded research inventory scope exceeded")
        if self.source_mode() != "fixture" and (
            not native
            or not self.provider.supports_research(
                {"category": category, "city": city, "quantity": qty, "capability": "researcher"}
            )
        ):
            raise HTTPException(422, "Scope outside configured public permit provider")
        # Native selection precedes verdict generation; a rejected model
        # verdict may never be converted to this narrower effect contract.
        if not native:
            self.require_model()
            verdict = await self.model_verdict(
                self.executor_factory(), operation, goal, t, language_context=lang.prompt_context()
            )
            if verdict["is_safe"] is not True:
                raise HTTPException(403, "Guardian denied")
        return {
            "category": category,
            "city": city,
            "quantity": qty,
            "capability": "researcher",
        }

    async def intent(self, user, goal, meta, operation):
        if (
            meta.get("context") not in (None, {}, {"depth": "standard"})
            or meta.get("max_steps", 10) != 10
        ):
            raise HTTPException(422, "Custom context/max_steps is outside fixture work contract")
        if not isinstance(goal, str) or not goal.strip():
            raise HTTPException(422, "Objective required")
        if self.scope(user)[0] not in self.tenants:
            raise HTTPException(403, "Tenant outside simulation scope")
        # This deadline is on the replayable simulation clock, not a production timeout.
        native = (
            getattr(self, "configured_paper", False)
            and meta.get("budget") is None
            and not await asyncio.to_thread(self.model_ready)
        )
        c = await self.criteria(user, goal, operation, native=native)
        return {
            "paid": False,
            "deadline": 100000,
            "metadata": meta,
            "paper_quote": {"book": "paper:USD", "max_cost_cents": 100},
            "effects": {
                "work": {
                    "goal": goal,
                    "criteria": c,
                    "credit_budget": meta.get("budget"),
                    "effect_kind": (
                        "fixture_read_only"
                        if self.source_mode() == "fixture"
                        else "public_source_read"
                    ),
                    **(
                        {
                            "source_mode": (
                                self.provider.source_for(c)
                                if hasattr(self.provider, "source_for")
                                else self.source_mode()
                            )
                        }
                        if self.source_mode() != "fixture"
                        else {}
                    ),
                    **({"execution": "ile_read_only"} if native else {}),
                }
            },
        }

    def check_native_source_learning(self, t, intent):
        payload = intent.get("effects", {}).get("work", {})
        if (
            not getattr(self, "configured_paper", False)
            or payload.get("execution") != "ile_read_only"
            or payload.get("source_mode")
        ):
            return
        from .paper_gateway import PaperUnavailable

        try:
            gap = self.observer.current_source_shortfall(t, payload["criteria"])
        except PaperUnavailable:
            raise HTTPException(503, "Independent source unavailable") from None
        if gap:
            raise HTTPException(409, gap)

    def authorized_source_gap(self, t, p, criteria, goal, actor, binding):
        """A learning-driven preflight read is still a protected provider read.
        Existing policy, not ILE, determines whether the scoped observation can
        be consumed before a parent/child grant is actually committed.
        """
        if self.governance is None or self.source_mode() != "fixture":
            return None
        preview = {
            "paid": False,
            "deadline": 100000,
            "paper_quote": {"book": "paper:USD", "max_cost_cents": 100},
            "effects": {
                "work": {
                    "goal": goal,
                    "criteria": criteria,
                    "execution": "ile_read_only",
                    "effect_kind": "fixture_read_only",
                    "role": "researcher",
                }
            },
        }
        decision = self.governance.authorize_operation(
            t,
            p,
            preview,
            actor=actor,
            binding=identity("native-source-preflight", binding, fingerprint(criteria)),
            record=False,
        )
        if decision.get("status") != "allowed":
            return None
        from .paper_gateway import PaperUnavailable

        try:
            return self.observer.current_source_shortfall(t, criteria)
        except PaperUnavailable:
            raise HTTPException(503, "Independent source unavailable") from None

    async def submit(self, user, token, goal, meta):
        t, p = self.scope(user)
        key_token = identity(meta["entry"], token)
        # Bind retry to immutable original request and return previously admitted command.
        prev = self.repo.tenant_snapshot(t)["keys"].get(identity(t, p, key_token))
        if prev:
            old = self.repo.tenant_snapshot(t)["commands"][prev]["intent"]
            if old["metadata"] != meta or old["effects"]["work"]["goal"] != goal:
                conflict("Idempotency key already binds different work")
            return prev
        intent = await self.intent(user, goal, meta, key_token)
        grant = self.grant(t, p, intent, binding=key_token)
        await asyncio.to_thread(self.check_native_source_learning, t, intent)
        key = self.admit.submit(t, p, key_token, intent, grant)
        if key is None:
            conflict("Admission rejected: balance, binding, or deadline")
        return key

    async def submit_specialized(self, user, token, role, task):
        from .artifacts import direct_contract, finance_payload

        if self.source_mode() != "fixture":
            raise HTTPException(403, "Only scoped public-source research and reports are enabled")
        t, p = self.scope(user)
        binding = identity("direct-specialized", token)
        state = self.repo.tenant_snapshot(t)
        try:
            request_digest = fingerprint([role, task])
        except (TypeError, ValueError):
            raise HTTPException(422, "Unsupported specialized data") from None
        previous = state["keys"].get(identity(t, p, binding))
        if previous:
            old = state["commands"][previous]["intent"]
            metadata = old["metadata"]
            if "specialized_request" in metadata:
                match = metadata["specialized_request"] == request_digest
            else:
                # Pre-R7 admissions have no request hash. Reconcile only the
                # exact older typed contract; finance retries retain as-of facts.
                prior = old["effects"]["work"]
                match = metadata.get("specialized_role") == role and (
                    (
                        prior.get("specialized_contract") == "financial_summary"
                        and task == {"analysis_type": "enterprise_financial"}
                    )
                    or prior == direct_contract(role, task)
                )
            if not match:
                conflict("Idempotency key already binds different specialized work")
            return previous
        payload = (
            finance_payload(state, t)
            if role == "analyst" and task == {"analysis_type": "enterprise_financial"}
            else direct_contract(role, task)
        )
        if payload is None:
            raise HTTPException(422, "Unsupported or unsafe specialized work contract")
        native = getattr(self, "configured_paper", False) and not await asyncio.to_thread(
            self.model_ready
        )
        if native:
            payload["execution"] = "native_contract"
        else:
            self.require_model()
            verdict = await self.model_verdict(self.executor_factory(), binding, payload["goal"], t)
            if verdict.get("is_safe") is not True:
                raise HTTPException(403, "Guardian denied")
        intent = {
            "paid": False,
            "deadline": 100000,
            "metadata": {
                "entry": "direct",
                "agent_id": "researcher",
                "specialized_role": role,
                "goal": payload["goal"],
                "specialized_request": request_digest,
            },
            "paper_quote": {"book": "paper:USD", "max_cost_cents": 100},
            "effects": {"work": payload},
        }
        key = self.admit.submit(t, p, binding, intent, self.grant(t, p, intent, binding=binding))
        if key is None:
            conflict("Specialized work held")
        return key

    def view(self, key, row):
        t = row["tenant"]
        meta = row["intent"].get("metadata", {})
        s = self.repo.tenant_snapshot(t)
        proofs = [v for v in s["proofs"].values() if v["command"] == key]
        artifacts = (
            [self.provider.artifact(t, v["provider_id"]) for v in proofs]
            if row["state"] == "succeeded"
            else []
        )
        timing = {}
        configured = getattr(self, "configured_paper", False)
        if configured:
            from backend.core.event_sourcing.event_store_impl import EventStore

            with self.repo.engine.connect() as connection:
                timing = EventStore.execution_timing(
                    connection, self.public(key), t, key, row["principal"]
                )
        return dict(
            id=self.public(key),
            objective=meta.get("goal")
            or row["intent"].get("effects", {}).get("work", {}).get("goal", ""),
            status=STATUS[row["state"]],
            priority=meta.get("priority", "normal"),
            agent_id=meta.get("agent_id", "researcher"),
            tenant_id=t,
            created_at=timing.get("created_at", datetime.fromtimestamp(0, timezone.utc)),
            started_at=timing.get("started_at"),
            completed_at=timing.get("completed_at"),
            **({"paper_cost_cents": sum(v["cost_cents"] for v in proofs)} if configured else {}),
            result=(
                {
                    "artifacts": artifacts,
                    "terminal_receipt": row["terminal_receipt"],
                    "fixture_paper_cost_cents": sum(v["cost_cents"] for v in proofs),
                    **(
                        {
                            "execution": row["intent"]["effects"]["work"]["execution"],
                            "model_used": False,
                        }
                        if row["intent"].get("effects", {}).get("work", {}).get("execution")
                        in ("ile_read_only", "native_contract")
                        else {}
                    ),
                }
                if row["state"] == "succeeded"
                else None
            ),
            error=("Verified fulfillment unavailable" if row["state"] == "failed" else None),
            context=meta.get("context", {}),
            max_steps=meta.get("max_steps", 10),
            timeout_seconds=meta.get("timeout_seconds", 300),
            budget=meta.get("budget"),
            cost=0.0,
            steps=[
                {"version": v["version"], "kind": v["kind"]}
                for v in sorted(s["events"].values(), key=lambda e: e["version"])
                if v["command"] == key
            ],
        )

    def mission(self, user, public_id):
        return self.view(*self.get(user, public_id))

    def list(self, user, agent_id=None, status=None, priority=None, skip=0, limit=100):
        t, p = self.scope(user)
        rows = [
            self.view(k, r)
            for k, r in self.repo.tenant_snapshot(t)["commands"].items()
            if r["principal"] == p
            and r["intent"].get("metadata", {}).get("entry") in ("mission", "direct", "schedule")
        ]
        rows = [
            v
            for v in rows
            if (agent_id is None or agent_id == v["agent_id"])
            and (status is None or status == v["status"])
            and (priority is None or priority == v["priority"])
        ]
        return sorted(rows, key=lambda v: v["id"])[skip : skip + limit]

    def cancel(self, user, pub):
        k, row = self.get(user, pub)
        if not self.life.cancel(k, *self.scope(user), identity("cancel", k)):
            conflict("Cannot cancel terminal or conflicting command")
        return self.mission(user, pub)

    def invocation_permitted(self, key, row, worker, generation, tool=None, arguments=None):
        """A tool invocation consumes the current canonical effect intent and
        existing authorization. Historical fixture replay has no real provider."""
        if self.governance is None:
            return True
        state = self.repo.tenant_snapshot(row["tenant"])
        current = state["commands"].get(key)
        if not current or not self.life.active(current, worker, generation) or current["cancel"]:
            return False
        if not self.authorized_to_act(key, current):
            return False
        parent = state["commands"].get(current["intent"].get("parent"), current)
        q = parent["intent"].get("metadata", {}).get("qualification")
        if q and not self.repo.verify_qualification(row["tenant"], q):
            return False
        if tool is not None:
            payload = next(iter(current["intent"]["effects"].values()), {})
            if (
                tool != "web_search"
                or "criteria" not in payload
                or (arguments or {}).get("query") != payload.get("goal")
                or type((arguments or {}).get("max_results", 5)) is not int
                or not 1 <= (arguments or {}).get("max_results", 5) <= 10
            ):
                return False
        return True

    async def work(self, key, row, worker, generation, *, fault=None):
        """One canonical effect path for native work, bounded campaign and compensation."""
        from .campaign_contract import (
            DRAFT,
            PUBLISH,
            REMOVE,
            expected_draft,
            draft_for_publish,
            removal_source,
        )
        from .commercial_application import (
            OFFER_DRAFT,
            OFFER_SUBMIT,
            expected_quote,
            quote_for_submission,
        )

        t, p = row["tenant"], row["principal"]
        effects = row["intent"]["effects"]
        if len(effects) != 1:
            return False
        effect, payload = next(iter(effects.items()))
        rid = "fixture:" + fingerprint([t, key, effect])
        previous = self.provider.read(t, rid)
        if previous is None:
            if not self.authorized_to_act(key, row):
                return False
            work_payload = payload
            kind = payload.get("campaign_contract") or (
                payload.get("operation")
                if payload.get("operation") in (OFFER_DRAFT, OFFER_SUBMIT)
                else None
            )
            is_remove = effect == "compensate" and payload.get("operation") == REMOVE
            known_target = None
            if "artifact_contract" in payload:
                from .artifacts import load_inputs, expected

                inputs = load_inputs(
                    self.repo.tenant_snapshot(t), row["intent"], self.provider, t, p
                )
                target = expected(payload, inputs, self.provider, t) if inputs else None
                if target is None:
                    self.trace.append({"command": key, "result": "unresolved_predecessor"})
                    return False
                work_payload = {**payload, "verified_inputs": inputs, "verified_target": target}
            elif kind == OFFER_DRAFT:
                known_target = expected_quote(payload, self.provider, t, p)
            elif kind == OFFER_SUBMIT:
                known_target = quote_for_submission(
                    self.repo.tenant_snapshot(t), payload, self.provider, t, p
                )
            elif kind == DRAFT:
                known_target = expected_draft(
                    self.repo.tenant_snapshot(t), payload, self.provider, t, p
                )
            elif kind == PUBLISH:
                known_target = draft_for_publish(
                    self.repo.tenant_snapshot(t), payload, self.provider, t, p
                )
            elif is_remove:
                known_target = removal_source(
                    self.repo.tenant_snapshot(t), payload, self.provider, t, p
                )
            elif effect != "work":
                return False
            if (kind or is_remove) and known_target is None:
                self.trace.append({"command": key, "result": "unresolved_campaign_source"})
                return False
            if not self.life.effect(key, worker, generation, effect, payload):
                return False
            if fault == "after_intent":
                return False
            native = {"status": "SUCCESS"}
            if kind in (OFFER_DRAFT, OFFER_SUBMIT):
                if not self.invocation_permitted(key, row, worker, generation):
                    return False
                if known_target["expiry"] <= self.repo.now:
                    previous = self.provider.issue(
                        t,
                        p,
                        key,
                        generation,
                        effect,
                        payload,
                        {"ok": False, "reason": "expired_terms"},
                        0,
                        outcome="NO_EFFECT",
                    )
                elif kind == OFFER_DRAFT:
                    previous = self.provider.issue(
                        t, p, key, generation, effect, payload, known_target, 25
                    )
                else:
                    try:
                        previous = self.provider.submit_fixture_offer(
                            t, p, key, generation, payload, known_target
                        )
                    except Exception:
                        self.trace.append(
                            {"command": key, "result": "fixture_offer_response_unknown"}
                        )
                        return False
            elif kind in (DRAFT, PUBLISH):
                from backend.orchestration.mission_executor import PaperModelUnavailable

                try:
                    verdict = await self.executor_factory()._validate_mission(
                        key, known_target["text"], t
                    )
                except PaperModelUnavailable:
                    verdict = {"is_safe": False}
                if verdict.get("is_safe") is not True or not self.agent_lookup(
                    t, payload["agent_id"]
                ):
                    previous = self.provider.issue(
                        t,
                        p,
                        key,
                        generation,
                        effect,
                        payload,
                        {"ok": False, "reason": "guardian_or_agent_denied"},
                        0,
                        outcome="NO_EFFECT",
                    )
                    native = {"status": "FAILED"}
                elif kind == DRAFT:
                    previous = self.provider.issue(
                        t, p, key, generation, effect, payload, known_target, 25
                    )
                else:
                    # Strict simulated publication boundary, not a live platform tool.
                    if not self.invocation_permitted(key, row, worker, generation):
                        return False
                    try:
                        previous = self.provider.publish_fixture(
                            t, p, key, generation, payload, known_target["text"]
                        )
                    except Exception:
                        self.trace.append({"command": key, "result": "fixture_publication_unknown"})
                        return False
            elif is_remove:
                if not self.invocation_permitted(key, row, worker, generation):
                    return False
                try:
                    previous = self.provider.remove_fixture(
                        t, p, key, generation, payload, known_target
                    )
                except Exception:
                    self.trace.append({"command": key, "result": "fixture_removal_unknown"})
                    return False
            else:
                try:
                    from .profile import bind_effect

                    if not self.invocation_permitted(key, row, worker, generation):
                        return False
                    with bind_effect(
                        lambda tool, args: self.invocation_permitted(
                            key, row, worker, generation, tool, args
                        )
                    ):
                        artifact, native = await asyncio.wait_for(
                            self.performer(self.executor_factory(), t, key, p, work_payload),
                            timeout=row["intent"].get("metadata", {}).get("timeout_seconds", 300),
                        )
                except (TimeoutError, asyncio.TimeoutError):
                    self.trace.append({"command": key, "result": "timeout_unknown"})
                    return False
                if artifact is None:
                    denial = native.get("pre_work_denied")
                    if (
                        getattr(self, "configured_paper", False)
                        and denial
                        in (
                            "guardian_denied",
                            "invalid_plan",
                            "native_scope_denied",
                            "model_unavailable",
                        )
                        and native.get("status") == "REJECTED"
                    ):
                        # The existing performer explicitly rejected before any
                        # research tool; independent paper no-effect receipt.
                        previous = self.provider.issue(
                            t,
                            p,
                            key,
                            generation,
                            effect,
                            payload,
                            {"ok": False, "reason": denial},
                            0,
                            outcome="NO_EFFECT",
                        )
                    else:
                        self.trace.append(
                            {"command": key, "native": native.get("status"), "result": "unknown"}
                        )
                        return False
                else:
                    previous = self.provider.issue(
                        t, p, key, generation, effect, payload, artifact, 25
                    )
            self.trace.append(
                {"command": key, "native": native.get("status"), "provider": previous.provider_id}
            )
            if fault == "after_provider":
                return False
        if previous.generation == generation:
            if not self.life.receipt(
                key, worker, generation, effect, rid, previous.outcome, previous.digest
            ):
                return False
        if fault == "after_receipt":
            return False
        if previous.outcome == "NO_EFFECT":
            return self.life.finish_no_effect(key, worker, generation)
        if not self.life.finish(
            key, worker, generation, fingerprint({effect: previous.artifact}), True
        ):
            if not self.life.reject_result(key, worker, generation):
                return False
        if effect == "compensate" and payload.get("operation") == REMOVE:
            # Existing saga/lifecycle verifies original outcome and independent removal before
            # release.
            self.life.finalize_cancel(payload["source"], t, p)
        try:
            await self.observer.observe(t, key)
        except Exception as exc:
            self.trace.append({"command": key, "observation_pending": type(exc).__name__})
        return True

    async def drain_one(self, key, tenant, worker, *, fault=None):
        row = self.repo.tenant_snapshot(tenant)["commands"].get(key)
        if row is None:
            return False
        if row["state"] == "executing" and row["lease"] <= self.repo.lease_now:
            self.life.recover(key)
            row = self.repo.tenant_snapshot(tenant)["commands"][key]
        if row["state"] == "reconciliation_required":
            # Unknown intent is held until an independent receipt actually exists.
            for effect in row["intent"]["effects"]:
                rid = "fixture:" + fingerprint([tenant, key, effect])
                if self.provider.read(tenant, rid):
                    self.life.reconcile(key, tenant, row["principal"], effect, rid)
            if row["cancel"]:
                plan = self.repo.tenant_snapshot(tenant)["plans"].get(key)
                if plan:
                    for task in plan["nodes"]:
                        ck = self.repo.tenant_snapshot(tenant)["bindings"].get(identity(key, task))
                        if ck:
                            await self.drain_one(ck, tenant, worker)
                self.life.finalize_cancel(key, tenant, row["principal"])
            row = self.repo.tenant_snapshot(tenant)["commands"][key]
        if row["state"] == "queued":
            if not self.principal_lookup(tenant, row["principal"]):
                self.life.cancel(key, tenant, row["principal"], identity("inactive-principal", key))
                return False
            if self.life.expire_unstarted(key):
                return True
            if not self.repo.reconciliation_only(self.repo.tenant_snapshot(tenant), key, row):
                if not self.authorized_to_act(key, row):
                    return False
                parent = self.repo.tenant_snapshot(tenant)["commands"].get(
                    row["intent"].get("parent"), row
                )
                q = parent["intent"].get("metadata", {}).get("qualification")
                if q and not self.repo.verify_qualification(tenant, q):
                    self.trace.append({"command": key, "result": "qualification_held"})
                    return False
            g = self.life.claim(key, tenant, worker)
            if g is None:
                return False
            if fault == "after_claim":
                return False
            row = self.repo.tenant_snapshot(tenant)["commands"][key]
        else:
            return False

        async def perform():
            if "workforce_plan" in row["intent"]:
                return await self.run_plan(key, row, worker, g)
            return await self.work(key, row, worker, g, fault=fault)

        if not getattr(self, "configured_paper", False):
            return await perform()

        async def heartbeat():
            while True:
                await asyncio.sleep(max(1, self.repo.lease_seconds / 3))
                if not await asyncio.to_thread(self.life.renew, key, worker, g):
                    return

        active = asyncio.create_task(heartbeat())
        try:
            return await perform()
        finally:
            active.cancel()
            await asyncio.gather(active, return_exceptions=True)

    async def drain(self, worker="worker", *, mode="scan", deliveries=None):
        # Existing canonical rows are the durable delivery source, not a queue of
        # transient BackgroundTasks. Two clients may scan; claim is transactional.
        results = []
        if mode not in ("scan", "event"):
            raise ValueError("Unknown delivery direction")
        for t in self.tenants:
            snapshot = self.repo.tenant_snapshot(t)
            if mode == "scan":
                keys = list(snapshot["commands"])
            else:
                # Immutable command-event stream is the transactional outbox.
                # Replayed/delayed/duplicate external notification IDs are hints,
                # not authorization. Read the current authoritative command.
                ids = list(snapshot["events"]) if deliveries is None else deliveries
                keys = list(
                    dict.fromkeys(
                        snapshot["events"][e]["command"] for e in ids if e in snapshot["events"]
                    )
                )
            for k in keys:
                row = snapshot["commands"][k]
                if row["state"] not in ("succeeded", "failed"):
                    row = self.repo.tenant_snapshot(t)["commands"][k]
                if "parent" in row["intent"] and (
                    mode != "scan" or row["state"] not in ("succeeded", "failed")
                ):
                    continue
                if row["state"] in ("queued", "executing", "reconciliation_required"):
                    results.append(await self.drain_one(k, t, worker))
                elif (
                    mode == "scan"
                    and row["state"] == "succeeded"
                    and row["intent"].get("metadata", {}).get("commercial_offer")
                ):
                    # A process can lose its acknowledgement between canonical settlement
                    # and ILE observation. The existing durable scan catches up learning;
                    # it cannot create payment, rerun work, or decide customer acceptance.
                    contract = row["intent"]["commercial"]["contract"]
                    try:
                        await self.observer.catch_up_commercial(t, contract, state=snapshot)
                    except Exception as exc:
                        self.trace.append(
                            {
                                "contract": contract,
                                "commercial_observation_pending": type(exc).__name__,
                            }
                        )
                elif (
                    row["state"] in ("succeeded", "failed")
                    and "workforce_plan" not in row["intent"]
                ):
                    # Replay-safe observer catch-up after a lost terminal acknowledgement.
                    try:
                        await self.observer.catch_up(t, k, state=snapshot)
                    except Exception as exc:
                        self.trace.append({"command": k, "observation_pending": type(exc).__name__})
        return results

    @staticmethod
    def workforce_roles(wf, pipeline, typed):
        from collections import Counter
        from .artifacts import KINDS

        roles = [r.get("role") for r in wf.roles]
        inventory = Counter(roles)
        count = inventory["researcher"]
        valid = (
            (
                1 <= count <= 8
                and all(inventory[r] == 1 for r in KINDS)
                and set(roles) == {"researcher", *KINDS}
                and pipeline in ("sequential", "mixed")
                and (pipeline == "mixed" or count == 1)
            )
            if typed
            else (
                bool(roles)
                and all(r == "researcher" for r in roles)
                and pipeline in ("parallel", "sequential")
            )
        )
        return roles, inventory, count, valid

    async def admit_workforce(
        self,
        user,
        token,
        wf,
        goal,
        pipeline,
        budget,
        *,
        deliverable=None,
        commercial=None,
        internal=None,
        prepare_only=False,
        qualification=None,
        internal_source=None,
        native_plan=None,
    ):
        t, p = self.scope(user)
        from collections import Counter
        from backend.orchestration.workforce_coordinator import (
            WorkforceCoordinator,
            AgentRole,
        )

        from .artifacts import CONTRACT, KINDS

        typed = deliverable == CONTRACT
        roles, expected_roles, researcher_count, valid = self.workforce_roles(wf, pipeline, typed)
        if not valid or (not typed and deliverable is not None) or budget is not None:
            raise HTTPException(422, "Unsupported workforce role, deliverable or credit cap")
        meta = {
            "entry": "workforce",
            "workforce_id": wf.id,
            "goal": goal,
            "pipeline": pipeline,
            "budget": budget,
        }
        if typed:
            meta["deliverable"] = deliverable
        if commercial is not None:
            if (
                not typed
                or commercial.get("tenant") != t
                or commercial.get("principal") != p
                or commercial.get("workforce_id") != wf.id
                or commercial.get("goal_digest") != fingerprint(goal)
                or self.provider.opportunity(t, commercial.get("identity")) != commercial
                or commercial.get("liability_cents") != len(roles) * 100
                or commercial.get("expiry", 0) <= self.repo.now
            ):
                raise HTTPException(422, "Invalid commercial report contract")
            meta["commercial_offer"] = commercial
        if internal is not None:
            from backend.economy.treasury.allocation import InternalOpportunity

            try:
                work = InternalOpportunity(**internal)
            except (TypeError, ValueError):
                raise HTTPException(422, "Invalid internal work terms")
            if internal_source:
                from .economic_cycle import trial_terms

                source = trial_terms(self.provider, t, p, internal_source)
            else:
                source = self.provider.opportunity(t, work.identity)
            if (
                typed != (work.capability == "reviewer")
                or commercial is not None
                or (work.tenant, work.principal) != (t, p)
                or work.workforce_id != wf.id
                or work.goal_digest != fingerprint(goal)
                or source != internal
                or work.collectible_cents != 0
                or work.liability_cents != len(roles) * 100
                or work.expiry <= self.repo.now
                or work.currency != "paper:USD"
                or work.kind not in ("research", "learning", "improvement")
                or work.capability not in ("researcher", "reviewer")
                or (work.capability == "reviewer" and work.category != "artifact:review")
                or type(work.priority) is not int
                or work.priority <= 0
            ):
                raise HTTPException(422, "Invalid internal work contract")
            meta["internal_offer"] = internal
            if internal_source:
                meta["derived_trial"] = internal_source
        from backend.observation.verified_outcome import requirement_matches

        term = commercial or internal
        if not requirement_matches(qualification, term):
            raise HTTPException(409, "Required evidence proof changed or missing")
        if qualification is not None:
            if (
                not term
                or qualification.get("capability") != term["capability"]
                or qualification.get("category") != term["category"]
                or qualification.get("mode")
                != ("trial" if internal and internal["kind"] == "learning" else "qualified")
            ):
                raise HTTPException(409, "Qualification scope changed")
            meta["qualification"] = qualification
        binding = identity(t, p, identity("workforce", token))
        previous = self.repo.tenant_snapshot(t)["keys"].get(binding)
        if previous:
            if prepare_only:
                conflict("Offer already admitted")
            if self.repo.tenant_snapshot(t)["commands"][previous]["intent"]["metadata"] != meta:
                conflict("Workforce key already binds different work")
            return self.workforce_view(user, wf.id, self.public(previous))
        language = await prepare_work_language(
            goal, consumer="scale02_workforce", tenant_id=t, operation_id=binding
        )
        if not language or len(language.research_objectives) != researcher_count:
            raise HTTPException(
                422, "Workforce roles must match distinct fully resolved objectives"
            )
        expected = Counter((x[0], x[1], x[2]) for x in language.research_objectives)
        if (
            len(expected) != researcher_count
            or len({x[:2] for x in expected}) != researcher_count
            or (typed and sum(x[2] for x in language.research_objectives) > 200)
        ):
            raise HTTPException(422, "Workforce cannot count duplicate objectives twice")
        native = getattr(self, "configured_paper", False) and (
            native_plan
            if native_plan is not None
            else not await asyncio.to_thread(self.model_ready)
        )
        executor = self.executor_factory()
        if not native:
            self.require_model()
            verdict = await self.model_verdict(
                executor, binding, goal, t, language_context=language.prompt_context()
            )
            if verdict["is_safe"] is not True:
                raise HTTPException(403, "Guardian denied")
        coordinator = WorkforceCoordinator(
            executor.llm_service, executor, None, executor.marketplace
        )
        try:
            plan = await coordinator._plan(
                binding,
                goal,
                t,
                [AgentRole(r) for r in roles],
                pipeline,
                language_context=language.prompt_context()
                + (
                    "\nVerified report: researchers have no dependencies; analyst depends "
                    "on every researcher; "
                    "writer depends on analyst; reviewer depends on writer. For downstream "
                    "steps use exactly "
                    "'Analyze verified predecessor research.', 'Draft verified evidence report.', "
                    "'Review verified evidence report.' Respect no contact or publication."
                    if typed
                    else ""
                ),
                strict=True,
                native_objectives=language.research_objectives if native else None,
                verified_report=typed,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        index = {node.sub_mission_id: f"node-{i}" for i, node in enumerate(plan.sub_missions)}
        tasks = []
        observed = Counter()
        if typed and Counter(n.role.value for n in plan.sub_missions) != expected_roles:
            raise HTTPException(422, "Commander plan changed requested role inventory")
        research_ids = {n.sub_mission_id for n in plan.sub_missions if n.role.value == "researcher"}
        role_ids = {
            n.role.value: n.sub_mission_id
            for n in plan.sub_missions
            if n.role.value != "researcher"
        }
        downstream_goals = {
            "analyst": "Analyze verified predecessor research.",
            "writer": "Draft verified evidence report.",
            "reviewer": "Review verified evidence report.",
        }
        for node in plan.sub_missions:
            role = node.role.value
            task = dict(
                id=index[node.sub_mission_id],
                role=role,
                goal=node.goal,
                cap=100,
                deps=[index[d] for d in node.depends_on],
            )
            if role == "researcher":
                if typed and node.depends_on:
                    raise HTTPException(
                        422, "Research must be sourced independently of report stages"
                    )
                criteria = await self.criteria(
                    user, node.goal, binding + index[node.sub_mission_id], native=native
                )
                if "website" in criteria:
                    raise HTTPException(
                        422, "Document research is not yet a verified-report workforce scope"
                    )
                observed[(criteria["category"], criteria["city"], criteria["quantity"])] += 1
                task["criteria"] = criteria
            elif typed:
                deps = (
                    research_ids
                    if role == "analyst"
                    else {role_ids["analyst"]} if role == "writer" else {role_ids["writer"]}
                )
                if set(node.depends_on) != deps or node.goal != downstream_goals[role]:
                    raise HTTPException(422, "Commander changed verified report dataflow")
                task["artifact_contract"] = KINDS[role]
            else:
                raise HTTPException(422, "Unsupported specialist")
            tasks.append(task)
        if observed != expected:
            raise HTTPException(422, "Commander plan changed the requested objectives")
        if (
            internal is not None
            and work.capability == "researcher"
            and any(x[0] != work.category for x in expected)
        ):
            raise HTTPException(422, "Internal work category does not match actual objective")
        cap = len(tasks) * 100
        intent = self.workforce.parent_intent(
            tasks,
            cap,
            min(100000, (commercial or internal)["expiry"]) if (commercial or internal) else 100000,
            paper=True,
        )
        intent["metadata"] = meta
        if native:
            intent["execution"] = "ile_verified_plan"
        if self.source_mode() != "fixture":
            intent["source_mode"] = self.source_mode()
        if commercial is not None:
            intent["commercial"] = {
                "contract": commercial["identity"],
                "amount_cents": commercial["collectible_cents"],
            }
        permit = self.grant(t, p, intent, binding=identity("workforce", token))
        if native:
            for task in tasks:
                if "criteria" in task:
                    gap = await asyncio.to_thread(
                        self.authorized_source_gap,
                        t,
                        p,
                        task["criteria"],
                        task["goal"],
                        (permit.authorization or {}).get("scope", {}).get("actor"),
                        binding,
                    )
                    if gap:
                        raise HTTPException(409, gap)
        prepared = (identity("workforce", token), intent, permit, tasks, cap)
        if prepare_only:
            return prepared
        key = self.workforce.admit_plan(t, p, *prepared)
        if key is None:
            conflict("Workforce admission rejected")
        return self.workforce_view(user, wf.id, self.public(key))

    def workforce_view(self, user, wfid, pub):
        key, row = self.get(user, pub)
        meta = row["intent"].get("metadata", {})
        if meta.get("workforce_id") != wfid:
            raise HTTPException(404, "Run not found")
        r = self.workforce.project(key, *self.scope(user))
        result = {
            "run_id": pub,
            "workforce_id": wfid,
            "goal": meta["goal"],
            "status": STATUS[r["state"]],
            "children": r["children"],
            "all_accepted": r["all_accepted"],
            **(
                {"research_source": row["intent"]["source_mode"], "real_income_verified": False}
                if row["intent"].get("source_mode")
                else {}
            ),
            **(
                {"execution": "ile_verified_plan", "model_used": False}
                if row["intent"].get("execution") == "ile_verified_plan"
                else {}
            ),
        }
        if meta.get("deliverable") == "verified_report":
            result["deliverable"] = None
            if r["state"] == "succeeded" and r["all_accepted"]:
                from .artifacts import reviewed_report

                t, p = self.scope(user)
                proof = reviewed_report(self.repo.tenant_snapshot(t), key, self.provider, t, p)
                if proof:
                    result["deliverable"] = {"binding": proof[0], "report": proof[1]}
        return result

    async def run_plan(self, key, row, worker, g):
        t, p = row["tenant"], row["principal"]
        nodes = self.repo.tenant_snapshot(t)["plans"][key]["nodes"]
        for _ in nodes:
            if self.repo.tenant_snapshot(t)["commands"][key]["cancel"]:
                return False
            for task in nodes:
                child = self.repo.tenant_snapshot(t)["bindings"].get(identity(key, task))
                if child is None:
                    proposal = self.workforce.proposal(key, task)
                    if proposal is None:
                        continue
                    try:
                        permit = self.grant(
                            t, p, proposal, binding=identity("workforce-child", key, task)
                        )
                    except HTTPException as exc:
                        self.trace.append(
                            {
                                "command": key,
                                "task": task,
                                "governance": exc.detail,
                                "result": "held",
                            }
                        )
                        return False
                    child = self.workforce.dispatch(key, task, t, p, permit)
                if child:
                    await self.drain_one(child, t, worker)
            if self.workforce.finish(key, t, p, worker, g):
                return True
        return self.life.fail_workforce(key, worker, g)

    async def create_schedule(self, user, token, request):
        t, p = self.scope(user)
        if not self.agent_lookup(t, request.agent_id):
            raise HTTPException(404, "Agent not found")
        if (
            request.trigger_type != "interval"
            or not request.interval_seconds
            or not request.max_runs
        ):
            raise HTTPException(422, "Fixture schedules require interval and bounded max_runs")
        payload = request.mission_payload
        economic = "economic_cycle" in payload
        if economic and self.source_mode() != "fixture":
            raise HTTPException(403, "Commercial schedules disabled in public read-only profile")
        if economic:
            from .economic_cycle import validate_policy

            validate_policy(request, payload)
        elif set(payload) - {"objective", "goal", "budget"} or (
            "objective" in payload and "goal" in payload
        ):
            raise HTTPException(422, "Unsupported scheduled payload")
        sid = "job_" + fingerprint([t, p, token])[:32]
        meta = {
            "entry": "schedule",
            "agent_id": request.agent_id,
            "schedule": sid,
            "budget": payload.get("budget"),
        }
        spec = request.model_dump()
        if spec.get("nominal_start") is None:
            spec.pop("nominal_start", None)
        else:
            try:
                spec["nominal_start"] = self.schedules.utc_slot(spec["nominal_start"])
            except (ValueError, TypeError, OverflowError):
                raise HTTPException(422, "Nominal start must be timezone-aware")
        prior = self.repo.tenant_snapshot(t)["schedules"].get(identity(t, sid))
        if prior:
            if prior.get("metadata") != spec:
                conflict("Schedule key conflict")
            return self.schedule_view(user, sid)
        intent = (
            {
                "economic_cycle": payload["economic_cycle"],
                "deadline": 100000,
                "effects": {},
                "paid": False,
            }
            if economic
            else await self.intent(user, payload.get("objective") or payload.get("goal"), meta, sid)
        )
        if (
            economic
            and getattr(self, "configured_paper", False)
            and not await asyncio.to_thread(self.model_ready)
        ):
            policy = payload["economic_cycle"]
            if any(s["max_quantity"] > 10 for s in policy.get("strategy", {}).get("services", [])):
                raise HTTPException(422, "Native strategy exceeds bounded source scale")
            for goal in policy["goals"]:
                language = await prepare_work_language(
                    goal, consumer="economic_strategy", tenant_id=t, operation_id=sid
                )
                objectives = language.research_objectives if language else ()
                if not objectives or len(objectives) > 8 or any(x[2] > 10 for x in objectives):
                    raise HTTPException(422, "Unresolved native economic goal")
            intent["execution"] = "ile_economic_cycle"
        if self.governance is not None:
            self.grant(
                t, p, intent, actor=request.agent_id, binding=identity("schedule-config", sid)
            )
        if not self.schedules.configure(t, sid, p, request.max_runs, intent, metadata=spec):
            conflict("Schedule rejected")
        return self.schedule_view(user, sid)

    def revise_strategy(self, user, sid, request):
        from types import SimpleNamespace
        from copy import deepcopy
        from .economic_cycle import validate_policy

        t, p = self.scope(user)
        row = self.schedule_row(user, sid)
        if (
            request.expected_revision is None
            or request.expected_revision != row["revision"]
            or request.name is not None
            or request.description is not None
            or request.max_runs is not None
            or not isinstance(request.mission_payload, dict)
        ):
            conflict("Explicit current schedule revision and strategic payload only")
        old = row["intent"].get("economic_cycle", {})
        value = request.mission_payload.get("economic_cycle", {})
        if not old.get("strategy") or not isinstance(value, dict) or not value.get("strategy"):
            conflict("Only strategic objectives support revision")
        validate_policy(SimpleNamespace(**row["metadata"]), request.mission_payload)
        if value["strategy"]["revision"] != old["strategy"]["revision"] + 1 or {
            k: v for k, v in value.items() if k != "strategy"
        } != {k: v for k, v in old.items() if k != "strategy"}:
            conflict("Strategy revision must preserve existing operational limits")
        if row["intent"].get("execution") == "ile_economic_cycle" and any(
            s["max_quantity"] > 10 for s in value["strategy"]["services"]
        ):
            raise HTTPException(422, "Native strategy exceeds bounded source scale")
        intent = {**row["intent"], "economic_cycle": deepcopy(value)}
        binding = identity(
            "strategy-revision", sid, str(row["revision"] + 1), fingerprint(value["strategy"])
        )
        grant = self.grant(t, p, intent, actor=row["metadata"]["agent_id"], binding=binding)
        if not self.schedules.revise_strategy(t, sid, p, row["revision"], intent, grant, binding):
            conflict("Objective revision held for pending acquisition, cost or authority")
        return self.schedule_view(user, sid)

    def schedule_row(self, user, sid):
        t, p = self.scope(user)
        r = self.repo.tenant_snapshot(t)["schedules"].get(identity(t, sid))
        if not r or r["principal"] != p or r["deleted"]:
            raise HTTPException(404, "Schedule not found")
        return r

    def schedule_view(self, user, sid):
        t, p = self.scope(user)
        r = self.schedule_row(user, sid)
        m = r["metadata"]
        projection = self.schedules.project(t, sid, p)
        return dict(
            id=sid,
            name=m["name"],
            description=m["description"],
            tenant_id=t,
            agent_id=m["agent_id"],
            created_by=p,
            trigger_type=m["trigger_type"],
            cron_expression=m["cron_expression"],
            interval_seconds=m["interval_seconds"],
            mission_payload=m["mission_payload"],
            is_active=r["active"],
            max_runs=r["cap"],
            run_count=r["count"],
            revision=r["revision"],
            strategy_history=r.get("strategy_history", []),
            last_run_at=None,
            next_run_at=self.schedules.next_nominal(r),
            last_run_status=(
                STATUS.get(projection["state"], projection["state"]) if projection else None
            ),
            last_run_mission_id=(
                self.public(projection["command"]) if projection and projection["command"] else None
            ),
            created_at=None,
            updated_at=None,
        )

    def schedule_list(self, user, active):
        t, p = self.scope(user)
        import json

        return [
            self.schedule_view(user, json.loads(k)[1])
            for k, r in self.repo.tenant_snapshot(t)["schedules"].items()
            if r["principal"] == p and not r["deleted"] and (not active or r["active"])
        ]

    def schedule_change(self, user, sid, active, deleted=False):
        self.schedule_row(user, sid)
        t, p = self.scope(user)
        if not self.schedules.set_active(t, sid, p, active, deleted):
            conflict("Schedule change rejected")
        return None if deleted else self.schedule_view(user, sid)

    def fire(self, user, sid, kind, slot, *, nominal_now=None):
        r = self.schedule_row(user, sid)
        t, p = self.scope(user)
        if not self.principal_lookup(t, p) or not self.agent_lookup(t, r["metadata"]["agent_id"]):
            conflict("Schedule owner or agent unavailable")
        i = r["intent"]
        if "economic_cycle" in i:
            conflict("Economic cycles require nominal scheduler authority")
        oid = self.schedules.occurrence(t, sid, kind, slot, p)
        grant = self.grant(t, p, i, actor=r["metadata"]["agent_id"], binding=oid)
        if oid not in self.repo.tenant_snapshot(t)["occurrences"]:
            self.check_native_source_learning(t, i)
        k = self.schedules.submit(
            t, sid, p, kind, slot, r["revision"], i, grant, nominal_now=nominal_now
        )
        if k is None:
            conflict("Occurrence rejected")
        return {
            "job_id": sid,
            "mission_id": self.public(k),
            "message": "Occurrence admitted",
        }

    def due_schedules(self, now):
        import json

        cutoff = datetime.fromisoformat(self.schedules.utc_slot(now))
        due = []
        for t in self.tenants:
            for k, row in self.repo.tenant_snapshot(t)["schedules"].items():
                slot = self.schedules.next_nominal(row)
                if slot and datetime.fromisoformat(slot) <= cutoff:
                    due.append((t, json.loads(k)[1], row["principal"], slot))
        return sorted(due, key=lambda x: (datetime.fromisoformat(x[3]), x[0], x[1]))
