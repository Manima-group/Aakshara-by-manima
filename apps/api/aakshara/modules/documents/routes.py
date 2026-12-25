"""Receipts, public verification and Document Studio API (V4-13, V4-24).

Receipt/document downloads are short-lived signed links issued only after SEC-09 object checks.
"""
from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import or_, select, text

from ...core.access import Ctx, access, public
from ...core.clock import institution_today
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.models import Job, StoredFile
from ...core.scope import can_see_student, student_scope
from ...core.storage import storage
from ...core.text import clean_plain
from ...security import ratelimit
from ..finance import ops as F
from ..finance.models import Payment
from ..students.models import Student
from . import service as D
from .models import (
    BulkJobItem,
    DeliveryAttempt,
    DocumentIssue,
    DocumentTemplate,
    DocumentTemplateVersion,
    PrintRequest,
    Receipt,
)
from .receipts import render_and_store, render_receipt_bytes, store_pdf

router = APIRouter(tags=["documents"])
LINK_TTL = 300


def _uuid(v) -> uuid.UUID:
    try:
        return uuid.UUID(str(v))
    except ValueError as exc:
        raise NotFound("Not found") from exc


def receipt_out(r: Receipt) -> dict:
    return {"id": str(r.id), "number": r.number, "payment_id": str(r.payment_id),
            "student_id": str(r.student_id) if r.student_id else None, "amount_minor": r.amount_minor,
            "currency": r.currency, "financial_status": r.financial_status, "render_status": r.render_status,
            "checksum": r.checksum, "print_count": r.print_count, "issued_at": r.created_at.isoformat(),
            "template_version_id": str(r.template_version_id) if r.template_version_id else None,
            "corrects_receipt_id": str(r.corrects_receipt_id) if r.corrects_receipt_id else None,
            "status_reason": r.status_reason,
            "cancel_pending": bool(r.cancel_requested_by) and r.financial_status == "valid",
            "cancel_request_reason": r.cancel_request_reason if r.financial_status == "valid" else None,
            "cancel_requested_by": str(r.cancel_requested_by) if r.cancel_requested_by else None,
            # display fields from the immutable issue-time snapshot (what was printed), never re-derived
            "student_name": ((r.snapshot or {}).get("student") or {}).get("name"),
            "admission_no": ((r.snapshot or {}).get("student") or {}).get("admission_no")}


def _receipt(ctx: Ctx, receipt_id) -> Receipt:
    """SEC-09: tenant (RLS) + campus + relationship (guardian/own) through student_scope. 404 when not visible."""
    r = ctx.db.scalar(select(Receipt).where(Receipt.id == _uuid(receipt_id), Receipt.student_id.in_(student_scope(ctx))))
    if r is None:
        raise NotFound("Receipt not found")
    return r


def _link(ctx: Ctx, f: StoredFile, filename: str) -> dict:
    return {"url": storage().signed_url(f.object_key, LINK_TTL, filename, "application/pdf"), "expires_in": LINK_TTL,
            "checksum": f.sha256}


# ============================================================================== receipts
@router.get("/api/v1/receipts")
def list_receipts(student_id: uuid.UUID | None = None, limit: int = Query(default=100, ge=1, le=500),
                  number: str | None = Query(default=None, min_length=2, max_length=40),
                  status: str | None = Query(default=None, max_length=20),
                  ctx: Ctx = access("documents.receipts", "documents.receipt.read", history=True)):
    stmt = select(Receipt).where(Receipt.student_id.in_(student_scope(ctx)))
    if student_id:
        stmt = stmt.where(Receipt.student_id == student_id)
    if number:
        stmt = stmt.where(Receipt.number.ilike(f"%{number.replace('%', '').replace('_', '')}%"))
    if status:
        stmt = stmt.where(Receipt.financial_status == status)
    return {"items": [receipt_out(r) for r in ctx.db.scalars(stmt.order_by(Receipt.created_at.desc()).limit(limit))]}


@router.get("/api/v1/receipts/{receipt_id}")
def get_receipt(receipt_id: str, ctx: Ctx = access("documents.receipts", "documents.receipt.read", history=True)):
    r = _receipt(ctx, receipt_id)
    return {**receipt_out(r), "snapshot": r.snapshot}


