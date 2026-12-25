"""Finance API: fees, invoices, collections, refunds, reconciliation, ledger, Flex, Credit (V4-11..V4-14).

Amounts are integer minor units. The server derives every payable amount (SEC-03). Disabled-but-history-protected
features keep history/refund/reconciliation routes (history=True) while new orders are denied (T-02).
"""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import case, func, or_, select

from aakshara.core.clock import institution_today

from ...core import idempotency as idem
from ...core.access import Ctx, access
from ...core.errors import Conflict, NotFound, ProviderUnavailable, Unprocessable
from ...core.scope import get_student, guardian_can_pay, student_scope
from ...core.text import clean_plain
from ...security import ratelimit
from ..students.models import Student
from . import ops
from . import service as S
from .models import (
    Allocation,
    BankStatementLine,
    CashierShift,
    Chargeback,
    Concession,
    CreditApplication,
    Disbursement,
    FeeHead,
    FeeQuotation,
    FeeTemplate,
    FeeTemplateVersion,
    FiscalPeriod,
    InstallmentPlan,
    Invoice,
    InvoiceLine,
    Journal,
    JournalLine,
    LedgerAccount,
    Mandate,
    ManualJournalRequest,
    Payment,
    PaymentOrder,
    Refund,
)
from .providers import get_provider

router = APIRouter(prefix="/api/v1/finance", tags=["finance"])

Minor = Field(gt=0, le=10_000_000_000)


def _uuid(v) -> uuid.UUID:
    try:
        return uuid.UUID(str(v))
    except ValueError as exc:
        raise NotFound("Not found") from exc


def _get(ctx: Ctx, model, id_):
    obj = ctx.db.get(model, _uuid(id_))
    if obj is None:
        raise NotFound("Not found")
    return obj


def _scoped_student(ctx: Ctx, student_id) -> Student:
    return get_student(ctx, _uuid(student_id))


def _snap(o, *fields) -> dict:
    return {f: (str(getattr(o, f)) if isinstance(getattr(o, f), (uuid.UUID, date, datetime)) else getattr(o, f)) for f in fields}


# ============================================================================== fee configuration
class FeeHeadIn(BaseModel):
    code: str = Field(pattern=r"^[A-Z0-9_]{2,30}$")
    name: str = Field(min_length=2, max_length=120)
    category: str = Field(default="other", max_length=30)
    income_account: str = Field(default="4150", pattern=r"^[0-9]{4}$")
    refundable: bool = False
    priority: int = Field(default=100, ge=0, le=1000)


@router.get("/fee-heads")
def list_fee_heads(ctx: Ctx = access("finance.fees", "finance.fee.read", history=True)):
    return [_snap(h, "id", "code", "name", "category", "income_account", "refundable", "priority")
            for h in ctx.db.scalars(select(FeeHead).order_by(FeeHead.priority, FeeHead.code))]


@router.post("/fee-heads", status_code=201)
def create_fee_head(body: FeeHeadIn, ctx: Ctx = access("finance.fees", "finance.fee.administer")):
    if ctx.db.scalar(select(FeeHead.id).where(FeeHead.code == body.code)):
        raise Conflict("Fee head code already exists", code="duplicate")
    h = FeeHead(tenant_id=ctx.tenant_id, **{**body.model_dump(), "name": clean_plain(body.name)})
    ctx.db.add(h)
    ctx.db.flush()
    ctx.audit("finance.fee_head_created", "fee_head", h.id, after=body.model_dump())
    return {"id": str(h.id), "code": h.code}


class FeeLineIn(BaseModel):
    fee_head: str = Field(max_length=30)
    amount_minor: int = Minor
    description: str | None = Field(default=None, max_length=200)
    due_date: date | None = None


class FeeTemplateIn(BaseModel):
    code: str = Field(pattern=r"^[A-Z0-9_\-]{2,40}$")
    name: str = Field(min_length=2, max_length=200)
    academic_year_id: uuid.UUID
    grade_id: uuid.UUID | None = None
    program_id: uuid.UUID | None = None
    campus_id: uuid.UUID | None = None
    lines: list[FeeLineIn] = Field(min_length=1, max_length=50)


def _lines_json(lines: list[FeeLineIn]) -> list[dict]:
    return [{"fee_head": ln.fee_head, "amount_minor": ln.amount_minor,
             "description": clean_plain(ln.description) if ln.description else None,
             "due_date": ln.due_date.isoformat() if ln.due_date else None} for ln in lines]


def _version_out(v: FeeTemplateVersion) -> dict:
    return {"id": str(v.id), "template_id": str(v.template_id), "version_no": v.version_no, "status": v.status,
            "currency": v.currency, "lines": v.lines, "total_minor": sum(int(ln["amount_minor"]) for ln in v.lines),
            "published_at": v.published_at.isoformat() if v.published_at else None}


@router.get("/fee-templates")
def list_fee_templates(ctx: Ctx = access("finance.fees", "finance.fee.read", history=True)):
    out = []
    for t in ctx.db.scalars(select(FeeTemplate).order_by(FeeTemplate.code)):
        vs = ctx.db.scalars(select(FeeTemplateVersion).where(FeeTemplateVersion.template_id == t.id)
                            .order_by(FeeTemplateVersion.version_no)).all()
        out.append({"id": str(t.id), "code": t.code, "name": t.name, "academic_year_id": str(t.academic_year_id),
                    "versions": [_version_out(v) for v in vs]})
    return out


@router.post("/fee-templates", status_code=201)
def create_fee_template(body: FeeTemplateIn, ctx: Ctx = access("finance.fees", "finance.fee.administer")):
    t = FeeTemplate(tenant_id=ctx.tenant_id, code=body.code, name=clean_plain(body.name),
                    academic_year_id=body.academic_year_id, grade_id=body.grade_id, program_id=body.program_id,
                    campus_id=body.campus_id)
    ctx.db.add(t)
    ctx.db.flush()
    v = FeeTemplateVersion(tenant_id=ctx.tenant_id, template_id=t.id, version_no=1, lines=_lines_json(body.lines))
    ctx.db.add(v)
    ctx.db.flush()
    ctx.audit("finance.fee_template_created", "fee_template", t.id, after={"code": t.code})
    return {"id": str(t.id), "version": _version_out(v)}


class VersionIn(BaseModel):
    lines: list[FeeLineIn] = Field(min_length=1, max_length=50)


@router.post("/fee-templates/{template_id}/versions", status_code=201)
def new_fee_version(template_id: str, body: VersionIn, ctx: Ctx = access("finance.fees", "finance.fee.administer")):
    t = _get(ctx, FeeTemplate, template_id)
    n = (ctx.db.scalar(select(FeeTemplateVersion.version_no).where(FeeTemplateVersion.template_id == t.id)
                       .order_by(FeeTemplateVersion.version_no.desc())) or 0) + 1
    v = FeeTemplateVersion(tenant_id=ctx.tenant_id, template_id=t.id, version_no=n, lines=_lines_json(body.lines))
    ctx.db.add(v)
    ctx.db.flush()
    return _version_out(v)


@router.post("/fee-template-versions/{version_id}/publish")
def publish_fee_version(version_id: str, ctx: Ctx = access("finance.fees", "finance.fee.administer")):
    v = _get(ctx, FeeTemplateVersion, version_id)
    ops.publish_fee_version(ctx.db, v)
    ctx.audit("finance.fee_version_published", "fee_template_version", v.id, after={"version_no": v.version_no})
    return _version_out(v)


class AssessIn(BaseModel):
    student_ids: list[uuid.UUID] | None = Field(default=None, max_length=5000)


def _assess_targets(ctx: Ctx, v: FeeTemplateVersion, student_ids: list[uuid.UUID] | None) -> list[uuid.UUID]:
    """Active students in scope; without an explicit list, only those enrolled in the template's year and its
    grade/programme/campus (a Class 8 fee plan never invoices Class 7)."""
    from ..academics.models import Enrollment, Section
    tpl = ctx.db.get(FeeTemplate, v.template_id)
    stmt = select(Student.id).where(Student.id.in_(student_scope(ctx)), Student.status == "active")
    if student_ids:
        return list(ctx.db.scalars(stmt.where(Student.id.in_(student_ids))))
    secs = select(Section.id).where(Section.academic_year_id == tpl.academic_year_id)
    if tpl.grade_id:
        secs = secs.where(Section.grade_id == tpl.grade_id)
    if tpl.program_id:
        secs = secs.where(Section.program_id == tpl.program_id)
    if tpl.campus_id:
        secs = secs.where(Section.campus_id == tpl.campus_id)
    enrolled = select(Enrollment.student_id).where(Enrollment.section_id.in_(secs), Enrollment.status == "active")
    return list(ctx.db.scalars(stmt.where(Student.id.in_(enrolled))))


