"""
Policy API Routes - REST API for policy management.

Provides endpoints for policy CRUD, templates, evaluation, and analytics.

Author: Dev Team Lead
Date: 2026-02-27
Built with Pride for Obex Blackvault
"""

from datetime import datetime
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException, Query, Depends
from pydantic import BaseModel
import uuid

from backend.agents.compliance.policy_engine import (
    Policy,
    PolicyCondition,
    PolicyAction,
    PolicyStatus,
    ConditionType,
    ConditionOperator,
    ActionType,
    get_policy_manager,
)
from backend.agents.compliance.policy_evaluator import (
    EvaluationContext,
    get_policy_evaluator,
)
from backend.agents.registry.asset_registry import get_registry


router = APIRouter(prefix="/api/v1/policies", tags=["policies"])


# ============================================================================
# Request/Response Models
# ============================================================================


class PolicyConditionRequest(BaseModel):
    """Request model for policy condition."""

    condition_type: str
    operator: str
    field: str
    value: Any
    and_conditions: List["PolicyConditionRequest"] = []
    or_conditions: List["PolicyConditionRequest"] = []
    not_condition: Optional["PolicyConditionRequest"] = None


class PolicyActionRequest(BaseModel):
    """Request model for policy action."""

    action_type: str
    parameters: Dict[str, Any] = {}


class CreatePolicyRequest(BaseModel):
    """Request to create a policy."""

    name: str
    description: str
    conditions: List[PolicyConditionRequest]
    actions: List[PolicyActionRequest]
    applies_to: List[str] = []
    priority: int = 0
    created_by: str


class UpdatePolicyRequest(BaseModel):
    """Request to update a policy."""

    name: Optional[str] = None
    description: Optional[str] = None
    conditions: Optional[List[PolicyConditionRequest]] = None
    actions: Optional[List[PolicyActionRequest]] = None
    applies_to: Optional[List[str]] = None
    priority: Optional[int] = None
    updated_by: str


class CreateFromTemplateRequest(BaseModel):
    """Request to create policy from template."""

    template_id: str
    name: str
    description: Optional[str] = None
    applies_to: List[str] = []
    priority: int = 0
    created_by: str


class EvaluationContextRequest(BaseModel):
    """Request model for policy evaluation."""

    asset_id: str
    operation: str
    user_id: str
    user_role: str
    user_authority_level: int
    location: Optional[str] = None
    data_accessed: List[str] = []
    api_endpoints: List[str] = []
    metadata: Dict[str, Any] = {}


# ============================================================================
# Helper Functions
# ============================================================================


def _convert_condition_request(req: PolicyConditionRequest) -> PolicyCondition:
    """Convert request model to PolicyCondition."""
    return PolicyCondition(
        condition_type=ConditionType(req.condition_type),
        operator=ConditionOperator(req.operator),
        field=req.field,
        value=req.value,
        and_conditions=[_convert_condition_request(c) for c in req.and_conditions],
        or_conditions=[_convert_condition_request(c) for c in req.or_conditions],
        not_condition=(
            _convert_condition_request(req.not_condition) if req.not_condition else None
        ),
    )


def _convert_action_request(req: PolicyActionRequest) -> PolicyAction:
    """Convert request model to PolicyAction."""
    return PolicyAction(
        action_type=ActionType(req.action_type),
        parameters=req.parameters,
    )


# ============================================================================
# Policy Management Endpoints
# ============================================================================


from backend.api.routes.auth import get_current_user
from backend.database.session import SessionLocal
from backend.database.models import Tenant
from backend.database.governance_models import GovernancePolicy, PolicyStatus as DBStatus
from backend.database.repositories.policy_repository import PolicyRepository
from backend.database.repositories.audit_repository import AuditRepository
from backend.agents.integration.governance_hooks import GovernanceHooks
from backend.core.execution.profile import require_runtime
from backend.core.execution.identity import fingerprint


def _authority(db, user, minimum=1):
    rt = require_runtime()
    if rt.governance is None:
        raise HTTPException(503, "Native governance unavailable")
    t, p = user["tenant_id"], user["user_id"]
    GovernanceHooks.lock_authority(db, t)
    level, _ = rt.governance.execution_authority(db, t, p)
    if not level or level < minimum:
        raise HTTPException(403, "Governance authority required")
    return t, p, level


def _view(repo, row):
    data = repo.policy_view(row)
    return {**data, "revision": fingerprint(data)}


def _definitions(request):
    try:
        return [_convert_condition_request(c).to_dict() for c in request.conditions], [
            _convert_action_request(a).to_dict() for a in request.actions
        ]
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, "Invalid policy definition") from exc