@router.get("/api/v1/receipts/{receipt_id}/pdf")
def receipt_pdf(receipt_id: str, ctx: Ctx = access("documents.receipts", "documents.receipt.read", history=True)):
    r = _receipt(ctx, receipt_id)
    if r.render_status != "rendered" or not r.file_id:
        render_and_store(ctx.db, r)  # idempotent; same receipt id/number on every retry
    f = ctx.db.get(StoredFile, r.file_id)
    ctx.audit("documents.receipt_downloaded", "receipt", r.id)
    return {**_link(ctx, f, f"receipt-{r.number.replace('/', '-')}.pdf"), "number": r.number,
            "financial_status": r.financial_status}


class PrintIn(BaseModel):
    layout: str = Field(default="A4", pattern=r"^(A4|A5|80mm|58mm)$")


@router.post("/api/v1/receipts/{receipt_id}/print")
def print_receipt(receipt_id: str, body: PrintIn, ctx: Ctx = access("documents.print", "documents.receipt.print",
                                                                     history=True)):
    """First print is the original; every later print is visibly marked COPY (duplicate control)."""
    if body.layout in ("80mm", "58mm"):
        ctx.require_feature("documents.thermal")
    r = _receipt(ctx, receipt_id)
    kind = "original" if r.print_count == 0 else "duplicate"
    r.print_count += 1
    ctx.db.add(PrintRequest(tenant_id=ctx.tenant_id, target_type="receipt", target_id=r.id, copy_kind=kind,
                            layout=body.layout, created_by=ctx.user_id))
    if kind == "original":
        if r.render_status != "rendered" or not r.file_id:
            render_and_store(ctx.db, r)
        f = ctx.db.get(StoredFile, r.file_id)
    else:
        data = render_receipt_bytes(ctx.db, r, copy_label=f"COPY {r.print_count - 1}")
        f = store_pdf(ctx.db, r.tenant_id, data, f"receipt-{r.number.replace('/', '-')}-copy.pdf", "receipt_copy", r.id)
    ctx.audit("documents.receipt_printed", "receipt", r.id, after={"copy_kind": kind, "print_count": r.print_count})
    return {**_link(ctx, f, f"receipt-{r.number.replace('/', '-')}-{kind}.pdf"), "copy_kind": kind}


class SendIn(BaseModel):
    channel: str = Field(pattern=r"^(whatsapp|email|sms_link)$")
    recipient_id: uuid.UUID | None = None  # a guardian linked to the receipt's student (preferred)
    recipient: str | None = Field(default=None, min_length=5, max_length=254)

    @model_validator(mode="after")
    def _one(self):
        if (self.recipient_id is None) == (self.recipient is None):
            raise ValueError("Give either recipient_id or recipient")
        return self


def _recipient_address(ctx: Ctx, r: Receipt, body: SendIn) -> str:
    """Receipts go only to the family on record (V4-29.09.01): a verified, current guardian of the receipt's
    student, or the adult student themself. A typed address must be one of those contacts; nothing else."""
    from ..identity.models import User
    from ..students.models import Guardian, GuardianStudent, Student
    today = institution_today()
    links = ctx.db.execute(select(Guardian).join(GuardianStudent, GuardianStudent.guardian_id == Guardian.id).where(
        GuardianStudent.student_id == r.student_id, GuardianStudent.verified.is_(True), GuardianStudent.can_view.is_(True),
        or_(GuardianStudent.valid_to.is_(None), GuardianStudent.valid_to >= today))).scalars().all()
    field = "email" if body.channel == "email" else "phone"
    if body.recipient_id is not None:
        g = next((x for x in links if x.id == body.recipient_id), None)
        if g is None:
            raise Unprocessable("That person is not a current guardian of this student", code="recipient_not_linked")
        addr = getattr(g, field)
        if not addr:
            raise Unprocessable(f"No {field} on record for this guardian", code="recipient_no_contact")
        return addr
    typed = body.recipient.strip()
    known = {(getattr(g, field) or "").strip().lower() for g in links}
    st = ctx.db.get(Student, r.student_id)
    if st is not None and st.is_adult and st.user_id and field == "email":
        u = ctx.db.get(User, st.user_id)
        known.add((u.email or "").lower() if u else "")
    if typed.lower() not in known - {""}:
        raise Unprocessable("Send receipts only to the family's contact on record", code="recipient_not_linked")
    return typed