@router.get("/fee-template-versions/{version_id}/assess-preview")
def assess_preview(version_id: str, ctx: Ctx = access("finance.fees", "finance.invoice.create")):
    v = _get(ctx, FeeTemplateVersion, version_id)
    targets = _assess_targets(ctx, v, None)
    done = set(ctx.db.scalars(select(Invoice.student_id).where(Invoice.template_version_id == v.id,
                                                               Invoice.source == "assessment")))
    return {"students": len(targets), "already_invoiced": len(set(targets) & done),
            "to_invoice": len(set(targets) - done), "total_per_student_minor": _version_out(v)["total_minor"]}


@router.post("/fee-template-versions/{version_id}/assess")
def assess(version_id: str, body: AssessIn, ctx: Ctx = access("finance.fees", "finance.invoice.create",
                                                                rate=ratelimit.EXPENSIVE_TENANT)):
    v = _get(ctx, FeeTemplateVersion, version_id)
    res = ops.assess(ctx.db, v, _assess_targets(ctx, v, body.student_ids), ctx.user_id)
    ctx.audit("finance.assessment_run", "fee_template_version", v.id, after={"created": res["created"]})
    return res


class QuotationIn(BaseModel):
    template_version_id: uuid.UUID
    applicant_ref: str = Field(min_length=2, max_length=120)
    valid_days: int = Field(default=15, ge=1, le=90)


def _quote_out(q: FeeQuotation) -> dict:
    return {"id": str(q.id), "number": q.number, "applicant_ref": q.applicant_ref, "total_minor": q.total_minor,
            "currency": q.currency, "lines": q.lines, "expires_at": q.expires_at.isoformat(),
            "accepted": q.accepted_at is not None}


@router.post("/quotations", status_code=201)
def create_quotation(body: QuotationIn, ctx: Ctx = access("finance.fees", "finance.invoice.create")):
    v = _get(ctx, FeeTemplateVersion, body.template_version_id)
    return _quote_out(ops.create_quotation(ctx.db, v, clean_plain(body.applicant_ref), body.valid_days, ctx.user_id))


@router.post("/quotations/{quotation_id}/accept")
def accept_quotation(quotation_id: str, ctx: Ctx = access("finance.fees", "finance.invoice.create")):
    q = _get(ctx, FeeQuotation, quotation_id)
    inv = ops.accept_quotation(ctx.db, q, ctx.user_id)
    ctx.audit("finance.quotation_accepted", "fee_quotation", q.id, after={"invoice": inv.number})
    return ops.invoice_out(ctx.db, inv)


# ============================================================================== invoices
@router.get("/invoices")
def list_invoices(student_id: uuid.UUID | None = None, status: str | None = Query(default=None, max_length=20),
                  limit: int = Query(default=100, ge=1, le=500),
                  ctx: Ctx = access("finance.fees", "finance.invoice.read", history=True)):
    stmt = select(Invoice).where(Invoice.student_id.in_(student_scope(ctx)))
    if student_id:
        stmt = stmt.where(Invoice.student_id == student_id)
    if status:
        stmt = stmt.where(Invoice.status == status)
    rows = ctx.db.scalars(stmt.order_by(Invoice.created_at.desc(), Invoice.id).limit(limit)).all()
    ids = [i.id for i in rows]
    # One aggregate query for list totals (authoritative line amounts; no N+1) and one for display names.
    totals = {r.invoice_id: r for r in ctx.db.execute(
        select(InvoiceLine.invoice_id, func.sum(InvoiceLine.amount_minor).label("total"),
               func.sum(InvoiceLine.paid_minor).label("paid"),  # net of refunds (amount = paid+refunded+concession+due)
               func.sum(case((InvoiceLine.status == "cancelled", 0),
                             else_=InvoiceLine.amount_minor - InvoiceLine.concession_minor - InvoiceLine.paid_minor
                             - InvoiceLine.refunded_minor)).label("due"))
        .where(InvoiceLine.invoice_id.in_(ids)).group_by(InvoiceLine.invoice_id))} if ids else {}
    sids = {i.student_id for i in rows if i.student_id}
    names = {s.id: (f"{s.first_name} {s.last_name or ''}".strip(), s.admission_no) for s in ctx.db.scalars(
        select(Student).where(Student.id.in_(sids)))} if sids else {}
    out = []
    for i in rows:
        t = totals.get(i.id)
        nm = names.get(i.student_id, (None, None))
        out.append({**ops.invoice_out(ctx.db, i, lines=False), "total_minor": int(t.total or 0) if t else 0,
                    "paid_minor": int(t.paid or 0) if t else 0, "due_minor": int(t.due or 0) if t else 0,
                    "student_name": nm[0], "admission_no": nm[1]})
    return {"items": out}


@router.get("/dues")
def dues(overdue_only: bool = False, ctx: Ctx = access("finance.fees", "finance.invoice.read", history=True)):
    """Who owes what: one row per student with an open balance, largest first."""
    today = institution_today()
    open_amt = InvoiceLine.amount_minor - InvoiceLine.concession_minor - InvoiceLine.paid_minor - InvoiceLine.refunded_minor
    q = (select(InvoiceLine.student_id, func.sum(open_amt).label("due"),
                func.sum(case((InvoiceLine.due_date < today, open_amt), else_=0)).label("overdue"),
                func.min(case((open_amt > 0, InvoiceLine.due_date), else_=None)).label("oldest"))
         .where(InvoiceLine.student_id.in_(student_scope(ctx)), InvoiceLine.status != "cancelled")
         .group_by(InvoiceLine.student_id).having(func.sum(open_amt) > 0))
    rows = ctx.db.execute(q).all()
    if overdue_only:
        rows = [r for r in rows if r.overdue > 0]
    sts = {s.id: s for s in ctx.db.scalars(select(Student).where(Student.id.in_([r.student_id for r in rows])))}
    out = [{"student_id": str(r.student_id), "student_name": sts[r.student_id].full_name if r.student_id in sts else None,
            "admission_no": sts[r.student_id].admission_no if r.student_id in sts else None,
            "due_minor": int(r.due), "overdue_minor": int(r.overdue or 0),
            "oldest_due_date": r.oldest.isoformat() if r.oldest else None,
            "days_overdue": (today - r.oldest).days if r.oldest and r.oldest < today else 0} for r in rows]
    out.sort(key=lambda x: (-x["overdue_minor"], -x["due_minor"]))
    return {"as_of": today.isoformat(), "students": len(out), "total_due_minor": sum(x["due_minor"] for x in out),
            "total_overdue_minor": sum(x["overdue_minor"] for x in out), "items": out[:500]}


@router.get("/concessions")
def list_concessions(status: str | None = "requested", ctx: Ctx = access("finance.fees", "finance.invoice.read")):
    q = (select(Concession, InvoiceLine, Student).join(InvoiceLine, InvoiceLine.id == Concession.invoice_line_id)
         .join(Student, Student.id == InvoiceLine.student_id).where(InvoiceLine.student_id.in_(student_scope(ctx))))
    if status:
        q = q.where(Concession.status == status)
    return [{**_concession_out(c), "student_id": str(st.id), "student_name": st.full_name, "admission_no": st.admission_no,
             "fee_head": ln.fee_head, "line_amount_minor": ln.amount_minor,
             "requested_by_me": c.created_by == ctx.user_id}
            for c, ln, st in ctx.db.execute(q.order_by(Concession.created_at.desc()).limit(200))]


@router.get("/invoices/{invoice_id}")
def get_invoice(invoice_id: str, ctx: Ctx = access("finance.fees", "finance.invoice.read", history=True)):
    inv = ctx.db.scalar(select(Invoice).where(Invoice.id == _uuid(invoice_id), Invoice.student_id.in_(student_scope(ctx))))
    if inv is None:
        raise NotFound("Invoice not found")
    return ops.invoice_out(ctx.db, inv)


