"""
Economy API Routes
Handles agent credit management, transactions, and marketplace operations
"""

from fastapi import APIRouter, Depends, Query, HTTPException
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime

from backend.api.routes.auth import get_current_user
from backend.database.models import Agent
from backend.database.session import SessionLocal
from backend.core.execution.profile import require_runtime

router = APIRouter(prefix="/api/v1/economy", tags=["economy"])


class AgentBalance(BaseModel):
    """Agent balance information"""

    agent_id: str
    balance: float
    tenant_id: str
    provenance: str = "host_resource_credit_balance_read_only"


class Transaction(BaseModel):
    """Economy transaction record"""

    transaction_id: str
    agent_id: str
    type: str  # "charge" or "reward"
    amount: float
    resource_type: str
    mission_id: Optional[str] = None
    timestamp: datetime


class EconomyStats(BaseModel):
    """Tenant economy statistics"""

    total_balance: float
    total_transactions: Optional[int] = None
    total_agents: int
    avg_balance_per_agent: float
    total_spent_today: Optional[float] = None
    total_earned_today: Optional[float] = None
    average_cost_per_mission: Optional[float] = None
    most_expensive_agent: Optional[str] = None
    most_profitable_agent: Optional[str] = None
    credit_history_complete: bool = False


def _balances(user):
    require_runtime()
    with SessionLocal() as db:
        return [
            AgentBalance(agent_id=a.id, tenant_id=a.tenant_id, balance=a.credit_balance)
            for a in db.query(Agent).filter_by(tenant_id=user["tenant_id"]).all()
        ]


@router.get("/balance", response_model=List[AgentBalance])
async def get_agent_balances(user: dict = Depends(get_current_user)):
    return _balances(user)


@router.get("/transactions", response_model=List[Transaction])
async def get_transactions(
    agent_id: Optional[str] = None, limit: int = 100, user: dict = Depends(get_current_user)
):
    require_runtime()
    raise HTTPException(
        503, "Durable resource-credit history not reconciled; paper treasury is separate"
    )


@router.post("/top-up")
async def top_up_credits(amount: float = Query(..., gt=0), user: dict = Depends(get_current_user)):
    require_runtime()
    raise HTTPException(409, "No arbitrary credit replenishment; no cash conversion")


@router.get("/stats", response_model=EconomyStats)
async def get_economy_stats(user: dict = Depends(get_current_user)):
    balances = _balances(user)
    total = sum(b.balance for b in balances)
    return EconomyStats(
        total_balance=total,
        total_agents=len(balances),
        avg_balance_per_agent=total / len(balances) if balances else 0,
    )