def _delivery_out(d: DeliveryAttempt) -> dict:
    return {"id": str(d.id), "job_id": str(d.id), "channel": d.channel, "recipient": d.recipient_masked, "status": d.status,
            "attempts": d.attempts, "failure_reason": d.failure_reason, "sandbox": d.sandbox}


@router.post("/api/v1/receipts/{receipt_id}/send", status_code=202)
def send_receipt(receipt_id: str, body: SendIn, ctx: Ctx = access("documents.receipts", "documents.receipt.send",
                                                                   history=True)):
    if body.channel == "whatsapp":
        ctx.require_feature("documents.whatsapp")
    r = _receipt(ctx, receipt_id)
    addr = _recipient_address(ctx, r, body)
    d = D.request_delivery(ctx.db, target_type="receipt", target_id=r.id, channel=body.channel,
                           recipient=addr, actor=ctx.user_id)
    ctx.audit("documents.receipt_send_requested", "receipt", r.id,
              after={"channel": body.channel, "recipient_id": str(body.recipient_id) if body.recipient_id else None})
    return _delivery_out(d)


@router.get("/api/v1/receipts/{receipt_id}/deliveries")
def receipt_deliveries(receipt_id: str, ctx: Ctx = access("documents.receipts", "documents.receipt.read", history=True)):
    r = _receipt(ctx, receipt_id)
    return [_delivery_out(d) for d in ctx.db.scalars(select(DeliveryAttempt).where(
        DeliveryAttempt.target_type == "receipt", DeliveryAttempt.target_id == r.id).order_by(DeliveryAttempt.created_at))]


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/api/v1/receipts/{receipt_id}/cancel-request")
def request_cancel(receipt_id: str, body: ReasonIn, ctx: Ctx = access("documents.receipts", "documents.receipt.read",
                                                                       history=True)):
    """A cashier (who collected) or finance staff asks to cancel a receipt. Nothing is reversed yet."""
    if not (ctx.principal.has("documents.receipt.cancel") or ctx.principal.has("finance.payment.collect")):
        raise Forbidden("You cannot ask to cancel receipts", code="forbidden")
    r = _receipt(ctx, receipt_id)
    if r.financial_status != "valid":
        raise Conflict("Receipt is not valid", code="invalid_state")
    if r.cancel_requested_by:
        raise Conflict("A cancellation is already waiting for approval", code="cancel_pending")
    pay = ctx.db.get(Payment, r.payment_id)
    if pay.refunded_minor:
        raise Conflict("Refunded payments cannot be cancelled; use refunds", code="invalid_state")
    r.cancel_requested_by, r.cancel_requested_at = ctx.user_id, datetime.now(UTC)
    r.cancel_request_reason = clean_plain(body.reason)
    ctx.audit("documents.receipt_cancel_requested", "receipt", r.id, reason=r.cancel_request_reason)
    return receipt_out(r)


class CancelDecisionIn(BaseModel):
    approve: bool = True
    note: str | None = Field(default=None, max_length=500)


@router.post("/api/v1/receipts/{receipt_id}/cancel")
def cancel_receipt(receipt_id: str, body: CancelDecisionIn | None = None,
                   ctx: Ctx = access("documents.receipts", "documents.receipt.cancel", history=True)):
    """Second person: cancel = reverse the underlying payment (reversal journal). The receipt is never deleted.
    The approver must be neither the person who asked nor the person who collected the money (V4-12.02.02)."""
    body = body or CancelDecisionIn()
    r = _receipt(ctx, receipt_id)
    if r.financial_status != "valid":
        raise Conflict("Receipt is not valid", code="invalid_state")
    if not r.cancel_requested_by:
        raise Conflict("Ask for the cancellation first, with a reason", code="no_cancel_request")
    pay = ctx.db.get(Payment, r.payment_id, with_for_update=True)
    if ctx.user_id in (r.cancel_requested_by, pay.created_by):
        raise Forbidden("Someone who did not collect or ask must decide", code="second_person_required")
    if not body.approve:
        ctx.audit("documents.receipt_cancel_rejected", "receipt", r.id, reason=body.note or "rejected",
                  before={"requested_by": str(r.cancel_requested_by)})
        r.cancel_requested_by = r.cancel_requested_at = r.cancel_request_reason = None
        return receipt_out(r)
    if pay.refunded_minor:
        raise Conflict("Refunded payments cannot be cancelled; use refunds", code="invalid_state")
    reason = r.cancel_request_reason or "cancelled"
    F.reverse_payment(ctx.db, pay, reason=reason, new_status="cancelled", ref=f"cancel:{pay.id}")
    ctx.audit("documents.receipt_cancelled", "receipt", r.id, reason=reason,
              after={"requested_by": str(r.cancel_requested_by), "note": body.note})
    return receipt_out(r)