class InvoiceIn(BaseModel):
    student_id: uuid.UUID
    lines: list[FeeLineIn] = Field(min_length=1, max_length=50)


@router.post("/invoices", status_code=201)
def create_invoice(body: InvoiceIn, ctx: Ctx = access("finance.fees", "finance.invoice.create")):
    st = _scoped_student(ctx, body.student_id)
    lines = [{"fee_head": ln.fee_head, "amount_minor": ln.amount_minor,
              "description": clean_plain(ln.description) if ln.description else None,
              "due_date": ln.due_date or institution_today()} for ln in body.lines]
    for ln in lines:
        if not ctx.db.scalar(select(FeeHead.id).where(FeeHead.code == ln["fee_head"])):
            raise Unprocessable("Unknown fee head", code="fee_head_unknown", details=ln["fee_head"])
    inv = S.create_invoice(ctx.db, student_id=st.id, lines=lines, source="manual", campus_id=st.campus_id, actor=ctx.user_id)
    ctx.audit("finance.invoice_created", "invoice", inv.id, after={"number": inv.number})
    return ops.invoice_out(ctx.db, inv)


@router.post("/students/{student_id}/apply-advance")
def apply_advance(student_id: str, ctx: Ctx = access("finance.fees", "finance.invoice.approve")):
    """Use the student's advance (money paid beyond what was due) on their open dues. Explicit staff action."""
    st = _scoped_student(ctx, student_id)
    out = ops.apply_advance(ctx.db, st.id, ctx.user_id)
    ctx.audit("finance.advance_applied", "student", st.id, after={"applied_minor": out["applied_minor"],
                                                                  "payments": len(out["payments"])})
    return out


@router.get("/students/{student_id}/balance")
def student_balance(student_id: str, ctx: Ctx = access("finance.fees", "finance.invoice.read", history=True)):
    st = _scoped_student(ctx, student_id)
    return S.student_balance(ctx.db, st.id)


class ConcessionIn(BaseModel):
    invoice_line_id: uuid.UUID
    kind: str = Field(pattern=r"^(scholarship|sibling|staff|merit|waiver|other)$")
    amount_minor: int = Minor
    reason: str = Field(min_length=3, max_length=500)


def _concession_out(c: Concession) -> dict:
    return _snap(c, "id", "invoice_line_id", "kind", "amount_minor", "status", "reason", "created_by", "decided_by")


@router.post("/concessions", status_code=201)
def request_concession(body: ConcessionIn, ctx: Ctx = access("finance.fees", "finance.invoice.adjust")):
    ln = ctx.db.get(InvoiceLine, body.invoice_line_id)
    if ln is None or ln.student_id is None:
        raise NotFound("Invoice line not found")
    _scoped_student(ctx, ln.student_id)
    c = ops.request_concession(ctx.db, invoice_line_id=ln.id, kind=body.kind, amount_minor=body.amount_minor,
                               reason=clean_plain(body.reason), actor=ctx.user_id)
    ctx.audit("finance.concession_requested", "concession", c.id, after={"amount_minor": c.amount_minor})
    return _concession_out(c)


class DecideIn(BaseModel):
    approve: bool


@router.post("/concessions/{concession_id}/decide")
def decide_concession(concession_id: str, body: DecideIn, ctx: Ctx = access("finance.fees", "finance.invoice.approve")):
    c = _get(ctx, Concession, concession_id)
    ops.decide_concession(ctx.db, c, approve=body.approve, actor=ctx.user_id)
    ctx.audit("finance.concession_decided", "concession", c.id, after={"status": c.status})
    return _concession_out(c)


class LateFeeIn(BaseModel):
    as_of: date
    flat_minor: int = Field(gt=0, le=10_000_000)
    grace_days: int = Field(default=7, ge=0, le=180)


@router.post("/late-fees/apply")
def apply_late_fees(body: LateFeeIn, ctx: Ctx = access("finance.fees", "finance.invoice.create",
                                                        rate=ratelimit.EXPENSIVE_TENANT)):
    res = ops.apply_late_fees(ctx.db, as_of=body.as_of, flat_minor=body.flat_minor, grace_days=body.grace_days,
                              actor=ctx.user_id)
    ctx.audit("finance.late_fees_applied", "invoice", None, after={"count": len(res["created"])})
    return res


# ============================================================================== guardian / self-service
@router.get("/guardian/fee-summary")
def guardian_fee_summary(ctx: Ctx = access("finance.fees", "finance.invoice.read", history=True)):
    """The family's fee view (V4-11.02.06): dues, disputes, and any flexible payment schedule they are on."""
    out = []
    flex = ctx.feature("finance.flex")
    show_plans = bool(flex and flex.enabled)
    for st in ctx.db.scalars(select(Student).where(Student.id.in_(student_scope(ctx))).order_by(Student.admission_no)):
        lines = S.open_lines(ctx.db, st.id, "INR", lock=False)
        lines += [ln for ln in ctx.db.scalars(select(InvoiceLine).where(  # disputed lines are left out of payment
            InvoiceLine.student_id == st.id, InvoiceLine.status == "open", InvoiceLine.disputed.is_(True))
            .order_by(InvoiceLine.due_date)) if ln.collectible_minor > 0]
        plans = [] if not show_plans else [
            ops.plan_out(ctx.db, p) for p in ctx.db.scalars(select(InstallmentPlan).where(
                InstallmentPlan.student_id == st.id, InstallmentPlan.status.in_(("active", "paused")))
                .order_by(InstallmentPlan.created_at))]
        out.append({"student_id": str(st.id), "name": st.full_name, "admission_no": st.admission_no,
                    "balance": S.student_balance(ctx.db, st.id), "can_pay": guardian_can_pay(ctx, st.id),
                    "open_lines": [{"id": str(ln.id), "fee_head": ln.fee_head, "description": ln.description,
                                    "collectible_minor": ln.collectible_minor, "disputed": ln.disputed,
                                    "due_date": ln.due_date.isoformat() if ln.due_date else None} for ln in lines],
                    "plans": plans})
    return {"students": out}


# ============================================================================== online orders (Aakshara Pay)
class OrderIn(BaseModel):
    student_id: uuid.UUID
    invoice_line_ids: list[uuid.UUID] | None = Field(default=None, max_length=50)
    installment_id: uuid.UUID | None = None
    channel: str = Field(default="link", pattern=r"^(link|qr)$")
    # deliberately no amount field: the server derives the payable amount (SEC-03)


@router.post("/orders", status_code=201)
def create_order(body: OrderIn, ctx: Ctx = access("finance.pay", "finance.order.create", live_provider=True)):
    key = idem.key_from(ctx, required=True)
    payload = body.model_dump(mode="json")
    prior = idem.lookup(ctx, "finance.order", key, payload)
    if prior is not None:
        return prior
    st = _scoped_student(ctx, body.student_id)
    if "guardian" in ctx.principal.roles and not guardian_can_pay(ctx, st.id) and not ctx.principal.has_role(
            "accountant", "cashier", "institution_owner", "principal"):
        raise NotFound("Student not found")
    if body.channel == "qr":
        ctx.require_feature("finance.qr", live_provider=True)
    if body.installment_id:
        ctx.require_feature("finance.flex")
    order = ops.create_order(ctx.db, student_id=st.id, invoice_line_ids=body.invoice_line_ids, channel=body.channel,
                             actor=ctx.user_id, installment_id=body.installment_id)
    out = ops.order_out(order)
    idem.store(ctx, "finance.order", key, payload, out, 201)
    ctx.audit("finance.order_created", "payment_order", order.id, after={"amount_minor": order.amount_minor})
    return out


def _order_for(ctx: Ctx, order_id) -> PaymentOrder:
    o = ctx.db.scalar(select(PaymentOrder).where(PaymentOrder.id == _uuid(order_id),
                                                 PaymentOrder.student_id.in_(student_scope(ctx))))
    if o is None:
        raise NotFound("Order not found")
    return o


@router.get("/orders/{order_id}")
def get_order(order_id: str, ctx: Ctx = access("finance.pay", "finance.payment.read", history=True)):
    return ops.order_out(_order_for(ctx, order_id))


class SandboxCompleteIn(BaseModel):
    outcome: str = Field(default="captured", pattern=r"^(captured|failed)$")