def _create(db, t, p, request):
    if request.created_by != p:
        raise HTTPException(403, "Policy creator must be authenticated")
    conditions, actions = _definitions(request)
    policy = Policy(
        policy_id="policy-" + uuid.uuid4().hex[:18],
        name=request.name,
        description=request.description,
        status=PolicyStatus.DRAFT,
        conditions=[PolicyCondition.from_dict(c) for c in conditions],
        actions=[PolicyAction.from_dict(a) for a in actions],
        created_by=p,
        updated_by=p,
        applies_to=request.applies_to,
        priority=request.priority,
    )
    repo = PolicyRepository(db)
    row = repo.create_policy(
        policy.policy_id,
        policy.name,
        t,
        p,
        policy.to_dict(),
        description=policy.description,
        applies_to=policy.applies_to,
        priority=policy.priority,
        conditions=conditions,
        actions=actions,
        commit=False,
    )
    view = _view(repo, row)
    AuditRepository(db).create_event(
        id=str(uuid.uuid4()),
        tenant_id=t,
        actor_id=p,
        actor_type="user",
        event_type="policy_transition",
        event_category="compliance",
        severity="info",
        outcome="success",
        event_data={
            "policy_id": row.id,
            "action": "create",
            "after_revision": view["revision"],
            "after": view,
        },
        commit=False,
    )
    db.commit()
    return view


@router.post("")
async def create_policy(request: CreatePolicyRequest, user: dict = Depends(get_current_user)):
    with SessionLocal() as db:
        t, p, _ = _authority(db, user, 3)
        return _create(db, t, p, request)