@router.post("/api/v1/receipts/{receipt_id}/correct", status_code=201)
def correct_receipt(receipt_id: str, body: ReasonIn, ctx: Ctx = access("documents.receipts", "documents.receipt.reissue",
                                                                        history=True)):
    """Corrections are linked records: the original stays unchanged and is marked superseded."""
    from ..finance.service import next_number
    from ..tenancy.models import Tenant
    from .receipts import _student_ctx, receipt_prefix

    r = _receipt(ctx, receipt_id)
    if r.financial_status != "valid":
        raise Conflict("Only valid receipts can be corrected", code="invalid_state")
    t = ctx.db.get(Tenant, r.tenant_id)
    today = datetime.now(UTC).date()
    token = secrets.token_urlsafe(24)
    snap = {**r.snapshot, "student": _student_ctx(ctx.db, r.student_id),
            "document": {**r.snapshot["document"], "title": "Fee Receipt (Correction)"},
            "verification": {"url": r.snapshot["verification"]["url"].rsplit("/", 1)[0] + "/" + token},
            "corrects": r.number}
    snap["academic_year"] = snap["student"].pop("year", "") or r.snapshot.get("academic_year", "")
    snap["document"]["number"] = next_number(ctx.db, "RCT", receipt_prefix(t, today), period=str(today.year))
    new = Receipt(tenant_id=r.tenant_id, number=snap["document"]["number"], campus_id=r.campus_id, payment_id=r.payment_id,
                  student_id=r.student_id, amount_minor=r.amount_minor, currency=r.currency, snapshot=snap,
                  template_version_id=r.template_version_id, verification_token=token, corrects_receipt_id=r.id)
    ctx.db.add(new)
    r.financial_status, r.status_reason = "superseded", f"Corrected by {new.number}: {clean_plain(body.reason)}"[:500]
    ctx.db.flush()
    from ...core.outbox import emit

    emit(ctx.db, "documents.render_receipt", f"render:{new.id}", {"receipt_id": str(new.id)})
    ctx.audit("documents.receipt_corrected", "receipt", r.id, after={"correction": new.number}, reason=body.reason)
    return receipt_out(new)


# ============================================================================== public verification
@router.get("/api/v1/verify/{token}")
def verify(token: str, ctx: Ctx = public("QR verification of issued documents (minimal status only)",
                                         rate=ratelimit.VERIFY_IP)):
    if len(token) > 64:
        raise NotFound("Document not found")
    row = ctx.db.execute(text("SELECT kind, doc_type, number, status, issued_on, institution "
                              "FROM document_verify_lookup(:t)"), {"t": token}).first()
    if row is None:
        raise NotFound("Document not found")
    valid = row.status in ("valid", "issued")
    return {"valid": valid, "status": row.status, "document_type": row.doc_type, "number": row.number,
            "issued_on": row.issued_on.isoformat(), "institution": row.institution}


# ============================================================================== Document Studio templates
class TemplateIn(BaseModel):
    doc_type: str = Field(max_length=40)
    name: str = Field(min_length=2, max_length=120)
    campus_id: uuid.UUID | None = None
    language: str = Field(default="en", max_length=10)
    page_size: str = Field(default="A4", pattern=r"^(A4|A5|80mm|58mm)$")
    schema_: dict = Field(alias="schema")