@router.post("/orders/{order_id}/cancel")
def cancel_order(order_id: str, ctx: Ctx = access("finance.pay", "finance.order.create", history=True)):
    """The payer abandons a checkout that has not been paid. Dues are unchanged and no receipt is issued; if the
    provider still captures money later it is recorded (same rule as an expired order)."""
    o = ctx.db.scalar(select(PaymentOrder).where(PaymentOrder.id == _order_for(ctx, order_id).id).with_for_update())
    if o.status not in ("created", "pending"):
        raise Conflict("Only an unpaid checkout can be cancelled", code="invalid_state", details={"status": o.status})
    o.status = "cancelled"
    ctx.audit("finance.order_cancelled", "payment_order", o.id)
    return ops.order_out(o)


@router.post("/orders/{order_id}/sandbox-complete")
def sandbox_complete(order_id: str, body: SandboxCompleteIn,
                     ctx: Ctx = access("finance.pay", "finance.order.create", live_provider=True)):
    """SANDBOX checkout simulator: emits a correctly signed provider event through the normal webhook path.
    Not available in production, where only a real provider's signed webhook can settle an order."""
    from ...config import get_settings as _settings

    if _settings().env == "production":
        raise NotFound("Not found")
    o = _order_for(ctx, order_id)
    if o.provider != "sandbox":
        raise Conflict("Only sandbox orders can be simulated", code="not_sandbox")
    raw, headers = ops.sandbox_event(ctx.db, o, outcome=body.outcome)
    tid = ctx.tenant_id
    res = ops.ingest_provider_event(ctx.db, "sandbox", o.provider_account, raw, {k.lower(): v for k, v in headers.items()})
    ops.apply_context(ctx.db, tenant_id=tid, user_id=ctx.user_id, campus_ids=ctx.principal.campus_ids)
    return {"event": res, "label": "SANDBOX - no real money moves"}


# ============================================================================== payments / counter
def _payment_out(p: Payment) -> dict:
    return {**_snap(p, "id", "student_id", "mode", "status", "amount_minor", "unallocated_minor", "refunded_minor",
                    "currency", "provider", "provider_payment_id", "reference", "tender_group", "order_id"),
            "captured_at": p.captured_at.isoformat() if p.captured_at else None}


def _receipt_numbers(ctx: Ctx, payment_ids) -> dict:
    from ..documents.models import Receipt
    ids = list(payment_ids)
    if not ids:
        return {}
    rows = ctx.db.execute(select(Receipt.payment_id, Receipt.id, Receipt.number, Receipt.financial_status)
                          .where(Receipt.payment_id.in_(ids)).order_by(Receipt.created_at)).all()
    return {pid: {"id": str(rid), "number": num, "financial_status": fs} for pid, rid, num, fs in rows}


def _student_names(ctx: Ctx, ids) -> dict:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {s.id: s for s in ctx.db.scalars(select(Student).where(Student.id.in_(ids)))}


@router.get("/payments")
def list_payments(student_id: uuid.UUID | None = None, status: str | None = Query(default=None, max_length=30),
                  mode: str | None = Query(default=None, max_length=20),
                  limit: int = Query(default=100, ge=1, le=500),
                  ctx: Ctx = access("finance.ledger", "finance.payment.read", history=True)):
    stmt = select(Payment).where(Payment.student_id.in_(student_scope(ctx)))
    if student_id:
        stmt = stmt.where(Payment.student_id == student_id)
    if status:
        stmt = stmt.where(Payment.status == status)
    if mode:
        stmt = stmt.where(Payment.mode == mode)
    rows = list(ctx.db.scalars(stmt.order_by(Payment.created_at.desc()).limit(limit)))
    sts = _student_names(ctx, (p.student_id for p in rows))
    recs = _receipt_numbers(ctx, (p.id for p in rows))
    return {"items": [{**_payment_out(p), "created_at": p.created_at.isoformat(),
                       "student_name": sts[p.student_id].full_name if p.student_id in sts else None,
                       "admission_no": sts[p.student_id].admission_no if p.student_id in sts else None,
                       "receipt": recs.get(p.id)} for p in rows]}


@router.get("/payments/{payment_id}")
def payment_detail(payment_id: str, ctx: Ctx = access("finance.ledger", "finance.payment.read", history=True)):
    """One payment with what it paid for, what can still be refunded, its receipt and refunds."""
    pay = _get(ctx, Payment, payment_id)
    if pay.student_id is None:
        raise NotFound("Not found")
    st = _scoped_student(ctx, pay.student_id)
    rows = ctx.db.execute(select(Allocation, InvoiceLine, Invoice).join(InvoiceLine, InvoiceLine.id == Allocation.invoice_line_id)
                          .join(Invoice, Invoice.id == InvoiceLine.invoice_id)
                          .where(Allocation.payment_id == pay.id, Allocation.reversed.is_(False))).all()
    lines: dict = {}
    for a, ln, inv in rows:
        x = lines.setdefault(ln.id, {"invoice_line_id": str(ln.id), "invoice_no": inv.number, "description": ln.description,
                                     "fee_head": ln.fee_head, "allocated_minor": 0})
        x["allocated_minor"] += a.amount_minor
    taken = dict(ctx.db.execute(select(Refund.invoice_line_id, func.sum(Refund.amount_minor)).where(
        Refund.payment_id == pay.id, Refund.status.in_(["requested", "approved", "submitted", "succeeded"]),
        Refund.invoice_line_id.is_not(None)).group_by(Refund.invoice_line_id)).all())
    for lid, x in lines.items():
        x["refundable_minor"] = max(0, x["allocated_minor"] - int(taken.get(lid) or 0))
    refunds = ctx.db.scalars(select(Refund).where(Refund.payment_id == pay.id).order_by(Refund.created_at))
    return {**_payment_out(pay), "created_at": pay.created_at.isoformat(), "student_name": st.full_name if st else None,
            "admission_no": st.admission_no if st else None, "receipt": _receipt_numbers(ctx, [pay.id]).get(pay.id),
            "refundable_minor": ops.refundable(ctx.db, pay) if pay.status == "captured" else 0,
            "lines": list(lines.values()), "refunds": [ops.refund_out(r) for r in refunds]}


class TenderIn(BaseModel):
    mode: str = Field(pattern=r"^(cash|cheque|transfer)$")
    amount_minor: int = Minor
    reference: str | None = Field(default=None, max_length=120)

    @field_validator("reference")
    @classmethod
    def _clean(cls, v):
        return clean_plain(v) if v else v


class AllocIn(BaseModel):
    invoice_line_id: uuid.UUID
    amount_minor: int = Minor


class CollectIn(BaseModel):
    student_id: uuid.UUID
    tenders: list[TenderIn] = Field(min_length=1, max_length=5)
    allocations: list[AllocIn] | None = Field(default=None, max_length=50)


@router.post("/collections", status_code=201)
def collect(body: CollectIn, ctx: Ctx = access("finance.offline", "finance.payment.collect")):
    key = idem.key_from(ctx, required=True)
    payload = body.model_dump(mode="json")
    prior = idem.lookup(ctx, "finance.collect", key, payload)
    if prior is not None:
        return prior
    st = _scoped_student(ctx, body.student_id)
    for t in body.tenders:
        if t.mode in ("cheque", "transfer") and not t.reference:
            raise Unprocessable("Cheque/transfer reference is required", code="reference_required")
    res = {"payments": ops.collect(ctx.db, student_id=st.id, tenders=[t.model_dump() for t in body.tenders],
                                   allocations=[a.model_dump(mode="json") for a in body.allocations] if body.allocations else None,
                                   actor=ctx.user_id)}
    idem.store(ctx, "finance.collect", key, payload, res, 201)
    ctx.audit("finance.collection_recorded", "student", st.id,
              after={"total_minor": sum(t.amount_minor for t in body.tenders), "tenders": len(body.tenders)})
    return res


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/payments/{payment_id}/clear-cheque")
def clear_cheque(payment_id: str, ctx: Ctx = access("finance.offline", "finance.payment.approve", history=True)):
    pay = _get(ctx, Payment, payment_id)
    res = ops.clear_cheque(ctx.db, pay)
    ctx.audit("finance.cheque_cleared", "payment", pay.id)
    return res