@router.get("")
async def list_policies(
    status: Optional[str] = None,
    applies_to: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    with SessionLocal() as db:
        t, _, _ = _authority(db, user)
        repo = PolicyRepository(db)
        rows = (
            db.query(GovernancePolicy)
            .filter_by(tenant_id=t)
            .order_by(GovernancePolicy.priority.desc(), GovernancePolicy.id)
            .all()
        )
        views = [
            _view(repo, r)
            for r in rows
            if (not applies_to or not r.applies_to or applies_to in r.applies_to)
        ]
        views = [v for v in views if not status or status in (v["status"], v["storage_status"])]
        return {"total": len(views), "policies": views}


# Static templates are a catalog, not an active in-memory policy store.
@router.get("/templates")
async def list_templates(category: Optional[str] = None, user: dict = Depends(get_current_user)):
    with SessionLocal() as db:
        _authority(db, user)
    templates = get_policy_manager().list_templates(category=category)
    return {"total": len(templates), "templates": [v.to_dict() for v in templates]}


@router.get("/templates/{template_id}")
async def get_template(template_id: str, user: dict = Depends(get_current_user)):
    with SessionLocal() as db:
        _authority(db, user)
    template = get_policy_manager().get_template(template_id)
    if not template:
        raise HTTPException(404, "Template not found")
    return template.to_dict()


@router.get("/applicable")
async def get_applicable_policies(
    asset_type: Optional[str] = None, user: dict = Depends(get_current_user)
):
    return await list_policies("active", asset_type, user)


@router.get("/stats")
async def get_policy_stats(user: dict = Depends(get_current_user)):
    data = await list_policies(user=user)
    return {
        "total_policies": data["total"],
        "by_status": {
            s: sum(v["storage_status"] == s for v in data["policies"])
            for s in ("draft", "active", "inactive", "archived")
        },
        "enforcement_history": "see durable governance audit",
    }


@router.get("/{policy_id}")
async def get_policy(policy_id: str, user: dict = Depends(get_current_user)):
    with SessionLocal() as db:
        t, _, _ = _authority(db, user)
        row = db.query(GovernancePolicy).filter_by(id=policy_id, tenant_id=t).first()
        if not row:
            raise HTTPException(404, "Policy not found")
        return _view(PolicyRepository(db), row)


def _transition(policy_id, revision, action, user, claimed, updates=None):
    with SessionLocal() as db:
        t, p, _ = _authority(db, user, 3 if action == "edit" else 4)
        if claimed != p:
            raise HTTPException(403, "Governance actor must be authenticated")
        if not revision:
            raise HTTPException(409, "Expected policy revision required")
        repo = PolicyRepository(db)
        try:
            row = repo.transition_scoped(t, p, policy_id, revision, action, updates)
        except ValueError as e:
            raise HTTPException(409, str(e))
        if row is None:
            raise HTTPException(404, "Policy not found")
        return _view(repo, row)


@router.put("/{policy_id}")
async def update_policy(
    policy_id: str,
    request: UpdatePolicyRequest,
    revision: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    data = request.model_dump(exclude_none=True)
    data.pop("updated_by")
    try:
        if request.conditions is not None:
            data["conditions"] = [
                _convert_condition_request(c).to_dict() for c in request.conditions
            ]
        if request.actions is not None:
            data["actions"] = [_convert_action_request(a).to_dict() for a in request.actions]
    except ValueError as e:
        raise HTTPException(422, "Invalid policy definition") from e
    return _transition(policy_id, revision, "edit", user, request.updated_by, data)


@router.post("/{policy_id}/activate")
async def activate_policy(
    policy_id: str,
    activated_by: str = Query(...),
    revision: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    return _transition(policy_id, revision, "activate", user, activated_by)


@router.post("/{policy_id}/deactivate")
async def deactivate_policy(
    policy_id: str,
    deactivated_by: str = Query(...),
    revision: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    return _transition(policy_id, revision, "deactivate", user, deactivated_by)


@router.delete("/{policy_id}")
async def delete_policy(
    policy_id: str,
    deleted_by: str = Query(...),
    revision: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    return _transition(policy_id, revision, "archive", user, deleted_by)


@router.get("/{policy_id}/history")
async def get_policy_history(policy_id: str, user: dict = Depends(get_current_user)):
    from backend.database.governance_models import GovernanceAuditEvent

    with SessionLocal() as db:
        t, _, _ = _authority(db, user)
        row = db.query(GovernancePolicy).filter_by(id=policy_id, tenant_id=t).first()
        if not row:
            raise HTTPException(404, "Policy not found")
        history = [
            a.event_data
            for a in db.query(GovernanceAuditEvent)
            .filter_by(tenant_id=t, event_type="policy_transition")
            .order_by(GovernanceAuditEvent.timestamp)
            .all()
            if a.event_data.get("policy_id") == policy_id
        ]
        return {"policy_id": policy_id, "history": history}


# Evaluation from an arbitrary client context is not executable permission.
# The actual scoped work proposal calls the existing governance hook.
@router.post("/evaluate")
async def evaluate_policies(
    request: EvaluationContextRequest, user: dict = Depends(get_current_user)
):
    with SessionLocal() as db:
        _authority(db, user)
    raise HTTPException(
        422, "Submit an exact canonical work proposal to obtain a real governance decision"
    )


@router.post("/test")
async def test_policy(
    policy_id: str = Query(...),
    context: EvaluationContextRequest = None,
    user: dict = Depends(get_current_user),
):
    with SessionLocal() as db:
        _authority(db, user)
    raise HTTPException(422, "Policy test requires the disposable TGSE evaluation context")


@router.post("/from-template")
async def create_from_template(
    request: CreateFromTemplateRequest, user: dict = Depends(get_current_user)
):
    with SessionLocal() as db:
        t, p, _ = _authority(db, user, 3)
        template = get_policy_manager().get_template(request.template_id)
        if not template:
            raise HTTPException(404, "Template not found")
        # Translate a static template into an ordinary durable draft.
        native = template.instantiate(
            request.name,
            p,
            description=request.description or template.description,
            applies_to=request.applies_to,
            priority=request.priority,
        )
        req = CreatePolicyRequest(
            name=native.name,
            description=native.description,
            conditions=[PolicyConditionRequest(**c.to_dict()) for c in native.conditions],
            actions=[PolicyActionRequest(**a.to_dict()) for a in native.actions],
            applies_to=native.applies_to,
            priority=native.priority,
            created_by=request.created_by,
        )
        return _create(db, t, p, req)


@router.get("/{policy_id}/enforcement")
async def get_enforcement_history(policy_id: str, user: dict = Depends(get_current_user)):
    from backend.database.governance_models import GovernanceAuditEvent

    with SessionLocal() as db:
        t, _, _ = _authority(db, user)
        if not db.query(GovernancePolicy).filter_by(id=policy_id, tenant_id=t).first():
            raise HTTPException(404, "Policy not found")
        rows = [
            a.event_data
            for a in db.query(GovernanceAuditEvent)
            .filter_by(tenant_id=t, event_type="scoped_execution_decision")
            .all()
            if policy_id in a.event_data.get("matched", [])
        ]
        return {"policy_id": policy_id, "history": rows}


@router.post("/conflicts")
async def detect_policy_conflicts(user: dict = Depends(get_current_user)):
    with SessionLocal() as db:
        _authority(db, user)
    raise HTTPException(
        422, "Use TGSE on durable policy versions; proposals are not execution authority"
    )
