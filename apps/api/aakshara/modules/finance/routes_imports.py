"""Fee dues import (gap build 2026-12-24).

A spreadsheet of dues (admission_no, fee_head, amount, due_date, description) is validated and staged as a batch.
Nothing reaches the ledger until a different person with finance.invoice.approve posts it; posting raises one
invoice per student (Dr receivable / Cr fee income) through the normal invoice service, numbered from the batch so
a retry never posts twice. A staged batch can be cancelled. Rows outside the stager's student scope are refused.
"""
from __future__ import annotations

import hashlib
import uuid
from collections import defaultdict
from datetime import UTC, datetime

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from aakshara.core.clock import institution_today

from ...core.access import Ctx, access
from ...core.csvimport import parse_date, parse_rupees, read_rows, result
from ...core.errors import Conflict, Forbidden, NotFound
from ...core.scope import student_scope
from ..students.models import Student
from . import service as S
from .models import FeeHead, FeeImportBatch, Invoice

router = APIRouter(prefix="/api/v1/finance", tags=["finance-imports"])
F = "finance.fees"


class FeeCsvIn(BaseModel):
    csv: str = Field(min_length=3, max_length=1_000_000)
    note: str | None = Field(default=None, max_length=500)
    dry_run: bool = True


def _out(b: FeeImportBatch, rows: bool = False) -> dict:
    d = {"id": str(b.id), "number": b.number, "status": b.status, "note": b.note, "row_count": b.row_count,
         "student_count": b.student_count, "total_minor": b.total_minor, "invoice_count": b.invoice_count,
         "staged_by": str(b.created_by) if b.created_by else None, "staged_at": b.created_at.isoformat(),
         "posted_at": b.posted_at.isoformat() if b.posted_at else None}
    if rows:
        d["rows"] = b.rows
    return d


@router.get("/fee-imports/template")
def fee_template(ctx: Ctx = access(F, "finance.invoice.create")):
    heads = [{"code": h.code, "name": h.name} for h in ctx.db.scalars(select(FeeHead).order_by(FeeHead.code))]
    return {"columns": ["admission_no", "fee_head", "amount", "due_date", "description"],
            "required": ["admission_no", "fee_head", "amount"], "fee_heads": heads,
            "example": "admission_no,fee_head,amount,due_date,description\nA-1001,TUITION,12500,2027-01-10,Term 3 tuition"}


@router.post("/fee-imports", status_code=200)
def stage_fee_import(body: FeeCsvIn, ctx: Ctx = access(F, "finance.invoice.create")):
    rows = read_rows(body.csv, {"admission_no", "fee_head", "amount"})
    heads = {h.code.upper(): h for h in ctx.db.scalars(select(FeeHead))}
    adm = {r.get("admission_no", "").strip().upper() for _, r in rows}
    students = {s.admission_no.upper(): s for s in ctx.db.scalars(
        select(Student).where(Student.id.in_(student_scope(ctx)), func.upper(Student.admission_no).in_([a for a in adm if a])))}
    errors, staged = [], []
    today = institution_today()
    for line, r in rows:
        st = students.get(r.get("admission_no", "").strip().upper())
        head = heads.get(r.get("fee_head", "").strip().upper())
        if st is None:
            errors.append({"line": line, "field": "admission_no", "message": f"no student '{r.get('admission_no')}' you can bill"})
        if head is None:
            errors.append({"line": line, "field": "fee_head", "message": f"unknown fee head '{r.get('fee_head')}'"})
        try:
            amount = parse_rupees(r.get("amount", ""))
            if amount <= 0:
                raise ValueError("amount must be more than zero")
        except ValueError as e:
            errors.append({"line": line, "field": "amount", "message": str(e)})
            amount = 0
        due = today
        if r.get("due_date", "").strip():
            try:
                due = parse_date(r["due_date"])
            except ValueError as e:
                errors.append({"line": line, "field": "due_date", "message": str(e)})
        if st is None or head is None or amount <= 0:
            continue
        staged.append({"line": line, "student_id": str(st.id), "admission_no": st.admission_no, "name": st.full_name,
                       "fee_head": head.code, "amount_minor": amount, "due_date": due.isoformat(),
                       "description": (r.get("description") or head.name)[:200]})
    total = sum(x["amount_minor"] for x in staged)
    summary = {"total_minor": total, "students": len({x["student_id"] for x in staged})}
    if body.dry_run or errors:
        return result(len(rows), errors, False, **summary, preview=staged[:50])
    digest = hashlib.sha256(body.csv.encode()).hexdigest()
    dup = ctx.db.scalar(select(FeeImportBatch).where(FeeImportBatch.file_sha256 == digest, FeeImportBatch.status != "cancelled"))
    if dup is not None:
        raise Conflict(f"This file is already in batch {dup.number}", code="fee_import_duplicate", details={"id": str(dup.id)})
    b = FeeImportBatch(tenant_id=ctx.tenant_id, number=S.next_number(ctx.db, "FIMP", "FIMP-", padding=4), rows=staged,
                       row_count=len(staged), student_count=summary["students"], total_minor=total, file_sha256=digest,
                       note=body.note, created_by=ctx.user_id)
    ctx.db.add(b)
    ctx.db.flush()
    ctx.audit("finance.fee_import_staged", "fee_import_batch", b.id, after={"rows": b.row_count, "total_minor": total})
    return result(len(rows), [], True, **summary, batch=_out(b))