@router.post("/payments/{payment_id}/bounce-cheque")
def bounce_cheque(payment_id: str, body: ReasonIn, ctx: Ctx = access("finance.offline", "finance.payment.reverse",
                                                                      history=True)):
    pay = _get(ctx, Payment, payment_id)
    res = ops.bounce_cheque(ctx.db, pay, clean_plain(body.reason))
    ctx.audit("finance.cheque_bounced", "payment", pay.id, reason=body.reason)
    return res


class ShiftOpenIn(BaseModel):
    counter: str = Field(default="MAIN", max_length=40)
    opening_float_minor: int = Field(default=0, ge=0, le=100_000_000)


def _shift_out(s: CashierShift) -> dict:
    return _snap(s, "id", "counter", "user_id", "opening_float_minor", "expected_cash_minor", "counted_cash_minor",
                 "variance_minor", "status", "approved_by", "note", "created_at", "closed_at")


def _shift_collections(ctx: Ctx, s: CashierShift) -> list[dict]:
    """Everything this cashier took during the shift (cash, cheque, transfer), newest first, with receipt numbers."""
    from ..documents.models import Receipt

    end = s.closed_at or datetime.now(UTC)
    q = (select(Payment, Student, Receipt).join(Student, Student.id == Payment.student_id)
         .outerjoin(Receipt, Receipt.payment_id == Payment.id)
         .where(Payment.created_by == s.user_id, Payment.created_at >= s.created_at, Payment.created_at <= end,
                Payment.mode.in_(("cash", "cheque", "transfer")))
         .order_by(Payment.created_at.desc()).limit(200))
    return [{**_payment_out(p), "student_name": st.full_name, "admission_no": st.admission_no,
             "receipt_id": str(r.id) if r else None, "receipt_no": r.number if r else None,
             "created_at": p.created_at.isoformat()} for p, st, r in ctx.db.execute(q)]


@router.post("/shifts", status_code=201)
def open_shift(body: ShiftOpenIn, ctx: Ctx = access("finance.offline", "finance.cashier.operate")):
    if ctx.db.scalar(select(CashierShift.id).where(CashierShift.user_id == ctx.user_id, CashierShift.status == "open")):
        raise Conflict("You already have an open shift", code="shift_open")
    s = CashierShift(tenant_id=ctx.tenant_id, counter=clean_plain(body.counter), user_id=ctx.user_id,
                     opening_float_minor=body.opening_float_minor)
    ctx.db.add(s)
    ctx.db.flush()
    ctx.audit("finance.shift_opened", "cashier_shift", s.id)
    return _shift_out(s)


@router.get("/shifts")
def list_shifts(ctx: Ctx = access("finance.offline", "finance.cashier.read", history=True)):
    stmt = select(CashierShift).order_by(CashierShift.created_at.desc()).limit(100)
    if not ctx.principal.has("finance.cashier.approve"):
        stmt = stmt.where(CashierShift.user_id == ctx.user_id)
    from ..identity.models import User

    rows = list(ctx.db.scalars(stmt))
    names = {u.id: u.full_name for u in ctx.db.scalars(select(User).where(User.id.in_({s.user_id for s in rows})))}
    return [{**_shift_out(s), "cashier": names.get(s.user_id), "mine": s.user_id == ctx.user_id} for s in rows]


@router.get("/shifts/current")
def current_shift(ctx: Ctx = access("finance.offline", "finance.cashier.read")):
    """The signed-in cashier's open shift (or null) with its collections and tender totals, for the counter screen."""
    s = ctx.db.scalar(select(CashierShift).where(CashierShift.user_id == ctx.user_id, CashierShift.status == "open"))
    if s is None:
        return {"shift": None, "collections": [], "totals": {}}
    cols = _shift_collections(ctx, s)
    totals: dict[str, int] = {}
    for c in cols:
        if c["status"] not in ("cancelled", "bounced", "reversed"):
            totals[c["mode"]] = totals.get(c["mode"], 0) + int(c["amount_minor"])
    return {"shift": _shift_out(s), "collections": cols, "totals": totals}


class ShiftCloseIn(BaseModel):
    counted_cash_minor: int = Field(ge=0, le=1_000_000_000)
    note: str | None = Field(default=None, max_length=500)


@router.post("/shifts/{shift_id}/close")
def close_shift(shift_id: str, body: ShiftCloseIn, ctx: Ctx = access("finance.offline", "finance.cashier.operate",
                                                                      history=True)):
    s = _get(ctx, CashierShift, shift_id)
    if s.user_id != ctx.user_id:
        raise NotFound("Shift not found")
    ops.close_shift(ctx.db, s, body.counted_cash_minor, clean_plain(body.note) if body.note else None)
    ctx.audit("finance.shift_closed", "cashier_shift", s.id, after={"variance_minor": s.variance_minor})
    return _shift_out(s)


@router.post("/shifts/{shift_id}/approve")
def approve_shift(shift_id: str, ctx: Ctx = access("finance.offline", "finance.cashier.approve", history=True)):
    s = _get(ctx, CashierShift, shift_id)
    ops.approve_shift(ctx.db, s, ctx.user_id)
    ctx.audit("finance.shift_approved", "cashier_shift", s.id, after={"variance_minor": s.variance_minor})
    return _shift_out(s)


# ============================================================================== refunds / chargebacks
class RefundIn(BaseModel):
    payment_id: uuid.UUID
    amount_minor: int = Minor
    reason: str = Field(min_length=3, max_length=500)
    source: str = Field(default="line", pattern=r"^(line|advance)$")
    invoice_line_id: uuid.UUID | None = None
    # Required when refunding a security/caution deposit (no-dues clearance, damage note); optional otherwise.
    evidence_file_id: uuid.UUID | None = None


@router.get("/refunds")
def list_refunds(status: str | None = Query(default=None, max_length=20),
                 ctx: Ctx = access("finance.refund", "finance.refund.read", history=True)):
    from ..identity.models import User
    visible = Payment.student_id.in_(student_scope(ctx))
    if not ctx.principal.campus_ids:  # pre-admission payments have no student yet; only institution-wide staff see them
        visible = or_(visible, Payment.student_id.is_(None))
    q = (select(Refund, Payment).join(Payment, Payment.id == Refund.payment_id)
         .where(visible).order_by(Refund.created_at.desc()).limit(200))
    if status:
        q = q.where(Refund.status == status)
    rows = ctx.db.execute(q).all()
    sts = _student_names(ctx, (p.student_id for _, p in rows))
    users = {u.id: u.full_name for u in ctx.db.scalars(select(User).where(
        User.id.in_({r.created_by for r, _ in rows} | {r.approved_by for r, _ in rows if r.approved_by})))}
    can = ctx.principal.has("finance.refund.approve")
    return [{**ops.refund_out(r), "created_at": r.created_at.isoformat(),
             "student_name": sts[p.student_id].full_name if p.student_id in sts else None,
             "admission_no": sts[p.student_id].admission_no if p.student_id in sts else None,
             "payment_mode": p.mode, "payment_reference": p.reference or p.provider_payment_id,
             "requested_by_name": users.get(r.created_by), "approved_by_name": users.get(r.approved_by),
             "requested_by_me": r.created_by == ctx.user_id,
             "can_approve": can and r.status == "requested" and r.created_by != ctx.user_id} for r, p in rows]


@router.post("/refunds", status_code=201)
def request_refund(body: RefundIn, ctx: Ctx = access("finance.refund", "finance.refund.request", history=True)):
    pay = _get(ctx, Payment, body.payment_id)
    if pay.student_id:
        _scoped_student(ctx, pay.student_id)
    r = ops.request_refund(ctx.db, payment_id=pay.id, amount_minor=body.amount_minor, reason=clean_plain(body.reason),
                           source=body.source, invoice_line_id=body.invoice_line_id, actor=ctx.user_id)
    deposit = False
    if r.invoice_line_id:
        ln = ctx.db.get(InvoiceLine, r.invoice_line_id)
        deposit = S.head_account(ctx.db, ln.fee_head) == "2300"
    if deposit and body.evidence_file_id is None:
        raise Unprocessable("A deposit refund needs evidence such as the no-dues clearance", code="evidence_required")
    if body.evidence_file_id is not None:
        from .routes_exceptions import _evidence

        _evidence(ctx, body.evidence_file_id, "refund", r.id)
    ctx.audit("finance.refund_requested", "refund", r.id, after={"amount_minor": r.amount_minor, "deposit": deposit,
                                                                 "evidence": body.evidence_file_id is not None})
    return {**ops.refund_out(r), "deposit": deposit}


