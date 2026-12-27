"""
Governance Lifecycle Hooks
Integration hooks for agent and mission lifecycle events

Built with Pride for Obex Blackvault
"""

import uuid
import asyncio
from typing import Dict, Any, Optional
from datetime import datetime
import logging

from backend.database.session import get_db, SessionLocal
from backend.database.repositories import (
    AssetRepository,
    LineageRepository,
    AuditRepository,
    ApprovalRepository,
)
from backend.database.governance_models import (
    AssetType,
    GovernanceAsset,
    RiskTier,
    ApprovalStatus,
    AuthorityLevel,
)
from backend.database.cache_manager import cache_manager
from backend.agents.integration.nats_governance import governance_nats

logger = logging.getLogger(__name__)


class GovernanceHooks:
    """
    Lifecycle hooks for governance integration

    Hooks into agent and mission lifecycle to:
    - Auto-register assets
    - Track lineage
    - Enforce policies
    - Audit events
    """

    @staticmethod
    async def on_agent_created(
        agent_id: str,
        agent_type: str,
        tenant_id: str,
        owner_id: str,
        name: str,
        model: str,
        capabilities: list,
        config: dict,
        db=None,
    ) -> None:
        """
        Hook called when agent is created

        Actions:
        - Register in governance asset registry
        - Calculate initial risk score
        - Apply default tags
        - Create lineage event
        - Audit log

        Args:
            agent_id: Agent ID
            agent_type: Agent type
            tenant_id: Tenant ID
            owner_id: Owner user ID
            name: Agent name
            model: LLM model used
            capabilities: List of capabilities
            config: Agent configuration
        """

        def persist(db):

            # Register asset
            asset_repo = AssetRepository(db)
            _ = asset_repo.create_asset(
                id=agent_id,
                name=name,
                asset_type=AssetType.AGENT,
                owner_id=owner_id,
                tenant_id=tenant_id,
                description=f"{agent_type} agent using {model}",
                version="1.0.0",
                tags=["agent", agent_type.lower()],
                asset_metadata={
                    "model": model,
                    "capabilities": capabilities,
                    "config": config,
                },
            )

            # Create lineage event
            lineage_repo = LineageRepository(db)
            lineage_repo.create_event(
                id=str(uuid.uuid4()),
                asset_id=agent_id,
                event_type="created",
                actor_id=owner_id,
                event_data={
                    "agent_type": agent_type,
                    "model": model,
                    "timestamp": datetime.utcnow().isoformat(),
                },
            )

            # Create audit event
            audit_repo = AuditRepository(db)
            audit_repo.create_event(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                event_type="agent_created",
                event_category="lifecycle",
                severity="info",
                actor_id=owner_id,
                actor_type="user",
                outcome="success",
                asset_id=agent_id,
                event_data={"agent_type": agent_type, "model": model},
            )

            # Commit changes
            db.commit()

        def persist_owned():
            # Own the session and transaction inside its thread. Async host
            # tasks must not block the event loop waiting for SQLite writers.
            with SessionLocal() as owned:
                try:
                    persist(owned)
                except Exception:
                    owned.rollback()
                    raise

        try:
            if db is None:
                await asyncio.to_thread(persist_owned)
            else:
                persist(db)

            # Trigger async risk calculation
            await governance_nats.publish_risk_recalculation(
                agent_id,
                "initial_assessment",
                {"agent_type": agent_type, "model": model},
            )

            logger.info(f"Governance: Registered agent {agent_id}")

        except Exception as e:
            logger.error(f"Governance hook failed for agent {agent_id}: {e}")
            # Don't fail agent creation if governance fails

    @staticmethod
    async def on_agent_updated(
        agent_id: str, tenant_id: str, actor_id: str, changes: Dict[str, Any], db=None
    ) -> None:
        """
        Hook called when agent is updated

        Actions:
        - Update asset metadata
        - Create lineage event
        - Recalculate risk if needed
        - Invalidate caches
        - Audit log

        Args:
            agent_id: Agent ID
            tenant_id: Tenant ID
            actor_id: User who made the change
            changes: Dictionary of changed fields
        """
        try:
            if db is None:
                db = next(get_db())

            # Update asset
            asset_repo = AssetRepository(db)
            asset = asset_repo.get(agent_id)
            if not asset:
                logger.warning(f"Asset {agent_id} not found in governance")
                return

            # Update metadata with changes
            asset_metadata = asset.asset_metadata or {}
            asset_metadata.update(changes)
            asset_repo.update(agent_id, asset_metadata=asset_metadata)

            # Create lineage event
            lineage_repo = LineageRepository(db)
            lineage_repo.create_event(
                id=str(uuid.uuid4()),
                asset_id=agent_id,
                event_type="updated",
                actor_id=actor_id,
                event_data={
                    "changes": changes,
                    "timestamp": datetime.utcnow().isoformat(),
                },
            )

            # Create audit event
            audit_repo = AuditRepository(db)
            audit_repo.create_event(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                event_type="agent_updated",
                event_category="modification",
                severity="info",
                actor_id=actor_id,
                actor_type="user",
                outcome="success",
                asset_id=agent_id,
                event_data={"changes": changes},
            )

            # Commit changes
            db.commit()

            # Invalidate caches
            cache_manager.invalidate_asset(agent_id)

            # Recalculate risk if significant change
            significant_changes = ["model", "capabilities", "permissions"]
            if any(key in changes for key in significant_changes):
                await governance_nats.publish_risk_recalculation(
                    agent_id, "configuration_change", {"changes": changes}
                )

            logger.info(f"Governance: Updated agent {agent_id}")

        except Exception as e:
            logger.error(f"Governance hook failed for agent {agent_id}: {e}")

    @staticmethod
    async def on_agent_deleted(agent_id: str, tenant_id: str, actor_id: str, db=None) -> None:
        """
        Hook called when agent is deleted

        Actions:
        - Archive asset (soft delete)
        - Create lineage event
        - Check for dependent assets
        - Invalidate caches
        - Audit log

        Args:
            agent_id: Agent ID
            tenant_id: Tenant ID
            actor_id: User who deleted
        """
        try:
            if db is None:
                db = next(get_db())

            # Archive asset
            asset_repo = AssetRepository(db)
            asset_repo.archive_asset(agent_id)

            # Create lineage event
            lineage_repo = LineageRepository(db)
            lineage_repo.create_event(
                id=str(uuid.uuid4()),
                asset_id=agent_id,
                event_type="deleted",
                actor_id=actor_id,
                event_data={"timestamp": datetime.utcnow().isoformat()},
            )

            # Create audit event
            audit_repo = AuditRepository(db)
            audit_repo.create_event(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                event_type="agent_deleted",
                event_category="lifecycle",
                severity="warning",
                actor_id=actor_id,
                actor_type="user",
                outcome="success",
                asset_id=agent_id,
            )

            # Commit changes
            db.commit()

            # Check for dependents
            dependents = asset_repo.get_dependents(agent_id)
            if dependents:
                await governance_nats.publish_alert(
                    "warning",
                    f"Agent {agent_id} deleted with {len(dependents)} dependents",
                    f"Assets depending on deleted agent: {[d.id for d in dependents]}",
                    agent_id,
                )

            # Invalidate caches
            cache_manager.invalidate_asset(agent_id)

            logger.info(f"Governance: Archived agent {agent_id}")

        except Exception as e:
            logger.error(f"Governance hook failed for agent deletion {agent_id}: {e}")

    @staticmethod
    def lock_authority(db, tenant):
        """Serialize native policy/approval changes with canonical admission and
        effect-intent verification on the actual PostgreSQL tenant boundary."""
        from sqlalchemy import text

        if db.get_bind().dialect.name == "postgresql":
            db.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                {"key": "nested.governance:" + tenant},
            )

    @staticmethod
    def execution_authority(db, tenant, principal):
        """Use the native tenant/principal record. Explicitly fixture-only roles.

        The existing User model has no governance role column. A disposable
        tenant's trusted settings supply that mapping; absent authority is not
        inferred from a request or from the fact that a credential exists.
        """
        from backend.database.models import Tenant, User

        user = db.query(User).filter_by(id=principal, tenant_id=tenant, is_active=True).first()
        org = db.query(Tenant).filter_by(id=tenant, is_active=True).first()
        cfg = (org.settings or {}).get("fixture_governance") if org else None
        if not user or not isinstance(cfg, dict) or cfg.get("mode") != "fixture":
            return None, None
        level = cfg.get("authorities", {}).get(principal)
        if type(level) is not int or not 1 <= level <= 4:
            return None, None
        return level, cfg

    @staticmethod
    def authorize_operation(
        tenant, principal, intent, *, actor=None, binding=None, record=True, db=None
    ):
        """Existing policy, risk, approval, asset and audit owners authorize a
        bound fixture operation. No new approval store; no self-issued permit.

        Return a reciprocal decision (including reasons and exact missing
        approval). Re-evaluate current policy instead of caching permissions.
        """
        from backend.core.execution.identity import fingerprint
        from backend.agents.compliance.policy_engine import Policy, PolicyStatus as MemoryStatus
        from backend.agents.compliance.policy_evaluator import (
            EvaluationContext,
            get_policy_evaluator,
        )
        from backend.agents.compliance.regulatory_mapping import AutonomousAuthorityRule
        from backend.agents.registry.asset_registry import AIAsset, AssetType as MemoryType
        from backend.database.models import Agent
        from backend.database.governance_models import (
            AssetStatus,
            ComplianceStatus,
        )
        from backend.database.repositories.policy_repository import PolicyRepository
        from datetime import timedelta

        if db is None:
            try:
                with SessionLocal() as owned:
                    return GovernanceHooks.authorize_operation(
                        tenant,
                        principal,
                        intent,
                        actor=actor,
                        binding=binding,
                        record=record,
                        db=owned,
                    )
            except Exception as exc:
                logger.warning("Scoped governance unavailable: %s", type(exc).__name__)
                return {"status": "unavailable", "reason": "governance evidence unavailable"}
        GovernanceHooks.lock_authority(db, tenant)
        level, cfg = GovernanceHooks.execution_authority(db, tenant, principal)
        if cfg is None:
            return {"status": "denied", "reason": "principal or fixture authority unavailable"}
        actor = actor or cfg.get("actor")
        if actor not in cfg.get("actors", [cfg.get("actor")]):
            return {"status": "denied", "reason": "actor outside explicitly delegated scope"}
        asset = AssetRepository(db).get(actor) if actor else None
        if not asset or asset.tenant_id != tenant:
            return {"status": "denied", "reason": "registered scoped asset required"}
        operation = (
            "economic_cycle"
            if "economic_cycle" in intent
            else (
                "coordinate"
                if "workforce_plan" in intent
                else (
                    "compensate"
                    if "compensation_of" in intent
                    else next(iter(intent.get("effects", {})), "unknown")
                )
            )
        )
        payload = next(iter(intent.get("effects", {}).values()), {})
        mode = (
            payload.get("campaign_contract")
            or payload.get("operation")
            or payload.get("effect_kind")
        )
        if operation == "work" and mode:
            operation = mode
        asset_type = asset.asset_type.value
        quote = intent.get("paper_quote", {})
        bounds = intent.get("economic_cycle", {})
        scope = {
            "tenant": tenant,
            "principal": principal,
            "actor": actor,
            "intent_digest": fingerprint(intent),
            "operation": operation,
            "binding": binding,
            "parent": intent.get("parent") or payload.get("source"),
            "role": intent.get("role") or payload.get("role"),
            "book": quote.get("book")
            or ("paper:USD" if bounds or intent.get("paper_parent") else None),
            "liability": quote.get(
                "max_cost_cents", bounds.get("max_offer_liability_cents", intent.get("cap", 0))
            ),
            "total_liability": bounds.get("max_total_liability_cents"),
            "deadline": intent.get("deadline"),
            "provider": "fixture",
            "content_digest": payload.get("content_digest"),
            "scope_digest": fingerprint(payload),
        }
        if bounds.get("portfolio_version") in (2, 3):
            # The original native governance owner explicitly delegates the
            # wider commitment envelope; a v1 economic grant is not enough.
            scope["portfolio_bounds"] = {
                k: bounds.get(k)
                for k in (
                    "max_members_per_slot",
                    "max_outstanding_contracts",
                    "max_outstanding_liability_cents",
                )
            }
        internal = intent.get("metadata", {}).get("internal_offer")
        if bounds.get("portfolio_version") == 3:
            scope["enterprise_bounds"] = {
                "max_internal_liability_cents": bounds.get("max_internal_liability_cents"),
                "internal_goals_digest": fingerprint(bounds.get("internal_goals")),
            }
        acquisition = intent.get("metadata", {}).get("strategy_acquisition")
        strategy = bounds.get("strategy") or (acquisition or {}).get("strategy")
        if strategy:
            scope["strategy_objective"] = {
                "revision": strategy.get("revision"),
                "digest": fingerprint(strategy),
            }
        if acquisition:
            scope["strategy_acquisition"] = fingerprint(acquisition)
        if internal:
            scope["internal_work"] = {
                "kind": internal.get("kind"),
                "priority": internal.get("priority"),
                "terms_digest": fingerprint(internal),
            }
        enterprise_allowed = True
        if "enterprise_bounds" in scope:
            cap = scope["enterprise_bounds"]["max_internal_liability_cents"]
            enterprise_allowed = type(cap) is int and 0 < cap <= cfg.get(
                "max_internal_liability_cents", 0
            )
        if strategy:
            from backend.core.execution.economic_cycle import valid_strategy

            allowed = cfg.get("strategy_services", [])
            enterprise_allowed = (
                enterprise_allowed
                and valid_strategy(strategy)
                and all(
                    any(
                        req["category"] == permit.get("category")
                        and set(req["cities"]) <= set(permit.get("cities", []))
                        and req["max_quantity"] <= permit.get("max_quantity", 0)
                        for permit in allowed
                    )
                    for req in strategy["services"]
                )
            )
            if "acquisition_cap_cents" in strategy:
                enterprise_allowed = (
                    enterprise_allowed
                    and strategy["acquisition_cap_cents"]
                    <= cfg.get("max_strategy_acquisition_cents", 0)
                    and strategy["max_quotes_per_slot"]
                    <= cfg.get("max_strategy_quotes_per_slot", 0)
                )
            if "auto_trial_priority" in strategy:
                enterprise_allowed = (
                    enterprise_allowed
                    and strategy["auto_trial_priority"] <= cfg.get("max_internal_priority", 0)
                    and "reviewer" in cfg.get("internal_trial_capabilities", [])
                )
            if acquisition:
                enterprise_allowed = enterprise_allowed and "economic_cycle" in cfg.get(
                    "operations", []
                )
        if internal:
            enterprise_allowed = (
                enterprise_allowed
                and internal.get("kind") in cfg.get("internal_work_kinds", [])
                and type(internal.get("priority")) is int
                and 0 < internal["priority"] <= cfg.get("max_internal_priority", 0)
                and type(internal.get("liability_cents")) is int
                and 0 < internal["liability_cents"] <= cfg.get("max_internal_liability_cents", 0)
                and internal.get("capability")
                in cfg.get("internal_trial_capabilities", ["researcher"])
            )
        portfolio = scope.get("portfolio_bounds", {})
        portfolio_allowed = not portfolio or all(
            type(portfolio[k]) is int and 0 < portfolio[k] <= cfg.get(limit, 0)
            for k, limit in (
                ("max_members_per_slot", "max_portfolio_members"),
                ("max_outstanding_contracts", "max_portfolio_outstanding_contracts"),
                ("max_outstanding_liability_cents", "max_portfolio_exposure_cents"),
            )
        )
        # Existing restriction ledger supplies the allowed fixture operations;
        # no live tool may be inferred from arbitrary operation text.
        decision = {"scope": scope, "status": "denied", "reason": "", "approval_id": None}
        # Explicit source delegation remains current at every actual public read
        # and coordinated parent grant, not merely at process startup.
        from backend.core.execution.contracts import read_only_effect

        marker = payload.get("source_mode") or intent.get("source_mode")
        source_ok = True
        if marker or operation == "public_source_read":
            if marker == "public_website":
                from backend.core.execution.public_source import PublicWebsite
                from backend.ile_engine.ile.linguistic.document_scope import DOCUMENT

                source_ok = (
                    cfg.get("paper_public_website_read") is True
                    and (
                        (payload.get("criteria") or {}).get("category") != DOCUMENT
                        or cfg.get("paper_public_document_read") is True
                    )
                    and cfg.get("paper_research_source") == "austin_issued_permits"
                    and operation == "public_source_read"
                    and read_only_effect(payload)
                    and payload.get("execution") == "ile_read_only"
                    and PublicWebsite.supports(payload.get("criteria"))
                    and intent.get("metadata", {}).get("entry") == "mission"
                    and not intent.get("parent")
                )
            else:
                source_ok = (
                    marker == "austin_issued_permits"
                    and cfg.get("paper_research_source") == marker
                    and (
                        (
                            operation == "public_source_read"
                            and read_only_effect(payload)
                            and "website" not in (payload.get("criteria") or {})
                        )
                        or (
                            operation == "coordinate"
                            and intent.get("execution") == "ile_verified_plan"
                        )
                    )
                )
        if (
            asset_type != "agent"
            or asset.status != AssetStatus.ACTIVE
            or asset.compliance_status != ComplianceStatus.COMPLIANT
            or asset.risk_tier is None
            or not db.query(Agent).filter_by(id=actor, tenant_id=tenant).first()
        ):
            decision["reason"] = "asset unavailable, unassessed or non-compliant"
        elif (
            not isinstance(binding, str)
            or not binding
            or intent.get("paid") is not False
            or operation not in cfg.get("operations", [])
            or not source_ok
            or not portfolio_allowed
            or not enterprise_allowed
            or (scope["book"] not in (None, "paper:USD"))
            or type(scope["liability"]) is not int
            or not 0 <= scope["liability"] <= cfg.get("max_offer_liability_cents", 0)
            or (
                scope["total_liability"] is not None
                and not 0 < scope["total_liability"] <= cfg.get("max_total_liability_cents", 0)
            )
        ):
            decision["reason"] = "operation, provenance or exposure outside delegated scope"
        else:
            # Persisted definitions are the selected scope's source. Use the
            # existing evaluator; not a second policy interpreter or store.
            rows = [
                r
                for r in PolicyRepository(db).get_active_policies(tenant)
                if not r.applies_to or asset_type in r.applies_to or actor in r.applies_to
            ]
            policies = []
            for row in sorted(rows, key=lambda r: (-r.priority, r.id)):
                policy = Policy.from_dict(row.rules)
                if policy.policy_id != row.id or policy.status != MemoryStatus.ACTIVE:
                    raise ValueError("inconsistent persisted policy")
                policies.append(policy)
            snapshot = fingerprint(
                {
                    "policies": [
                        [r.id, r.updated_at.isoformat(), r.rules]
                        for r in sorted(rows, key=lambda x: x.id)
                    ],
                    "asset": [
                        actor,
                        asset.updated_at.isoformat(),
                        asset.risk_tier.value,
                        asset.compliance_status.value,
                    ],
                    "authority": level,
                    # Availability is a canonical reservation constraint, not a
                    # grant to act. Do not revoke unrelated existing permissions
                    # on an inventory change; resource admission/effect owners
                    # validate present availability separately.
                    "delegation": {k: v for k, v in cfg.items() if k != "workforce_role_capacity"},
                }
            )
            decision["policy_digest"] = snapshot
            if not policies:
                decision.update(status="unavailable", reason="no active durable governance policy")
            else:
                context = EvaluationContext(
                    asset=AIAsset(
                        actor,
                        MemoryType.AGENT,
                        asset.name,
                        asset.description or "",
                        asset.owner_id,
                        metadata=asset.asset_metadata or {},
                        tags=asset.tags or [],
                    ),
                    operation=operation,
                    user_id=principal,
                    user_role=str(level),
                    user_authority_level=level,
                    timestamp=datetime.utcnow(),
                    metadata=scope,
                    persisted_risk={"tier": asset.risk_tier.value, "score": asset.risk_score or 0},
                )
                result = get_policy_evaluator().evaluate(context, policies=policies)
                decision["policy_ids"] = result.policies_evaluated
                decision["matched"] = result.policies_matched
                risk = asset.risk_tier
                required = max(result.min_authority_level or 0, 3 if risk == RiskTier.HIGH else 0)
                if not result.allowed:
                    decision["reason"] = result.reason
                elif risk == RiskTier.UNACCEPTABLE:
                    decision["reason"] = "unacceptable risk prohibited in selected fixture"
                else:
                    approval_scope = {
                        "scope": scope,
                        "policy_digest": snapshot,
                        "required": required,
                    }
                    aid = "exec-" + fingerprint(approval_scope)[:40]
                    now = datetime.utcnow()
                    approval = ApprovalRepository(db).get(aid) if required else None
                    valid = bool(
                        approval
                        and approval.tenant_id == tenant
                        and approval.asset_id == actor
                        and approval.requested_by == principal
                        and approval.context == approval_scope
                        and approval.status == ApprovalStatus.APPROVED
                        and approval.approved_by != principal
                        and approval.expires_at
                        and approval.expires_at > now
                        and (
                            GovernanceHooks.execution_authority(db, tenant, approval.approved_by)[0]
                            or 0
                        )
                        >= required
                    )
                    if required and not valid:
                        if not approval and record:
                            ApprovalRepository(db).create_approval_request(
                                id=aid,
                                asset_id=actor,
                                tenant_id=tenant,
                                request_type="scoped_execution",
                                requested_by=principal,
                                required_authority=list(AuthorityLevel)[required],
                                risk_tier=risk,
                                context=approval_scope,
                                expires_at=now + timedelta(hours=1),
                            )
                        decision.update(
                            status=(
                                "pending"
                                if not approval or approval.status == ApprovalStatus.PENDING
                                else "denied"
                            ),
                            reason="exact current-scope approval required",
                            approval_id=aid,
                        )
                    else:
                        rule = AutonomousAuthorityRule().check(
                            {
                                "user_id": principal,
                                "user_authority_level": level,
                                "asset_id": actor,
                                "asset_risk_level": risk.value,
                                "human_oversight": valid,
                            }
                        )
                        decision.update(
                            status="allowed" if rule.allowed else "denied",
                            reason=rule.reason,
                            approval_id=aid if required else None,
                        )
        if record:
            eid = str(uuid.uuid4())
            decision["decision_id"] = eid
            AuditRepository(db).create_event(
                id=eid,
                tenant_id=tenant,
                asset_id=actor,
                event_type="scoped_execution_decision",
                event_category="compliance",
                severity="info" if decision["status"] == "allowed" else "warning",
                actor_id=principal,
                actor_type="user",
                outcome="success" if decision["status"] == "allowed" else "blocked",
                event_data=decision,
            )
        return decision

    @staticmethod
    def verify_operation_decision(tenant, principal, intent, decision, *, db=None):
        """Check existing immutable audit evidence and current durable policy,
        inside the canonical SQL transaction when supplied by its repository."""
        from backend.core.execution.identity import fingerprint

        try:
            if db is None:
                with SessionLocal() as owned:
                    return GovernanceHooks.verify_operation_decision(
                        tenant, principal, intent, decision, db=owned
                    )
            GovernanceHooks.lock_authority(db, tenant)
            if not isinstance(decision, dict) or decision.get("status") != "allowed":
                return False
            scope = decision["scope"]
            if (scope["tenant"], scope["principal"], scope["intent_digest"]) != (
                tenant,
                principal,
                fingerprint(intent),
            ):
                return False
            event = AuditRepository(db).get(decision.get("decision_id"))
            if (
                not event
                or event.tenant_id != tenant
                or event.actor_id != principal
                or event.asset_id != scope["actor"]
                or event.event_type != "scoped_execution_decision"
                or event.outcome != "success"
                or event.event_data != decision
            ):
                return False
            now = GovernanceHooks.authorize_operation(
                tenant,
                principal,
                intent,
                actor=scope["actor"],
                binding=scope["binding"],
                record=False,
                db=db,
            )
            return (
                now.get("status") == "allowed"
                and now.get("scope") == scope
                and now.get("policy_digest") == decision.get("policy_digest")
                and now.get("approval_id") == decision.get("approval_id")
            )
        except Exception:
            return False

    @staticmethod
    def approval_view(row, db):
        """Both existing approval API shapes project the same durable row."""
        asset = AssetRepository(db).get(row.asset_id)
        return {
            "id": row.id,
            "agent_id": row.asset_id,
            "agent_type": "agent",
            "tool_name": row.context["scope"]["operation"],
            "parameters": row.context["scope"],
            "reason": "Scope-bound execution approval",
            "requested_at": row.requested_at.isoformat(),
            "status": row.status.value,
            "approved_by": row.approved_by,
            "approved_at": row.approved_at.isoformat() if row.approved_at else None,
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
            "metadata": {
                "policy_digest": row.context["policy_digest"],
                "required_authority": list(AuthorityLevel).index(row.required_authority),
                "requested_by": row.requested_by,
                "tenant": row.tenant_id,
                "risk_tier": row.risk_tier.value,
                "risk_score": asset.risk_score if asset else None,
                "rejection_reason": row.rejection_reason,
            },
        }

    @staticmethod
    def scoped_approvals(tenant, principal, status=None, asset_id=None, limit=100):
        from backend.database.governance_models import GovernanceApproval

        with SessionLocal() as db:
            GovernanceHooks.lock_authority(db, tenant)
            level, _ = GovernanceHooks.execution_authority(db, tenant, principal)
            if level is None:
                return None
            q = db.query(GovernanceApproval).filter_by(
                tenant_id=tenant, request_type="scoped_execution"
            )
            if asset_id:
                q = q.filter_by(asset_id=asset_id)
            if status:
                try:
                    q = q.filter_by(status=ApprovalStatus(status))
                except ValueError:
                    return []
            rows = q.order_by(GovernanceApproval.requested_at.desc()).all()
            return [
                GovernanceHooks.approval_view(r, db)
                for r in rows
                if principal == r.requested_by
                or level >= list(AuthorityLevel).index(r.required_authority)
            ][:limit]

    @staticmethod
    def scoped_approval(tenant, principal, approval_id, *, approve=False, action=None, reason=None):
        """One native durable approval lifecycle for both API entry points.
        Approval and revocation share the authority lock with effect admission."""
        from backend.database.governance_models import GovernanceApproval

        with SessionLocal() as db:
            GovernanceHooks.lock_authority(db, tenant)
            level, _ = GovernanceHooks.execution_authority(db, tenant, principal)
            row = (
                db.query(GovernanceApproval)
                .filter_by(id=approval_id, tenant_id=tenant, request_type="scoped_execution")
                .with_for_update()
                .first()
            )
            if not row or level is None:
                return None
            required = list(AuthorityLevel).index(row.required_authority)
            if principal != row.requested_by and level < required:
                return None
            action = action or ("approve" if approve else None)
            if action:
                now = datetime.utcnow()
                if action == "approve":
                    if (
                        principal == row.requested_by
                        or level < required
                        or row.status != ApprovalStatus.PENDING
                        or not row.expires_at
                        or row.expires_at <= now
                    ):
                        return None
                    # Native approval scope is immutable; the runtime still
                    # re-evaluates exact current policy when consuming it.
                    row.status = ApprovalStatus.APPROVED
                    row.approved_by = principal
                    row.approved_at = now
                elif action == "reject":
                    if (
                        level < required
                        or principal == row.requested_by
                        or row.status != ApprovalStatus.PENDING
                    ):
                        return None
                    row.status = ApprovalStatus.REJECTED
                    row.rejection_reason = reason or "rejected"
                elif action == "revoke":
                    if row.status not in (ApprovalStatus.PENDING, ApprovalStatus.APPROVED):
                        return None
                    if principal != row.requested_by and level < required:
                        return None
                    row.status = ApprovalStatus.EXPIRED
                    row.rejection_reason = "revoked: " + (reason or "withdrawn")
                else:
                    return None
                db.flush()
                AuditRepository(db).create_event(
                    id=str(uuid.uuid4()),
                    tenant_id=tenant,
                    asset_id=row.asset_id,
                    event_type="approval_transition",
                    event_category="compliance",
                    severity="info",
                    actor_id=principal,
                    actor_type="user",
                    outcome="success",
                    event_data={
                        "approval_id": row.id,
                        "action": action,
                        "status": row.status.value,
                        "scope": row.context,
                    },
                    commit=False,
                )
                db.commit()
            return GovernanceHooks.approval_view(row, db)

    @staticmethod
    async def on_mission_started(mission_id, agent_id, tenant_id, objective, context, db=None):
        """Compatibility hook consumes the same scoped decision, never a
        competing boolean/risk-only authorization."""
        decision = context.get("authorization") if isinstance(context, dict) else None
        intent = context.get("intent") if isinstance(context, dict) else None
        scope = (decision or {}).get("scope", {})
        allowed = (
            isinstance(intent, dict)
            and scope.get("actor") == agent_id
            and GovernanceHooks.verify_operation_decision(
                tenant_id, scope.get("principal"), intent, decision, db=db
            )
        )
        if not allowed:

            def blocked(session):
                asset = AssetRepository(session).get(agent_id)
                if asset and asset.tenant_id == tenant_id:
                    AuditRepository(session).create_event(
                        id=str(uuid.uuid4()),
                        tenant_id=tenant_id,
                        asset_id=agent_id,
                        event_type="mission_blocked",
                        event_category="compliance",
                        severity="warning",
                        actor_id=agent_id,
                        actor_type="agent",
                        outcome="blocked",
                        event_data={
                            "mission_id": mission_id,
                            "reason": "missing or invalid scoped authorization",
                        },
                    )

            try:
                if db is not None:
                    blocked(db)
                else:
                    with SessionLocal() as owned:
                        blocked(owned)
            except Exception:
                logger.warning("Mission denial audit unavailable")
        return bool(allowed)

    @staticmethod
    async def on_mission_completed(
        mission_id: str,
        agent_id: Optional[str],
        tenant_id: str,
        status: str,
        result: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None,
        db=None,
    ) -> None:
        """
        Hook called after mission execution completes

        Actions:
        - Update agent performance metrics
        - Create lineage event
        - Adjust risk score if needed
        - Audit log

        Args:
            mission_id: Mission ID
            agent_id: Agent ID
            tenant_id: Tenant ID
            status: Mission status (success, failure, etc.)
            result: Mission result
            error: Error message if failed
        """

        def persist(db):

            # Persist only a lineage relation whose actual asset belongs to the tenant.
            asset = (
                db.query(GovernanceAsset)
                .filter(GovernanceAsset.id == agent_id, GovernanceAsset.tenant_id == tenant_id)
                .first()
                if agent_id
                else None
            )
            bound_id = asset.id if asset else None
            if bound_id:
                LineageRepository(db).create_event(
                    id=str(uuid.uuid4()),
                    asset_id=bound_id,
                    event_type="mission_completed",
                    actor_id=bound_id,
                    event_data={
                        "mission_id": mission_id,
                        "status": status,
                        "timestamp": datetime.utcnow().isoformat(),
                    },
                )
            AuditRepository(db).create_event(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                event_type="mission_completed",
                event_category="execution",
                severity="error" if status.lower() in ("failed", "failure") else "info",
                actor_id=bound_id or "system",
                actor_type="agent" if bound_id else "system",
                outcome=status,
                asset_id=bound_id,
                event_data={
                    "mission_id": mission_id,
                    "status": status,
                    "error": error,
                    "unresolved_agent_id": agent_id if not bound_id else None,
                },
            )

            # Commit changes
            db.commit()
            return bound_id

        def persist_owned():
            # Own the session and transaction inside its thread. Async host
            # tasks must not block the event loop waiting for SQLite writers.
            with SessionLocal() as owned:
                try:
                    return persist(owned)
                except Exception:
                    owned.rollback()
                    raise

        try:
            if db is None:
                bound_id = await asyncio.to_thread(persist_owned)
            else:
                bound_id = persist(db)

            # Trigger risk recalculation if failure
            if bound_id and status.lower() in ("failed", "failure"):
                await governance_nats.publish_risk_recalculation(
                    bound_id,
                    "mission_failure",
                    {"mission_id": mission_id, "error": error},
                )

            logger.info(f"Governance: Mission {mission_id} completed with status {status}")

        except Exception as e:
            logger.error(f"Governance hook failed for mission completion: {e}")


# Global hooks instance
governance_hooks = GovernanceHooks()
