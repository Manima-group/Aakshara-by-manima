"""Budgets and the budget check on purchase requests (V4-12.02.01/.02, D-BUDGET-01).

A budget is an amount for one head in one financial year, with an optional approval limit per request.
Committed spend = estimates of approved or ordered purchase requests against the budget. Approving a request that
would take committed spend above the budget, or that is above the approval limit, is a budget exception: it needs
finance.budget.approve, and the requester can never approve it.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ...core.access import Ctx, access
from ...core.errors import Conflict, NotFound
from ...core.text import clean_plain
from .models import Budget

router = APIRouter(prefix="/api/v1/finance", tags=["finance-budget"])
FB = "finance.budget"


class BudgetIn(BaseModel):
    fiscal_year: str = Field(pattern=r"^\d{4}-\d{2}$")
    head: str = Field(min_length=2, max_length=120)
    amount_minor: int = Field(ge=0, le=10**13)
    approval_limit_minor: int | None = Field(default=None, ge=0, le=10**13)


def committed(db, budget_id: uuid.UUID, exclude: uuid.UUID | None = None) -> int:
    from ..campus.models import PurchaseRequest

    q = select(func.coalesce(func.sum(PurchaseRequest.estimate_minor), 0)).where(
        PurchaseRequest.budget_id == budget_id, PurchaseRequest.status.in_(("approved", "ordered")))
    if exclude:
        q = q.where(PurchaseRequest.id != exclude)
    return int(db.scalar(q))


def budget_out(db, b: Budget) -> dict:
    used = committed(db, b.id)
    return {"id": str(b.id), "fiscal_year": b.fiscal_year, "head": b.head, "amount_minor": b.amount_minor,
            "approval_limit_minor": b.approval_limit_minor, "committed_minor": used,
            "available_minor": b.amount_minor - used, "currency": b.currency}


def check(db, budget_id: uuid.UUID | None, estimate: int, pr_id: uuid.UUID | None = None) -> dict:
    """Returns {'exception': bool, 'why': [...]} for approving a request of `estimate` against the budget."""
    if budget_id is None:
        return {"exception": False, "why": []}
    b = db.get(Budget, budget_id)
    if b is None:
        raise NotFound("Budget not found")
    why = []
    after = committed(db, b.id, exclude=pr_id) + estimate
    if after > b.amount_minor:
        why.append({"code": "over_budget", "budget_minor": b.amount_minor, "committed_after_minor": after})
    if b.approval_limit_minor is not None and estimate > b.approval_limit_minor:
        why.append({"code": "over_approval_limit", "limit_minor": b.approval_limit_minor, "estimate_minor": estimate})
    return {"exception": bool(why), "why": why}


@router.get("/budgets")
def list_budgets(fiscal_year: str | None = None, ctx: Ctx = access(FB, "finance.budget.read")):
    q = select(Budget)
    if fiscal_year:
        q = q.where(Budget.fiscal_year == fiscal_year)
    return {"items": [budget_out(ctx.db, b) for b in ctx.db.scalars(q.order_by(Budget.fiscal_year.desc(), Budget.head))]}


@router.post("/budgets", status_code=201)
def create_budget(body: BudgetIn, ctx: Ctx = access(FB, "finance.budget.administer")):
    if ctx.db.scalar(select(Budget.id).where(Budget.fiscal_year == body.fiscal_year, Budget.head == clean_plain(body.head))):
        raise Conflict("This head already has a budget for the year", code="budget_exists")
    b = Budget(tenant_id=ctx.tenant_id, fiscal_year=body.fiscal_year, head=clean_plain(body.head),
               amount_minor=body.amount_minor, approval_limit_minor=body.approval_limit_minor, created_by=ctx.user_id)
    ctx.db.add(b)
    ctx.db.flush()
    ctx.audit("finance.budget_created", "budget", b.id, after=budget_out(ctx.db, b))
    return budget_out(ctx.db, b)


@router.put("/budgets/{budget_id}")
def update_budget(budget_id: uuid.UUID, body: BudgetIn, ctx: Ctx = access(FB, "finance.budget.administer")):
    b = ctx.db.scalar(select(Budget).where(Budget.id == budget_id).with_for_update())
    if b is None:
        raise NotFound("Budget not found")
    before = budget_out(ctx.db, b)
    if body.amount_minor < before["committed_minor"]:
        raise Conflict("Budget cannot be less than what is already committed", code="below_committed",
                       details={"committed_minor": before["committed_minor"]})
    b.amount_minor, b.approval_limit_minor = body.amount_minor, body.approval_limit_minor
    ctx.audit("finance.budget_changed", "budget", b.id, before=before, after=budget_out(ctx.db, b))
    return budget_out(ctx.db, b)