class RefundApproveIn(BaseModel):
    version: int = Field(ge=1)


@router.post("/refunds/{refund_id}/approve")
def approve_refund(refund_id: str, body: RefundApproveIn,
                   ctx: Ctx = access("finance.refund", "finance.refund.approve", history=True)):
    r = ops.approve_refund(ctx.db, _get(ctx, Refund, refund_id), approver=ctx.user_id, version=body.version)
    ctx.audit("finance.refund_approved", "refund", r.id, after={"status": r.status})
    return ops.refund_out(r)


@router.post("/refunds/{refund_id}/reject")
def reject_refund(refund_id: str, body: ReasonIn, ctx: Ctx = access("finance.refund", "finance.refund.approve", history=True)):
    r = ctx.db.get(Refund, _uuid(refund_id), with_for_update=True)
    if r is None:
        raise NotFound("Not found")
    if r.status != "requested":
        raise Conflict("Refund is not awaiting approval", code="invalid_state")
    r.status, r.approved_by, r.version = "rejected", ctx.user_id, r.version + 1
    ctx.audit("finance.refund_rejected", "refund", r.id, reason=clean_plain(body.reason))
    return ops.refund_out(r)


class RefundConfirmIn(BaseModel):
    failed: bool = False


@router.post("/refunds/{refund_id}/confirm")
def confirm_refund(refund_id: str, body: RefundConfirmIn,
                   ctx: Ctx = access("finance.refund", "finance.refund.approve", history=True)):
    r = ops.finalize_refund(ctx.db, _get(ctx, Refund, refund_id), failed=body.failed)
    ctx.audit("finance.refund_confirmed", "refund", r.id, after={"status": r.status})
    return ops.refund_out(r)


class ChargebackIn(BaseModel):
    amount_minor: int = Minor
    provider_ref: str | None = Field(default=None, max_length=120)


@router.post("/payments/{payment_id}/chargebacks", status_code=201)
def open_chargeback(payment_id: str, body: ChargebackIn,
                    ctx: Ctx = access("finance.refund", "finance.payment.reverse", history=True)):
    pay = _get(ctx, Payment, payment_id)
    if body.amount_minor > pay.amount_minor - pay.refunded_minor:
        raise Unprocessable("Chargeback exceeds payment", code="chargeback_exceeds_payment")
    cb = ops.chargeback(ctx.db, pay, amount_minor=body.amount_minor, provider_ref=body.provider_ref)
    ctx.audit("finance.chargeback_opened", "chargeback", cb.id)
    return _snap(cb, "id", "payment_id", "amount_minor", "status")


class ChargebackResolveIn(BaseModel):
    outcome: str = Field(pattern=r"^(won|lost)$")


@router.post("/chargebacks/{chargeback_id}/resolve")
def resolve_chargeback(chargeback_id: str, body: ChargebackResolveIn,
                       ctx: Ctx = access("finance.refund", "finance.payment.reverse", history=True)):
    cb = ops.resolve_chargeback(ctx.db, _get(ctx, Chargeback, chargeback_id), body.outcome)
    ctx.audit("finance.chargeback_resolved", "chargeback", cb.id, after={"status": cb.status})
    return _snap(cb, "id", "payment_id", "amount_minor", "status")


# ============================================================================== reconciliation
class SettlementPaymentIn(BaseModel):
    provider_payment_id: str = Field(max_length=120)
    amount_minor: int = Minor


class SettlementIn(BaseModel):
    settlement_ref: str = Field(max_length=120)
    provider: str = Field(default="sandbox", max_length=30)
    provider_account: str = Field(max_length=80)
    gross_minor: int = Field(ge=0)
    fee_minor: int = Field(default=0, ge=0)
    tax_minor: int = Field(default=0, ge=0)
    settled_on: date
    payments: list[SettlementPaymentIn] = Field(default_factory=list, max_length=5000)


class SettlementImportIn(BaseModel):
    items: list[SettlementIn] = Field(min_length=1, max_length=200)


@router.post("/settlements/import")
def import_settlements(body: SettlementImportIn, ctx: Ctx = access("finance.reconcile", "finance.reconcile.administer",
                                                                    history=True, rate=ratelimit.EXPENSIVE_TENANT)):
    items = [{**it.model_dump(mode="json"), "net_minor": it.gross_minor - it.fee_minor - it.tax_minor} for it in body.items]
    res = ops.import_settlements(ctx.db, items)
    ctx.audit("finance.settlements_imported", "settlement", None, after={"imported": len(res["imported"]),
                                                                         "duplicates": len(res["duplicates"])})
    return res


@router.get("/reconciliation/variance")
def variance(ctx: Ctx = access("finance.reconcile", "finance.reconcile.read", history=True)):
    return ops.variance_report(ctx.db)


@router.get("/reconciliation/tie-out")
def tie_out(currency: str = Query(default="INR", pattern=r"^[A-Z]{3}$"),
            ctx: Ctx = access("finance.reconcile", "finance.reconcile.read", history=True,
                              rate=ratelimit.EXPENSIVE_TENANT)):
    """Ledger, invoices, payments, receipts, settlements and bank suspense compared, with each difference explained."""
    from .tieout import tie_out as run

    return run(ctx.db, currency)


class BankLineIn(BaseModel):
    bank_ref: str = Field(max_length=120)
    amount_minor: int = Minor
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    value_date: date
    narration: str | None = Field(default=None, max_length=300)


class BankImportIn(BaseModel):
    items: list[BankLineIn] = Field(min_length=1, max_length=2000)


@router.post("/bank-lines/import")
def import_bank_lines(body: BankImportIn, ctx: Ctx = access("finance.reconcile", "finance.reconcile.administer",
                                                             history=True)):
    res = ops.import_bank_lines(ctx.db, [{**i.model_dump(mode="json"), "narration": clean_plain(i.narration or "")}
                                         for i in body.items])
    ctx.audit("finance.bank_lines_imported", "bank_statement_line", None, after={"imported": len(res["imported"])})
    return res


class BankMatchIn(BaseModel):
    student_id: uuid.UUID
    allocations: list[AllocIn] | None = None


@router.get("/bank-lines")
def bank_lines(status: str | None = Query(default="suspense", max_length=20),
               ctx: Ctx = access("finance.reconcile", "finance.reconcile.read", history=True)):
    q = select(BankStatementLine).order_by(BankStatementLine.value_date.desc()).limit(200)
    if status:
        q = q.where(BankStatementLine.status == status)
    return [{"id": str(b.id), "bank_ref": b.bank_ref, "amount_minor": b.amount_minor, "currency": b.currency,
             "value_date": b.value_date.isoformat(), "narration": b.narration, "status": b.status,
             "matched_payment_id": str(b.matched_payment_id) if b.matched_payment_id else None} for b in ctx.db.scalars(q)]


@router.post("/bank-lines/{line_id}/match")
def match_bank_line(line_id: str, body: BankMatchIn, ctx: Ctx = access("finance.reconcile", "finance.reconcile.administer",
                                                                        history=True)):
    b = ctx.db.get(BankStatementLine, _uuid(line_id), with_for_update=True)
    if b is None:
        raise NotFound("Bank line not found")
    st = _scoped_student(ctx, body.student_id)
    res = ops.match_bank_line(ctx.db, b, st.id, [a.model_dump(mode="json") for a in body.allocations]
                              if body.allocations else None, ctx.user_id)
    ctx.audit("finance.bank_line_matched", "bank_statement_line", b.id, after=res)
    return res


# ============================================================================== ledger / periods / exports
@router.get("/ledger/trial-balance")
def trial_balance(period: str | None = Query(default=None, max_length=20),
                  ctx: Ctx = access("finance.ledger", "finance.ledger.read", history=True)):
    return ops.trial_balance(ctx.db, period)


@router.get("/ledger/accounts")
def ledger_accounts(ctx: Ctx = access("finance.ledger", "finance.ledger.read", history=True)):
    return [{"code": a.code, "name": a.name, "kind": a.kind, "active": a.active}
            for a in ctx.db.scalars(select(LedgerAccount).order_by(LedgerAccount.code))]


