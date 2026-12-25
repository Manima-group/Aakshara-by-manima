"""Finance exceptions (V4-12.02.03/05, D-FINEX-01): per-institution approval limits by role, debt write-offs and the
petty cash book. Every exception needs evidence and a different approver whose role limit covers the amount; with no
limit configured only the institution owner can approve. These are ledger records only: no money moves."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, File, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.models import StoredFile
from ...core.scope import get_student
from ...core.text import clean_plain
from ...core.uploads import accept_upload, require_clean
from . import service as S
from .models import ApprovalLimit, InvoiceLine, PettyCashEntry, WriteOff

router = APIRouter(prefix="/api/v1/finance", tags=["finance-exceptions"])
FL = "finance.ledger"
UPLOAD = "finance_evidence_upload"
Action = Literal["write_off", "petty_cash_replenish"]


def _evidence(ctx: Ctx, file_id: uuid.UUID, owner_type: str, owner_id: uuid.UUID) -> StoredFile:
    f = ctx.db.scalar(select(StoredFile).where(StoredFile.id == file_id).with_for_update())
    if f is None or f.purpose != "evidence" or f.owner_type != UPLOAD or f.owner_id != ctx.user_id:
        raise Unprocessable("Evidence file not found", code="evidence_invalid")
    require_clean(f)
    f.owner_type, f.owner_id = owner_type, owner_id
    return f


def _within_limit(ctx: Ctx, action: str, amount: int) -> None:
    if "institution_owner" in ctx.principal.roles:
        return
    limits = ctx.db.scalars(select(ApprovalLimit.max_minor).where(ApprovalLimit.action == action,
                                                                  ApprovalLimit.role.in_(ctx.principal.roles))).all()
    if not limits or amount > max(limits):
        raise Forbidden("This amount is above your approval limit", code="over_approval_limit",
                        details={"limit_minor": max(limits) if limits else 0, "amount_minor": amount})


@router.post("/evidence", status_code=201)
async def upload_evidence(file: UploadFile = File(...), ctx: Ctx = access(FL, "finance.payment.read")):
    data = await file.read()
    f = accept_upload(ctx.db, ctx.tenant_id, purpose="evidence", filename=file.filename, content_type=file.content_type,
                      data=data, owner_type=UPLOAD, owner_id=ctx.user_id)
    require_clean(f)
    return {"file_id": str(f.id), "scan_status": f.scan_status}


# ------------------------------------------------------------------------------------------------ limits
class LimitIn(BaseModel):
    action: Action
    role: str = Field(pattern=r"^[a-z_]{3,40}$")
    max_minor: int = Field(ge=0, le=10**13)
    reason: str = Field(min_length=5, max_length=500)


@router.get("/approval-limits")
def limits(ctx: Ctx = access(FL, "finance.limit.read")):
    return [{"action": x.action, "role": x.role, "max_minor": x.max_minor}
            for x in ctx.db.scalars(select(ApprovalLimit).order_by(ApprovalLimit.action, ApprovalLimit.role))]


@router.put("/approval-limits")
def set_limit(body: LimitIn, ctx: Ctx = access(FL, "finance.limit.administer")):
    if "institution_owner" not in ctx.principal.roles:
        raise Forbidden("Only the institution owner sets approval limits", code="owner_only")
    from ...registry.permissions import TENANT_ROLES

    if body.role not in TENANT_ROLES:
        raise Unprocessable("Unknown role", code="invalid_role")
    x = ctx.db.scalar(select(ApprovalLimit).where(ApprovalLimit.action == body.action, ApprovalLimit.role == body.role))
    before = x.max_minor if x else None
    if x is None:
        x = ApprovalLimit(tenant_id=ctx.tenant_id, action=body.action, role=body.role, max_minor=body.max_minor)
        ctx.db.add(x)
    x.max_minor = body.max_minor
    ctx.db.flush()
    ctx.audit("finance.approval_limit", "finance_approval_limit", x.id, before={"max_minor": before},
              after={"action": body.action, "role": body.role, "max_minor": body.max_minor}, reason=body.reason)
    return {"action": x.action, "role": x.role, "max_minor": x.max_minor}


# ------------------------------------------------------------------------------------------------ write-offs
class WriteOffIn(BaseModel):
    invoice_line_id: uuid.UUID
    amount_minor: int = Field(gt=0)
    reason: str = Field(min_length=10, max_length=1000)
    evidence_file_id: uuid.UUID


class DecideIn(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=500)


def _wo_out(w: WriteOff) -> dict:
    return {"id": str(w.id), "student_id": str(w.student_id), "invoice_line_id": str(w.invoice_line_id),
            "amount_minor": w.amount_minor, "reason": w.reason, "status": w.status,
            "requested_by": str(w.created_by) if w.created_by else None,
            "decided_by": str(w.decided_by) if w.decided_by else None,
            "journal_id": str(w.journal_id) if w.journal_id else None}


@router.post("/write-offs", status_code=201)
def request_write_off(body: WriteOffIn, ctx: Ctx = access(FL, "finance.writeoff.request")):
    ln = ctx.db.get(InvoiceLine, body.invoice_line_id)
    if ln is None:
        raise NotFound("Invoice line not found")
    get_student(ctx, ln.student_id)
    if ln.status != "open" or body.amount_minor > ln.collectible_minor:
        raise Unprocessable("Write-off is more than the amount due", code="over_due")
    if ctx.db.scalar(select(WriteOff.id).where(WriteOff.invoice_line_id == ln.id, WriteOff.status == "pending")):
        raise Conflict("A write-off for this line is already waiting", code="writeoff_pending")
    w = WriteOff(tenant_id=ctx.tenant_id, student_id=ln.student_id, invoice_line_id=ln.id, amount_minor=body.amount_minor,
                 reason=clean_plain(body.reason), evidence_file_id=body.evidence_file_id, created_by=ctx.user_id)
    ctx.db.add(w)
    ctx.db.flush()
    _evidence(ctx, body.evidence_file_id, "fee_write_off", w.id)
    ctx.audit("finance.write_off_requested", "fee_write_off", w.id, after=_wo_out(w), reason=body.reason)
    return _wo_out(w)


@router.get("/write-offs")
def list_write_offs(status: str | None = None, ctx: Ctx = access(FL, "finance.writeoff.read")):
    q = select(WriteOff).order_by(WriteOff.created_at.desc()).limit(300)
    if status:
        q = q.where(WriteOff.status == status)
    return [_wo_out(w) for w in ctx.db.scalars(q)]


@router.post("/write-offs/{wid}/decide")
def decide_write_off(wid: uuid.UUID, body: DecideIn, ctx: Ctx = access(FL, "finance.writeoff.approve")):
    w = ctx.db.scalar(select(WriteOff).where(WriteOff.id == wid).with_for_update())
    if w is None:
        raise NotFound("Write-off not found")
    if w.created_by == ctx.user_id:
        raise Forbidden("A different person must approve the write-off", code="separation_of_duties")
    if w.status != "pending":
        raise Conflict("Already decided", code="invalid_state")
    if body.approve:
        _within_limit(ctx, "write_off", w.amount_minor)
        ln = ctx.db.scalar(select(InvoiceLine).where(InvoiceLine.id == w.invoice_line_id).with_for_update())
        if w.amount_minor > ln.collectible_minor:
            raise Conflict("The amount due has changed since the request", code="stale_request")
        S.ensure_chart(ctx.db, ctx.tenant_id)
        j = S.post_journal(ctx.db, ref=f"writeoff:{w.id}", lines=[("5500", w.amount_minor, 0, w.student_id),
                                                                  ("1200", 0, w.amount_minor, w.student_id)],
                           memo=f"Debt written off: {w.reason[:200]}", source_type="write_off", source_id=w.id)
        ln.concession_minor += w.amount_minor  # reductions of the line: concessions and approved write-offs
        S.refresh_invoice_status(ctx.db, {ln.invoice_id})
        w.journal_id = j.id
    w.status, w.decided_by, w.decided_at = ("approved" if body.approve else "rejected"), ctx.user_id, datetime.now(UTC)
    ctx.audit(f"finance.write_off_{w.status}", "fee_write_off", w.id, after=_wo_out(w), reason=body.note)
    return _wo_out(w)


# ------------------------------------------------------------------------------------------------ petty cash
class ExpenseIn(BaseModel):
    amount_minor: int = Field(gt=0, le=10**9)
    description: str = Field(min_length=5, max_length=500)
    evidence_file_id: uuid.UUID


class ReplenishIn(BaseModel):
    amount_minor: int = Field(gt=0, le=10**10)
    counted_minor: int = Field(ge=0, le=10**10)
    description: str = Field(min_length=5, max_length=500)


def _book_balance(ctx: Ctx) -> int:
    def total(kind, status):
        return ctx.db.scalar(select(func.coalesce(func.sum(PettyCashEntry.amount_minor), 0)).where(
            PettyCashEntry.kind == kind, PettyCashEntry.status == status)) or 0
    shortage = ctx.db.scalar(select(func.coalesce(func.sum(PettyCashEntry.variance_minor), 0)).where(
        PettyCashEntry.kind == "replenish", PettyCashEntry.status == "approved")) or 0
    return total("replenish", "approved") - total("expense", "posted") - shortage


def _pc_out(e: PettyCashEntry) -> dict:
    return {"id": str(e.id), "kind": e.kind, "amount_minor": e.amount_minor, "description": e.description,
            "counted_minor": e.counted_minor, "variance_minor": e.variance_minor, "status": e.status,
            "requested_by": str(e.created_by) if e.created_by else None, "at": e.created_at.isoformat()}


@router.get("/petty-cash")
def petty_cash(ctx: Ctx = access(FL, "finance.pettycash.read")):
    rows = ctx.db.scalars(select(PettyCashEntry).order_by(PettyCashEntry.created_at.desc()).limit(300))
    return {"book_balance_minor": _book_balance(ctx), "entries": [_pc_out(e) for e in rows]}


@router.post("/petty-cash/expenses", status_code=201)
def petty_expense(body: ExpenseIn, ctx: Ctx = access(FL, "finance.pettycash.operate")):
    if body.amount_minor > _book_balance(ctx):
        raise Unprocessable("Not enough petty cash in the book", code="insufficient_petty_cash")
    e = PettyCashEntry(tenant_id=ctx.tenant_id, kind="expense", amount_minor=body.amount_minor,
                       description=clean_plain(body.description), evidence_file_id=body.evidence_file_id,
                       status="posted", created_by=ctx.user_id)
    ctx.db.add(e)
    ctx.db.flush()
    _evidence(ctx, body.evidence_file_id, "petty_cash_entry", e.id)
    S.ensure_chart(ctx.db, ctx.tenant_id)
    e.journal_id = S.post_journal(ctx.db, ref=f"petty:{e.id}", lines=[("5400", e.amount_minor, 0), ("1150", 0, e.amount_minor)],
                                  memo=f"Petty cash: {e.description[:200]}", source_type="petty_cash", source_id=e.id).id
    ctx.audit("finance.petty_expense", "petty_cash_entry", e.id, after=_pc_out(e))
    return _pc_out(e)


@router.post("/petty-cash/replenish", status_code=201)
def petty_replenish(body: ReplenishIn, ctx: Ctx = access(FL, "finance.pettycash.operate")):
    if ctx.db.scalar(select(PettyCashEntry.id).where(PettyCashEntry.kind == "replenish", PettyCashEntry.status == "pending")):
        raise Conflict("A replenishment is already waiting", code="replenish_pending")
    variance = _book_balance(ctx) - body.counted_minor
    if variance < 0:
        raise Unprocessable("Counted cash is more than the book shows; record the missing entry first",
                            code="count_above_book")
    if variance and len(body.description.strip()) < 15:
        raise Unprocessable("Explain the difference between the book and the count", code="variance_reason_required")
    e = PettyCashEntry(tenant_id=ctx.tenant_id, kind="replenish", amount_minor=body.amount_minor,
                       description=clean_plain(body.description), counted_minor=body.counted_minor,
                       variance_minor=variance, status="pending", created_by=ctx.user_id)
    ctx.db.add(e)
    ctx.db.flush()
    ctx.audit("finance.petty_replenish_requested", "petty_cash_entry", e.id, after=_pc_out(e))
    return _pc_out(e)


@router.post("/petty-cash/{eid}/decide")
def petty_decide(eid: uuid.UUID, body: DecideIn, ctx: Ctx = access(FL, "finance.pettycash.approve")):
    e = ctx.db.scalar(select(PettyCashEntry).where(PettyCashEntry.id == eid).with_for_update())
    if e is None or e.kind != "replenish":
        raise NotFound("Replenishment not found")
    if e.created_by == ctx.user_id:
        raise Forbidden("A different person must approve the replenishment", code="separation_of_duties")
    if e.status != "pending":
        raise Conflict("Already decided", code="invalid_state")
    if body.approve:
        _within_limit(ctx, "petty_cash_replenish", e.amount_minor)
        S.ensure_chart(ctx.db, ctx.tenant_id)
        lines = [("1150", e.amount_minor, 0), ("1110", 0, e.amount_minor)]
        if e.variance_minor:
            lines += [("5410", e.variance_minor, 0), ("1150", 0, e.variance_minor)]
        e.journal_id = S.post_journal(ctx.db, ref=f"petty:{e.id}", lines=lines, memo=f"Petty cash top-up: {e.description[:200]}",
                                      source_type="petty_cash", source_id=e.id).id
    e.status, e.decided_by = ("approved" if body.approve else "rejected"), ctx.user_id
    ctx.audit(f"finance.petty_replenish_{e.status}", "petty_cash_entry", e.id, after=_pc_out(e), reason=body.note)
    return {**_pc_out(e), "book_balance_minor": _book_balance(ctx)}
