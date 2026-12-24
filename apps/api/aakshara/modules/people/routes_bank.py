"""Salary bank account changes with a second person's approval (V4-12.02.02, D-BANK-01).

HR (or the employee, for their own record) asks for a change with a reason. Someone with people.salary.administer
who did not ask approves it; only then does payroll use the new account. Only the last four digits are stored.
A pending change blocks a second request, so two changes cannot race.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden
from ...core.text import clean_plain
from ..identity.models import User
from .models import BankChangeRequest, Employee
from .routes import HR, get_emp, my_employee

router = APIRouter(prefix="/api/v1/people", tags=["people-bank"])


class BankChangeIn(BaseModel):
    new_last4: str = Field(pattern=r"^\d{4}$")
    bank_name: str = Field(min_length=2, max_length=120)
    reason: str = Field(min_length=5, max_length=500)


class DecideIn(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=500)


def _out(ctx: Ctx, r: BankChangeRequest) -> dict:
    e = ctx.db.get(Employee, r.employee_id)
    by = ctx.db.get(User, r.created_by) if r.created_by else None
    dec = ctx.db.get(User, r.decided_by) if r.decided_by else None
    return {"id": str(r.id), "employee_id": str(r.employee_id), "employee": e.full_name if e else None,
            "employee_no": e.employee_no if e else None, "old_last4": r.old_last4, "new_last4": r.new_last4,
            "bank_name": r.bank_name, "reason": r.reason, "status": r.status, "requested_by": by.full_name if by else None,
            "mine": r.created_by == ctx.user_id, "decided_by": dec.full_name if dec else None,
            "decision_note": r.decision_note, "requested_at": r.created_at.isoformat()}


def _create(ctx: Ctx, e: Employee, body: BankChangeIn) -> dict:
    if ctx.db.scalar(select(BankChangeRequest.id).where(BankChangeRequest.employee_id == e.id,
                                                        BankChangeRequest.status == "pending").with_for_update()):
        raise Conflict("A bank change is already waiting for approval", code="bank_change_pending")
    r = BankChangeRequest(tenant_id=ctx.tenant_id, employee_id=e.id, old_last4=e.bank_account_last4,
                          new_last4=body.new_last4, bank_name=clean_plain(body.bank_name), reason=clean_plain(body.reason),
                          created_by=ctx.user_id)
    ctx.db.add(r)
    ctx.db.flush()
    ctx.audit("people.bank_change_requested", "employee", e.id, after={"new_last4": body.new_last4})
    return _out(ctx, r)


@router.post("/employees/{employee_id}/bank-change", status_code=201)
def request_change(employee_id: uuid.UUID, body: BankChangeIn, ctx: Ctx = access(HR, "people.employee.update")):
    return _create(ctx, get_emp(ctx, employee_id), body)


@router.post("/me/bank-change", status_code=201)
def request_own_change(body: BankChangeIn, ctx: Ctx = access(HR, "people.self.update")):
    return _create(ctx, my_employee(ctx), body)


@router.get("/bank-changes")
def list_changes(status: str | None = None, ctx: Ctx = access(HR, "people.employee.read")):
    q = select(BankChangeRequest)
    if status:
        q = q.where(BankChangeRequest.status == status)
    rows = [r for r in ctx.db.scalars(q.order_by(BankChangeRequest.created_at.desc()).limit(200))]
    p = ctx.principal
    rows = [r for r in rows if not p.campus_ids or (ctx.db.get(Employee, r.employee_id).campus_id in (None, *p.campus_ids))]
    return {"items": [_out(ctx, r) for r in rows], "can_approve": p.has("people.salary.administer")}


@router.post("/bank-changes/{request_id}/decide")
def decide(request_id: uuid.UUID, body: DecideIn, ctx: Ctx = access(HR, "people.salary.administer")):
    r = ctx.db.scalar(select(BankChangeRequest).where(BankChangeRequest.id == request_id).with_for_update())
    if r is None:
        from ...core.errors import NotFound
        raise NotFound("Request not found")
    e = get_emp(ctx, r.employee_id)
    if r.status != "pending":
        raise Conflict("Already decided", code="invalid_state")
    if ctx.user_id in (r.created_by, e.user_id):
        raise Forbidden("Someone who did not ask, and is not the employee, must decide", code="second_person_required")
    r.status = "approved" if body.approve else "rejected"
    r.decided_by, r.decided_at = ctx.user_id, datetime.now(UTC)
    r.decision_note = clean_plain(body.note) if body.note else None
    if body.approve:
        e.bank_account_last4 = r.new_last4
    ctx.audit(f"people.bank_change_{r.status}", "employee", e.id,
              before={"last4": r.old_last4}, after={"last4": e.bank_account_last4}, reason=r.decision_note)
    return _out(ctx, r)