@router.get("/ledger/journals")
def ledger_journals(period: str | None = Query(default=None, max_length=20), account: str | None = Query(default=None, max_length=20),
                    limit: int = Query(default=50, ge=1, le=200),
                    ctx: Ctx = access("finance.ledger", "finance.ledger.read", history=True)):
    """Most recent journals (newest first) with their lines and account names."""
    q = select(Journal).order_by(Journal.created_at.desc()).limit(limit)
    if period:
        q = q.where(Journal.period == period)
    if account:
        q = q.where(Journal.id.in_(select(JournalLine.journal_id).where(JournalLine.account_code == account)))
    js = list(ctx.db.scalars(q))
    names = {a.code: a.name for a in ctx.db.scalars(select(LedgerAccount))}
    lines: dict = {}
    for ln in ctx.db.scalars(select(JournalLine).where(JournalLine.journal_id.in_([j.id for j in js]))) if js else []:
        lines.setdefault(ln.journal_id, []).append({"account": ln.account_code, "name": names.get(ln.account_code, ln.account_code),
                                                    "debit_minor": ln.debit_minor, "credit_minor": ln.credit_minor})
    return [{"id": str(j.id), "ref": j.ref, "entry_date": j.entry_date.isoformat(), "period": j.period, "memo": j.memo,
             "source_type": j.source_type, "reverses": str(j.reverses_journal_id) if j.reverses_journal_id else None,
             "lines": lines.get(j.id, [])} for j in js]


@router.get("/ledger/journal-requests")
def journal_requests(status: str | None = Query(default=None, max_length=20),
                     ctx: Ctx = access("finance.accounts", "finance.ledger.read", history=True)):
    from ..identity.models import User
    q = select(ManualJournalRequest).order_by(ManualJournalRequest.created_at.desc()).limit(100)
    if status:
        q = q.where(ManualJournalRequest.status == status)
    rows = list(ctx.db.scalars(q))
    users = {u.id: u.full_name for u in ctx.db.scalars(select(User).where(
        User.id.in_({m.created_by for m in rows} | {m.decided_by for m in rows if m.decided_by})))} if rows else {}
    names = {a.code: a.name for a in ctx.db.scalars(select(LedgerAccount))}
    can = ctx.principal.has("finance.ledger.approve")
    return [{"id": str(m.id), "memo": m.memo, "status": m.status, "created_at": m.created_at.isoformat(),
             "lines": [{**ln, "name": names.get(ln["account"], ln["account"])} for ln in m.lines],
             "total_minor": sum(ln["debit_minor"] for ln in m.lines), "requested_by": users.get(m.created_by),
             "decided_by": users.get(m.decided_by), "requested_by_me": m.created_by == ctx.user_id,
             "can_approve": can and m.status == "requested" and m.created_by != ctx.user_id} for m in rows]


class JournalLineIn(BaseModel):
    account: str = Field(pattern=r"^[0-9]{4}$")
    debit_minor: int = Field(default=0, ge=0)
    credit_minor: int = Field(default=0, ge=0)


class ManualJournalIn(BaseModel):
    memo: str = Field(min_length=3, max_length=300)
    lines: list[JournalLineIn] = Field(min_length=2, max_length=50)


@router.post("/ledger/journal-requests", status_code=201)
def request_journal(body: ManualJournalIn, ctx: Ctx = access("finance.accounts", "finance.ledger.post")):
    lines = [ln.model_dump() for ln in body.lines]
    if any((ln["debit_minor"] > 0) == (ln["credit_minor"] > 0) for ln in lines):
        raise Unprocessable("Each line must be a debit or a credit", code="invalid_lines")
    if sum(ln["debit_minor"] for ln in lines) != sum(ln["credit_minor"] for ln in lines):
        raise Unprocessable("Journal does not balance", code="unbalanced_journal")
    m = ManualJournalRequest(tenant_id=ctx.tenant_id, memo=clean_plain(body.memo), lines=lines, created_by=ctx.user_id)
    ctx.db.add(m)
    ctx.db.flush()
    ctx.audit("finance.journal_requested", "manual_journal_request", m.id)
    return _snap(m, "id", "memo", "lines", "status")


@router.post("/ledger/journal-requests/{request_id}/approve")
def approve_journal(request_id: str, ctx: Ctx = access("finance.accounts", "finance.ledger.approve")):
    m = _get(ctx, ManualJournalRequest, request_id)
    if m.status != "requested":
        raise Conflict("Journal request already decided", code="invalid_state")
    if m.created_by == ctx.user_id:
        raise Conflict("Maker cannot approve their own journal", code="self_approval")
    j = S.post_journal(ctx.db, ref=f"mj:{m.id}", lines=[(ln["account"], ln["debit_minor"], ln["credit_minor"]) for ln in m.lines],
                       memo=m.memo, source_type="manual", source_id=m.id)
    m.status, m.decided_by, m.journal_id = "posted", ctx.user_id, j.id
    ctx.audit("finance.journal_posted", "journal", j.id)
    return _snap(m, "id", "memo", "status", "journal_id")


@router.post("/ledger/journal-requests/{request_id}/reject")
def reject_journal(request_id: str, body: ReasonIn, ctx: Ctx = access("finance.accounts", "finance.ledger.approve")):
    m = _get(ctx, ManualJournalRequest, request_id)
    if m.status != "requested":
        raise Conflict("Journal request already decided", code="invalid_state")
    m.status, m.decided_by = "rejected", ctx.user_id
    ctx.audit("finance.journal_rejected", "manual_journal_request", m.id, reason=clean_plain(body.reason))
    return _snap(m, "id", "memo", "status")