def _finance_staff(ctx: Ctx) -> None:
    """Batches hold many students' names and amounts: only people who stage or post them may read them
    (guardians also hold finance.invoice.read, for their own child's invoices)."""
    if not (ctx.principal.has("finance.invoice.create") or ctx.principal.has("finance.invoice.approve")):
        raise Forbidden("Fee import batches are for finance staff", code="forbidden")


@router.get("/fee-imports")
def list_fee_imports(ctx: Ctx = access(F, "finance.invoice.read")):
    _finance_staff(ctx)
    return [_out(b) for b in ctx.db.scalars(select(FeeImportBatch).order_by(FeeImportBatch.created_at.desc()).limit(100))]


@router.get("/fee-imports/{batch_id}")
def get_fee_import(batch_id: uuid.UUID, ctx: Ctx = access(F, "finance.invoice.read")):
    _finance_staff(ctx)
    b = ctx.db.get(FeeImportBatch, batch_id)
    if b is None:
        raise NotFound("Import batch not found")
    return _out(b, rows=True)


@router.post("/fee-imports/{batch_id}/post")
def post_fee_import(batch_id: uuid.UUID, ctx: Ctx = access(F, "finance.invoice.approve")):
    b = ctx.db.scalar(select(FeeImportBatch).where(FeeImportBatch.id == batch_id).with_for_update())
    if b is None:
        raise NotFound("Import batch not found")
    if b.status != "staged":
        raise Conflict(f"This batch is {b.status}", code="fee_import_not_staged")
    if b.created_by == ctx.user_id:
        raise Forbidden("A different person must post this batch", code="second_person_required")
    allowed = set(ctx.db.scalars(select(Student.id).where(Student.id.in_(student_scope(ctx)),
                                                          Student.id.in_([uuid.UUID(x["student_id"]) for x in b.rows]))))
    if len(allowed) < b.student_count:
        raise Forbidden("Some students in this batch are outside your access", code="subject_not_found")
    by_student: dict[str, list[dict]] = defaultdict(list)
    for x in b.rows:
        by_student[x["student_id"]].append(x)
    made = 0
    for k, (sid, lines) in enumerate(sorted(by_student.items()), start=1):
        number = f"{b.number}-{k:04d}"
        if ctx.db.scalar(select(Invoice.id).where(Invoice.number == number)):
            continue  # already posted by an earlier attempt
        st = ctx.db.get(Student, uuid.UUID(sid))
        S.create_invoice(ctx.db, student_id=st.id, number=number, source="import", campus_id=st.campus_id,
                         provenance={"provenance": "fee_import", "batch": b.number},
                         lines=[{"fee_head": x["fee_head"], "description": x["description"], "amount_minor": x["amount_minor"],
                                 "due_date": datetime.fromisoformat(x["due_date"]).date()} for x in lines], actor=ctx.user_id)
        made += 1
    b.status, b.posted_by, b.posted_at, b.invoice_count = "posted", ctx.user_id, datetime.now(UTC), b.invoice_count + made
    ctx.audit("finance.fee_import_posted", "fee_import_batch", b.id, after={"invoices": made, "total_minor": b.total_minor})
    return _out(b)


@router.post("/fee-imports/{batch_id}/cancel")
def cancel_fee_import(batch_id: uuid.UUID, ctx: Ctx = access(F, "finance.invoice.create")):
    b = ctx.db.scalar(select(FeeImportBatch).where(FeeImportBatch.id == batch_id).with_for_update())
    if b is None:
        raise NotFound("Import batch not found")
    if b.status != "staged":
        raise Conflict(f"This batch is {b.status}", code="fee_import_not_staged")
    b.status = "cancelled"
    ctx.audit("finance.fee_import_cancelled", "fee_import_batch", b.id)
    return _out(b)