def _tv_out(v: DocumentTemplateVersion, names: dict | None = None, me=None) -> dict:
    out = {"id": str(v.id), "template_id": str(v.template_id), "version_no": v.version_no, "status": v.status,
           "schema": v.schema, "approved_by": str(v.approved_by) if v.approved_by else None,
           "published_at": v.published_at.isoformat() if v.published_at else None,
           "created_at": v.created_at.isoformat() if v.created_at else None}
    if names is not None:
        out["author"] = names.get(v.created_by) if v.created_by else "System"
        out["approver"] = names.get(v.approved_by) if v.approved_by else None
        out["authored_by_me"] = v.created_by is not None and v.created_by == me
    return out


@router.get("/api/v1/documents/templates")
def list_templates(ctx: Ctx = access("documents.studio", "documents.template.read", history=True)):
    from ..identity.models import User

    templates = ctx.db.scalars(select(DocumentTemplate).order_by(DocumentTemplate.doc_type, DocumentTemplate.name)).all()
    versions = ctx.db.scalars(select(DocumentTemplateVersion).where(
        DocumentTemplateVersion.template_id.in_([t.id for t in templates]))
        .order_by(DocumentTemplateVersion.version_no)).all() if templates else []
    ids = {u for v in versions for u in (v.created_by, v.approved_by) if u}
    names = {u.id: u.full_name for u in ctx.db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    out = []
    for t in templates:
        vs = [v for v in versions if v.template_id == t.id]
        out.append({"id": str(t.id), "doc_type": t.doc_type, "doc_type_label": D.DOC_TYPES.get(t.doc_type, (t.doc_type,))[0],
                    "name": t.name, "page_size": t.page_size, "language": t.language,
                    "campus_id": str(t.campus_id) if t.campus_id else None,
                    "live_version": next((v.version_no for v in vs if v.status == "published"), None),
                    "versions": [_tv_out(v, names, ctx.user_id) for v in vs]})
    return out


@router.get("/api/v1/documents/template-vocabulary")
def template_vocabulary(ctx: Ctx = access("documents.studio", "documents.template.read")):
    """What a template may contain: document types, page sizes, block types and the allowlisted data fields."""
    from .renderer import BLOCK_TYPES, FIELD_PATHS, PAGE_SIZES

    return {"doc_types": [{"code": k, "label": v[0]} for k, v in D.DOC_TYPES.items()],
            "page_sizes": list(PAGE_SIZES), "block_types": sorted(BLOCK_TYPES), "field_paths": sorted(FIELD_PATHS)}


@router.post("/api/v1/documents/templates", status_code=201)
def create_template(body: TemplateIn, ctx: Ctx = access("documents.studio", "documents.template.author")):
    v = D.create_template(ctx.db, doc_type=body.doc_type, name=clean_plain(body.name), campus_id=body.campus_id,
                          language=body.language, page_size=body.page_size, schema=body.schema_, actor=ctx.user_id)
    ctx.audit("documents.template_created", "document_template", v.template_id)
    return _tv_out(v)


class SchemaIn(BaseModel):
    schema_: dict = Field(alias="schema")


@router.post("/api/v1/documents/templates/{template_id}/versions", status_code=201)
def new_template_version(template_id: str, body: SchemaIn,
                         ctx: Ctx = access("documents.studio", "documents.template.author")):
    t = ctx.db.get(DocumentTemplate, _uuid(template_id))
    if t is None:
        raise NotFound("Template not found")
    return _tv_out(D.new_version(ctx.db, t, body.schema_, ctx.user_id))


def _tv(ctx: Ctx, version_id) -> DocumentTemplateVersion:
    v = ctx.db.get(DocumentTemplateVersion, _uuid(version_id))
    if v is None:
        raise NotFound("Template version not found")
    return v


@router.post("/api/v1/documents/template-versions/{version_id}/approve")
def approve_template(version_id: str, ctx: Ctx = access("documents.studio", "documents.template.approve")):
    v = D.approve_version(ctx.db, _tv(ctx, version_id), ctx.user_id)
    ctx.audit("documents.template_approved", "document_template_version", v.id)
    return _tv_out(v)


@router.post("/api/v1/documents/template-versions/{version_id}/publish")
def publish_template(version_id: str, ctx: Ctx = access("documents.studio", "documents.template.publish")):
    v = D.publish_version(ctx.db, _tv(ctx, version_id))
    ctx.audit("documents.template_published", "document_template_version", v.id)
    return _tv_out(v)


@router.post("/api/v1/documents/template-versions/{version_id}/retire")
def retire_template(version_id: str, ctx: Ctx = access("documents.studio", "documents.template.publish")):
    v = D.retire_version(ctx.db, _tv(ctx, version_id))
    ctx.audit("documents.template_retired", "document_template_version", v.id)
    return _tv_out(v)


@router.get("/api/v1/documents/template-versions/{version_id}/preview")
def preview_template(version_id: str, ctx: Ctx = access("documents.studio", "documents.template.read",
                                                         rate=ratelimit.EXPENSIVE_TENANT)):
    return Response(content=D.preview(ctx.db, _tv(ctx, version_id)), media_type="application/pdf",
                    headers={"Content-Disposition": 'inline; filename="preview.pdf"'})


# ============================================================================== governed documents
class IssueIn(BaseModel):
    doc_type: str = Field(max_length=40)
    subject_type: str = Field(default="student", pattern=r"^(student|employee|applicant)$")
    subject_id: uuid.UUID
    data: dict = Field(default_factory=dict)


def _issue(ctx: Ctx, issue_id) -> DocumentIssue:
    di = ctx.db.get(DocumentIssue, _uuid(issue_id))
    if di is None:
        raise NotFound("Document not found")
    if di.subject_type == "student" and not ctx.db.scalar(select(DocumentIssue.id).where(
            DocumentIssue.id == di.id, DocumentIssue.subject_id.in_(student_scope(ctx)))):
        raise NotFound("Document not found")
    return di


@router.get("/api/v1/documents/issues")
def list_issues(doc_type: str | None = Query(default=None, max_length=40), subject_id: uuid.UUID | None = None,
                status: str | None = Query(default=None, max_length=20),
                ctx: Ctx = access("documents.receipts", "documents.issue.read", history=True)):
    stmt = select(DocumentIssue).where((DocumentIssue.subject_type != "student")
                                       | DocumentIssue.subject_id.in_(student_scope(ctx)))
    if doc_type:
        stmt = stmt.where(DocumentIssue.doc_type == doc_type)
    if subject_id:
        stmt = stmt.where(DocumentIssue.subject_id == subject_id)
    if status:
        stmt = stmt.where(DocumentIssue.status == status)
    rows = list(ctx.db.scalars(stmt.order_by(DocumentIssue.created_at.desc()).limit(200)))
    ids = [di.subject_id for di in rows if di.subject_type == "student"]
    names = {st.id: (st.full_name, st.admission_no) for st in ctx.db.scalars(select(Student).where(Student.id.in_(ids)))} if ids else {}
    out = []
    for di in rows:
        n = names.get(di.subject_id)
        out.append({**D.issue_out(di), "subject_name": n[0] if n else None, "admission_no": n[1] if n else None,
                    "requested_by_me": di.created_by == ctx.user_id})
    return out


@router.post("/api/v1/documents/issues", status_code=201)
def create_issue(body: IssueIn, ctx: Ctx = access("documents.receipts", "documents.issue.create")):
    if body.subject_type == "student" and not can_see_student(ctx, body.subject_id):
        raise NotFound("Subject not found")
    di = D.issue_document(ctx.db, doc_type=body.doc_type, subject_type=body.subject_type, subject_id=body.subject_id,
                          data=body.data, actor=ctx.user_id)
    ctx.audit("documents.issue_requested", "document_issue", di.id, after={"doc_type": di.doc_type})
    return D.issue_out(di)


@router.post("/api/v1/documents/issues/{issue_id}/approve")
def approve_issue(issue_id: str, ctx: Ctx = access("documents.receipts", "documents.issue.approve")):
    di = D.approve_issue(ctx.db, _issue(ctx, issue_id), ctx.user_id)
    ctx.audit("documents.issue_approved", "document_issue", di.id)
    return D.issue_out(di)


@router.post("/api/v1/documents/issues/{issue_id}/revoke")
def revoke_issue(issue_id: str, body: ReasonIn, ctx: Ctx = access("documents.receipts", "documents.issue.revoke",
                                                                   history=True)):
    di = D.revoke_issue(ctx.db, _issue(ctx, issue_id), clean_plain(body.reason))
    ctx.audit("documents.issue_revoked", "document_issue", di.id, reason=body.reason)
    return D.issue_out(di)


class ReplaceIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)
    data: dict = Field(default_factory=dict)


