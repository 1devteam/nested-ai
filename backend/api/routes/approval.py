"""
Approval workflow API endpoints.

Provides REST API for managing approval requests:
- POST /api/v1/approval/requests - Create approval request
- GET /api/v1/approval/requests - List approval requests
- GET /api/v1/approval/requests/{request_id} - Get approval request
- POST /api/v1/approval/requests/{request_id}/approve - Approve request
- POST /api/v1/approval/requests/{request_id}/reject - Reject request
- DELETE /api/v1/approval/requests/{request_id} - Cancel request
"""

from fastapi import APIRouter, HTTPException, Query, Depends
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any


router = APIRouter(prefix="/api/v1/approval", tags=["approval"])


# Request/Response Models


class CreateApprovalRequest(BaseModel):
    """Request to create approval"""

    agent_id: str = Field(..., description="ID of agent requesting approval")
    agent_type: str = Field(..., description="Type of agent")
    tool_name: str = Field(..., description="Tool requiring approval")
    parameters: Dict[str, Any] = Field(..., description="Tool parameters")
    reason: str = Field(..., description="Reason for requiring approval")
    expires_in_seconds: Optional[int] = Field(None, description="Expiration time in seconds")
    metadata: Optional[Dict[str, Any]] = Field(None, description="Additional metadata")


class ApprovalResponse(BaseModel):
    """Approval request response"""

    id: str
    agent_id: str
    agent_type: str
    tool_name: str
    parameters: Dict[str, Any]
    reason: str
    requested_at: str
    status: str
    approved_by: Optional[str] = None
    approved_at: Optional[str] = None
    approval_note: Optional[str] = None
    expires_at: Optional[str] = None
    metadata: Dict[str, Any]


class ApproveRequest(BaseModel):
    """Request to approve"""

    approved_by: str = Field(..., description="User approving the request")
    note: Optional[str] = Field(None, description="Optional approval note")


class RejectRequest(BaseModel):
    """Request to reject"""

    rejected_by: str = Field(..., description="User rejecting the request")
    note: Optional[str] = Field(None, description="Optional rejection note")


class ApprovalListResponse(BaseModel):
    """List of approval requests"""

    requests: List[ApprovalResponse]
    total: int


# API Endpoints


from backend.api.routes.auth import get_current_user
from backend.core.execution.profile import require_runtime


def approval_owner():
    rt = require_runtime()
    if rt.governance is None:
        raise HTTPException(503, "Native governance unavailable")
    return rt.governance


def approval_action(user, approval_id, action=None, claimed=None, reason=None):
    if claimed is not None and claimed != user["user_id"]:
        raise HTTPException(403, "Approval actor must be authenticated")
    result = approval_owner().scoped_approval(
        user["tenant_id"], user["user_id"], approval_id, action=action, reason=reason
    )
    if result is None:
        raise HTTPException(403, "Approval unavailable or outside authority")
    return result


@router.post("/requests", response_model=ApprovalResponse, status_code=201)
async def create_approval_request(
    request: CreateApprovalRequest, user: dict = Depends(get_current_user)
):
    approval_owner()
    raise HTTPException(
        409, "Approval requests originate from a scoped work proposal, not arbitrary client data"
    )


@router.get("/requests", response_model=ApprovalListResponse)
async def list_approval_requests(
    status: Optional[str] = None,
    agent_id: Optional[str] = None,
    limit: int = Query(100, ge=1, le=1000),
    user: dict = Depends(get_current_user),
):
    rows = approval_owner().scoped_approvals(
        user["tenant_id"], user["user_id"], status, agent_id, limit
    )
    if rows is None:
        raise HTTPException(403, "Approval scope unavailable")
    return {"requests": rows, "total": len(rows)}


@router.get("/requests/{request_id}", response_model=ApprovalResponse)
async def get_approval_request(request_id: str, user: dict = Depends(get_current_user)):
    return approval_action(user, request_id)


@router.post("/requests/{request_id}/approve", response_model=ApprovalResponse)
async def approve_request(
    request_id: str, approve_req: ApproveRequest, user: dict = Depends(get_current_user)
):
    return approval_action(user, request_id, "approve", approve_req.approved_by)


@router.post("/requests/{request_id}/reject", response_model=ApprovalResponse)
async def reject_request(
    request_id: str, reject_req: RejectRequest, user: dict = Depends(get_current_user)
):
    return approval_action(user, request_id, "reject", reject_req.rejected_by, reject_req.note)


@router.delete("/requests/{request_id}", response_model=ApprovalResponse)
async def cancel_request(request_id: str, user: dict = Depends(get_current_user)):
    return approval_action(user, request_id, "revoke")


@router.post("/requests/cleanup")
async def cleanup_expired_requests(user: dict = Depends(get_current_user)):
    approval_owner()
    raise HTTPException(409, "Expiry is enforced on read and consumption; evidence is retained")