@router.get("/ledger/export/tally")
def tally_export(period: str | None = Query(default=None, max_length=20),
                 ctx: Ctx = access("finance.accounts", "finance.ledger.export", history=True,
                                   rate=ratelimit.EXPENSIVE_TENANT)):
    data = ops.tally_csv(ctx.db, period)
    ctx.audit("finance.tally_exported", "journal", None, after={"period": period})
    return Response(content=data, media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="tally-{period or "all"}.csv"'})


def _period_out(p: FiscalPeriod) -> dict:
    return _snap(p, "id", "code", "start_date", "end_date", "status", "reopen_until", "checklist")


@router.get("/periods")
def list_periods(ctx: Ctx = access("finance.ledger", "finance.close.read", history=True)):
    return [_period_out(p) for p in ctx.db.scalars(select(FiscalPeriod).order_by(FiscalPeriod.start_date))]


@router.get("/periods/{period_id}/checklist")
def period_checklist(period_id: str, ctx: Ctx = access("finance.ledger", "finance.close.read", history=True)):
    """What closing this period would record, without closing it."""
    p = _get(ctx, FiscalPeriod, period_id)
    return ops.close_checklist(ctx.db, p)


class CloseIn(BaseModel):
    lock: bool = False
    acknowledge_open_items: bool = False  # open cheques/bank lines/requests carried forward; reason recorded
    reason: str | None = Field(default=None, max_length=500)


@router.post("/periods/{period_id}/close")
def close_period(period_id: str, body: CloseIn, ctx: Ctx = access("finance.ledger", "finance.close.administer",
                                                                   history=True)):
    p = ops.close_period(ctx.db, _get(ctx, FiscalPeriod, period_id), ctx.user_id, lock=body.lock,
                         acknowledge_open_items=body.acknowledge_open_items, reason=body.reason)
    ctx.audit("finance.period_closed", "fiscal_period", p.id, after={"status": p.status, "checklist": p.checklist})
    return _period_out(p)


class ReopenIn(BaseModel):
    until: date
    reason: str = Field(min_length=3, max_length=500)


@router.post("/periods/{period_id}/reopen")
def reopen_period(period_id: str, body: ReopenIn, ctx: Ctx = access("finance.ledger", "finance.close.reopen",
                                                                     history=True)):
    p = _get(ctx, FiscalPeriod, period_id)
    if p.status == "locked":
        raise Conflict("Locked periods cannot be reopened", code="period_locked")
    ops.reopen_period(ctx.db, p, ctx.user_id, body.until)
    ctx.audit("finance.period_reopened", "fiscal_period", p.id, reason=body.reason)
    return _period_out(p)


# ============================================================================== Flex / AutoPay / Credit
class PlanIn(BaseModel):
    invoice_id: uuid.UUID
    deposit_minor: int = Field(ge=0)
    count: int = Field(ge=1, le=24)
    first_due: date


@router.post("/flex/plans", status_code=201)
def create_plan(body: PlanIn, ctx: Ctx = access("finance.flex", "finance.flex.administer")):
    inv = ctx.db.scalar(select(Invoice).where(Invoice.id == body.invoice_id, Invoice.student_id.in_(student_scope(ctx))))
    if inv is None:
        raise NotFound("Invoice not found")
    plan = ops.create_plan(ctx.db, invoice=inv, deposit_minor=body.deposit_minor, count=body.count,
                           first_due=body.first_due, actor=ctx.user_id)
    ctx.audit("finance.flex_plan_created", "installment_plan", plan.id, after={"total_minor": plan.total_minor})
    return ops.plan_out(ctx.db, plan)


class DisputeIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


def _scoped_line(ctx: Ctx, line_id: str) -> InvoiceLine:
    ln = ctx.db.scalar(select(InvoiceLine).where(InvoiceLine.id == _uuid(line_id),
                                                 InvoiceLine.student_id.in_(student_scope(ctx))).with_for_update())
    if ln is None:
        raise NotFound("Fee line not found")
    return ln


@router.post("/invoice-lines/{line_id}/dispute")
def dispute_line(line_id: str, body: DisputeIn, ctx: Ctx = access("finance.fees", "finance.invoice.read")):
    """A guardian (own child only) or staff member disputes a fee line: reminders stop and it is not auto-collected
    until finance resolves it (V4-11.02.06/07)."""
    ln = _scoped_line(ctx, line_id)
    if ln.status != "open":
        raise Conflict("Only open fee lines can be disputed", code="invalid_state")
    ln.disputed = True
    ctx.audit("finance.line_disputed", "fee_invoice_line", ln.id, reason=clean_plain(body.reason))
    return {"id": str(ln.id), "disputed": True}


@router.post("/invoice-lines/{line_id}/resolve-dispute")
def resolve_dispute(line_id: str, body: DisputeIn, ctx: Ctx = access("finance.fees", "finance.invoice.approve")):
    ln = _scoped_line(ctx, line_id)
    if not ln.disputed:
        raise Conflict("Fee line is not disputed", code="invalid_state")
    ln.disputed = False
    ctx.audit("finance.line_dispute_resolved", "fee_invoice_line", ln.id, reason=clean_plain(body.reason))
    return {"id": str(ln.id), "disputed": False}


@router.post("/flex/plans/{plan_id}/pause")
def pause_plan(plan_id: str, body: DisputeIn, ctx: Ctx = access("finance.flex", "finance.invoice.approve")):
    """Approved hardship pause: reminders for the plan's invoice stop until it is resumed."""
    return _set_plan_state(ctx, plan_id, "pause", body)


@router.post("/flex/plans/{plan_id}/resume")
def resume_plan(plan_id: str, body: DisputeIn, ctx: Ctx = access("finance.flex", "finance.invoice.approve")):
    return _set_plan_state(ctx, plan_id, "resume", body)


def _set_plan_state(ctx: Ctx, plan_id: str, action: str, body: DisputeIn) -> dict:
    plan = ctx.db.scalar(select(InstallmentPlan).where(InstallmentPlan.id == _uuid(plan_id),
                                                       InstallmentPlan.student_id.in_(student_scope(ctx))).with_for_update())
    if plan is None:
        raise NotFound("Plan not found")
    want, frm = ("paused", "active") if action == "pause" else ("active", "paused")
    if plan.status != frm:
        raise Conflict(f"Plan is {plan.status}", code="invalid_state")
    plan.status = want
    ctx.audit(f"finance.plan_{action}d", "installment_plan", plan.id, reason=clean_plain(body.reason))
    return ops.plan_out(ctx.db, plan)


@router.get("/flex/plans/{plan_id}")
def get_plan(plan_id: str, ctx: Ctx = access("finance.flex", "finance.invoice.read", history=True)):
    plan = ctx.db.scalar(select(InstallmentPlan).where(InstallmentPlan.id == _uuid(plan_id),
                                                       InstallmentPlan.student_id.in_(student_scope(ctx))))
    if plan is None:
        raise NotFound("Plan not found")
    return ops.plan_out(ctx.db, plan)


class MandateIn(BaseModel):
    kind: str = Field(pattern=r"^(upi_autopay|enach)$")
    max_amount_minor: int = Minor


@router.post("/flex/plans/{plan_id}/mandates", status_code=201)
def register_mandate(plan_id: str, body: MandateIn,
                     ctx: Ctx = access("finance.autopay", "finance.flex.administer", live_provider=True)):
    plan = _get(ctx, InstallmentPlan, plan_id)
    acct = ops.active_account(ctx.db)
    if acct.mode != "sandbox" or acct.provider != "sandbox":
        raise ProviderUnavailable("Mandates are available only through the sandbox adapter until a live provider is approved",
                                  code="provider_not_ready")
    res = get_provider("sandbox").register_mandate(max_amount_minor=body.max_amount_minor, kind=body.kind)
    m = Mandate(tenant_id=ctx.tenant_id, plan_id=plan.id, provider="sandbox", kind=body.kind,
                max_amount_minor=body.max_amount_minor, status=res["status"], provider_mandate_id=res["provider_mandate_id"])
    ctx.db.add(m)
    ctx.db.flush()
    ctx.audit("finance.mandate_registered", "mandate", m.id)
    return {**_snap(m, "id", "plan_id", "kind", "max_amount_minor", "status", "provider_mandate_id"),
            "label": "SANDBOX - no real debit"}


def _require_live_lender(ctx: Ctx) -> None:
    eff = ctx.feature("finance.credit")
    if eff is None or not eff.enabled or eff.provider_state != "live":
        raise ProviderUnavailable("Aakshara Credit needs an approved live lending partner", code="provider_not_ready")


class CreditIn(BaseModel):
    student_id: uuid.UUID
    lender: str = Field(max_length=60)
    amount_minor: int = Minor


@router.post("/credit/applications", status_code=201)
def credit_apply(body: CreditIn, ctx: Ctx = access("finance.credit", "finance.credit.administer", live_provider=True)):
    _require_live_lender(ctx)
    st = _scoped_student(ctx, body.student_id)
    a = CreditApplication(tenant_id=ctx.tenant_id, student_id=st.id, lender=clean_plain(body.lender),
                          amount_minor=body.amount_minor)
    ctx.db.add(a)
    ctx.db.flush()
    ctx.audit("finance.credit_applied", "credit_application", a.id)
    return _snap(a, "id", "student_id", "lender", "amount_minor", "status")


class DisbursementIn(BaseModel):
    amount_minor: int = Minor
    reference: str = Field(max_length=120)
    verified: bool = False


@router.post("/credit/applications/{application_id}/disbursements", status_code=201)
def credit_disburse(application_id: str, body: DisbursementIn,
                    ctx: Ctx = access("finance.credit", "finance.credit.administer", live_provider=True)):
    _require_live_lender(ctx)
    a = _get(ctx, CreditApplication, application_id)
    d = Disbursement(tenant_id=ctx.tenant_id, application_id=a.id, amount_minor=body.amount_minor,
                     reference=clean_plain(body.reference), verified=body.verified)
    ctx.db.add(d)
    ctx.db.flush()
    if not body.verified:
        return {**_snap(d, "id", "amount_minor", "verified"), "note": "Recorded; posts only after funds are verified"}
    st = ctx.db.get(Student, a.student_id)
    pay = Payment(tenant_id=ctx.tenant_id, student_id=st.id, campus_id=st.campus_id, mode="lender", status="captured",
                  amount_minor=d.amount_minor, currency="INR", reference=d.reference, captured_at=datetime.now(UTC),
                  created_by=ctx.user_id)
    ctx.db.add(pay)
    ctx.db.flush()
    posted = S.post_payment(ctx.db, pay, None)
    d.payment_id = pay.id
    ctx.audit("finance.disbursement_posted", "disbursement", d.id)
    return {**_snap(d, "id", "amount_minor", "verified", "payment_id"), "receipt": posted.receipt.number}