@router.post("/api/v1/documents/issues/{issue_id}/replace", status_code=201)
def replace_issue(issue_id: str, body: ReplaceIn, ctx: Ctx = access("documents.receipts", "documents.issue.create")):
    new = D.replace_issue(ctx.db, _issue(ctx, issue_id), body.data, clean_plain(body.reason), ctx.user_id)
    ctx.audit("documents.issue_replaced", "document_issue", new.id, reason=body.reason)
    return D.issue_out(new)


@router.get("/api/v1/documents/issues/{issue_id}/pdf")
def issue_pdf(issue_id: str, ctx: Ctx = access("documents.receipts", "documents.issue.read", history=True)):
    di = _issue(ctx, issue_id)
    if di.status not in ("issued", "revoked", "replaced"):
        raise Conflict("Document has not been issued", code="invalid_state")
    if di.render_status != "rendered" or not di.file_id:
        D.render_issue(ctx.db, di)
    f = ctx.db.get(StoredFile, di.file_id)
    return {**_link(ctx, f, f"{di.doc_type}-{di.number.replace('/', '-')}.pdf"), "status": di.status}


# ============================================================================== bulk jobs
class BulkIn(BaseModel):
    doc_type: str = Field(max_length=40)
    subject_type: str = Field(default="student", pattern=r"^(student|employee|applicant)$")
    subject_ids: list[uuid.UUID] = Field(min_length=1, max_length=2000)
    data: dict = Field(default_factory=dict)


def _job_out(ctx: Ctx, job: Job) -> dict:
    items = ctx.db.scalars(select(BulkJobItem).where(BulkJobItem.job_id == job.id)).all()
    return {"id": str(job.id), "job_id": str(job.id), "status": job.status, "total": job.total, "progress": job.progress,
            "result": job.result,
            "error_summary": job.error_summary,
            "items": [{"subject_id": str(i.subject_id), "status": i.status, "attempts": i.attempts, "error": i.error,
                       "issue_id": str(i.issue_id) if i.issue_id else None} for i in items]}


@router.post("/api/v1/documents/jobs", status_code=202)
def create_job(body: BulkIn, ctx: Ctx = access("documents.bulk", "documents.job.create", rate=ratelimit.EXPENSIVE_TENANT)):
    if body.subject_type == "student":
        # SEC-03 object scope: a student of this institution outside the caller's campuses is refused up front;
        # ids that are not students here at all fail per item, as before, and can be retried.
        known = set(ctx.db.scalars(select(Student.id).where(Student.id.in_(body.subject_ids))))
        visible = set(ctx.db.scalars(select(Student.id).where(Student.id.in_(known), Student.id.in_(student_scope(ctx)))))
        if known - visible:
            raise NotFound("Some students were not found", code="subject_not_found")
    job = D.create_bulk_job(ctx.db, doc_type=body.doc_type, subject_type=body.subject_type,
                            subject_ids=[str(s) for s in body.subject_ids], data=body.data, actor=ctx.user_id)
    ctx.audit("documents.bulk_job_created", "job", job.id, after={"total": job.total})
    return _job_out(ctx, job)


def _job(ctx: Ctx, job_id) -> Job:
    job = ctx.db.get(Job, _uuid(job_id))
    if job is None or not job.kind.startswith("documents.bulk"):
        raise NotFound("Job not found")
    return job


@router.get("/api/v1/documents/jobs/{job_id}")
def get_job(job_id: str, ctx: Ctx = access("documents.bulk", "documents.job.read", history=True)):
    return _job_out(ctx, _job(ctx, job_id))


@router.post("/api/v1/documents/jobs/{job_id}/retry", status_code=202)
def retry_job(job_id: str, ctx: Ctx = access("documents.bulk", "documents.job.create")):
    job = _job(ctx, job_id)
    n = D.retry_failed(ctx.db, job)
    ctx.audit("documents.bulk_job_retried", "job", job.id, after={"retrying": n})
    return {**_job_out(ctx, job), "retrying": n}
