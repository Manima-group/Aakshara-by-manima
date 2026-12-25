"""Document Studio services: template lifecycle, governed document issuance, bulk jobs, delivery (V4-13, V4-24)."""
from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...config import get_settings
from ...core.errors import Conflict, NotFound, Unprocessable
from ...core.models import Job
from ...core.outbox import emit
from ..tenancy.models import Tenant
from .models import (
    BulkJobItem,
    DeliveryAttempt,
    DocumentIssue,
    DocumentTemplate,
    DocumentTemplateVersion,
    DocumentType,
    Receipt,
)
from .receipts import mask_recipient, published_template, store_pdf
from .renderer import DEFAULT_DOCUMENT_SCHEMA, RENDERER_VERSION, money, render, validate_schema

DOC_TYPES = {
    "fee_receipt": ("Fee Receipt", "RCT", False),
    "refund_ack": ("Refund Acknowledgement", "RFA", False),
    "bonafide": ("Bonafide Certificate", "BON", True),
    "transfer_certificate": ("Transfer Certificate", "TC", True),
    "hall_ticket": ("Hall Ticket", "HT", True),
    "report_card": ("Report Card", "RC", True),
    "transcript": ("Transcript", "TR", True),
    "payslip": ("Payslip", "PS", True),
    "id_card": ("Identity Card", "ID", True),
    "character_certificate": ("Character Certificate", "CHC", True),
    "course_certificate": ("Course Completion Certificate", "CRT", False),
    "internship_certificate": ("Internship Certificate", "INT", True),
}
RESULT_DOCS = {"report_card", "transcript"}  # only from published, approved results (V4-13)
SUBJECT_TYPES = {"student", "employee", "applicant"}


# ------------------------------------------------------------------------------------------ templates
def create_template(db: Session, *, doc_type: str, name: str, campus_id, language: str, page_size: str, schema: dict,
                    actor) -> DocumentTemplateVersion:
    if doc_type not in DOC_TYPES:
        raise Unprocessable("Unknown document type", code="doc_type_unknown")
    validate_schema({**schema, "page": schema.get("page", page_size)})
    t = DocumentTemplate(tenant_id=db.info["tenant_id"], doc_type=doc_type, name=name, campus_id=campus_id,
                         language=language, page_size=page_size, created_by=actor)
    db.add(t)
    db.flush()
    return new_version(db, t, schema, actor)


def new_version(db: Session, t: DocumentTemplate, schema: dict, actor) -> DocumentTemplateVersion:
    validate_schema({**schema, "page": schema.get("page", t.page_size)})
    n = (db.scalar(select(DocumentTemplateVersion.version_no).where(DocumentTemplateVersion.template_id == t.id)
                   .order_by(DocumentTemplateVersion.version_no.desc())) or 0) + 1
    v = DocumentTemplateVersion(tenant_id=t.tenant_id, template_id=t.id, version_no=n, status="draft",
                                schema={**schema, "page": schema.get("page", t.page_size)}, created_by=actor)
    db.add(v)
    db.flush()
    return v


def approve_version(db: Session, v: DocumentTemplateVersion, actor) -> DocumentTemplateVersion:
    if v.status != "draft":
        raise Conflict("Only drafts can be approved", code="invalid_state")
    if v.created_by == actor:
        raise Conflict("Author cannot approve their own template", code="self_approval")
    v.status, v.approved_by = "approved", actor
    return v


def publish_version(db: Session, v: DocumentTemplateVersion) -> DocumentTemplateVersion:
    """Publishing never changes issued documents: receipts keep their own template_version_id + snapshot."""
    if v.status != "approved":
        raise Conflict("Template must be approved before publishing", code="invalid_state")
    for old in db.scalars(select(DocumentTemplateVersion).where(DocumentTemplateVersion.template_id == v.template_id,
                                                                DocumentTemplateVersion.status == "published")):
        old.status = "retired"
    v.status, v.published_at = "published", datetime.now(UTC)
    return v


def retire_version(db: Session, v: DocumentTemplateVersion) -> DocumentTemplateVersion:
    if v.status not in ("published", "approved", "draft"):
        raise Conflict("Already retired", code="invalid_state")
    v.status = "retired"
    return v


def sample_snapshot(db: Session, doc_type: str) -> dict:
    t = db.get(Tenant, db.info["tenant_id"])
    return {"institution": {"name": t.name, "campus": "Main campus", "address": ""},
            "document": {"number": "PREVIEW-0001", "date": datetime.now(UTC).date().isoformat(),
                         "title": DOC_TYPES.get(doc_type, ("Document",))[0]},
            "student": {"name": "Sample Student", "admission_no": "SAMPLE/001", "class": "Grade 5 - A"},
            "subject": {"name": "Sample Student", "id_no": "SAMPLE/001"},
            "academic_year": "2026-27", "currency": "INR",
            "lines": [{"description": "Tuition fee", "fee_head": "TUITION", "amount_minor": 1500000}],
            "payment": {"mode": "UPI", "reference": "SAMPLE", "amount_minor": 1500000, "amount": money(1500000),
                        "amount_words": "Rupees Fifteen Thousand Only"},
            "balance": {"paid_to_date": money(1500000), "remaining": money(0), "assessed": money(1500000)},
            "data": {"purpose": "Sample purpose", "detail": "Sample detail", "period": "2026-27", "remarks": ""},
            "refund": {"amount": money(0), "original_receipt": ""},
            "verification": {"url": f"{get_settings().public_base_url}/verify/preview"}}


def preview(db: Session, v: DocumentTemplateVersion) -> bytes:
    t = db.get(DocumentTemplate, v.template_id)
    return render(v.schema, sample_snapshot(db, t.doc_type), watermark="PREVIEW - NOT VALID")


# ------------------------------------------------------------------------------------------ issued documents
def _subject(db: Session, subject_type: str, subject_id) -> dict:
    if subject_type == "student":
        from ..academics.models import Enrollment, Section
        from ..students.models import Student

        s = db.get(Student, subject_id)
        if s is None:
            raise NotFound("Subject not found")
        sec = db.execute(select(Section).join(Enrollment, Enrollment.section_id == Section.id).where(
            Enrollment.student_id == s.id, Enrollment.status == "active")).scalars().first()
        return {"name": s.full_name, "id_no": s.admission_no, "class": sec.name if sec else "", "campus_id": s.campus_id}
    if subject_type == "employee":
        from ..people.models import Employee

        e = db.get(Employee, subject_id)
        if e is None:
            raise NotFound("Subject not found")
        return {"name": e.full_name, "id_no": e.employee_no, "class": "", "campus_id": e.campus_id}
    if subject_type == "applicant":
        return {"name": "", "id_no": str(subject_id)[:8], "class": "", "campus_id": None}
    raise Unprocessable("Unsupported subject type", code="subject_type_invalid")


def issue_document(db: Session, *, doc_type: str, subject_type: str, subject_id, data: dict, actor,
                   source_key: str | None = None, auto_issue: bool = False) -> DocumentIssue:
    if doc_type not in DOC_TYPES or doc_type == "fee_receipt":
        raise Unprocessable("Unsupported document type", code="doc_type_unknown")
    if subject_type not in SUBJECT_TYPES:
        raise Unprocessable("Unsupported subject type", code="subject_type_invalid")
    if doc_type in RESULT_DOCS and (data or {}).get("source") != "published_result":
        raise Conflict("Report cards and transcripts are issued only from published results", code="results_not_published")
    if source_key:
        existing = db.scalar(select(DocumentIssue).where(DocumentIssue.source_key == source_key))
        if existing:
            return existing
    _subject(db, subject_type, subject_id)
    clean = {k: (str(v)[:300] if not isinstance(v, (int, float, bool)) else v) for k, v in (data or {}).items()}
    di = DocumentIssue(tenant_id=db.info["tenant_id"], doc_type=doc_type, subject_type=subject_type, subject_id=subject_id,
                       data=clean, status="pending", created_by=actor, source_key=source_key)
    db.add(di)
    db.flush()
    dt = db.scalar(select(DocumentType).where(DocumentType.code == doc_type))
    needs_approval = dt.requires_approval if dt else DOC_TYPES[doc_type][2]
    if auto_issue or not needs_approval:
        _finalize_issue(db, di)
    return di


def _finalize_issue(db: Session, di: DocumentIssue) -> None:
    from ..finance.service import next_number

    t = db.get(Tenant, di.tenant_id)
    subj = _subject(db, di.subject_type, di.subject_id)
    tv = published_template(db, di.doc_type, subj["campus_id"])
    title, prefix, _ = DOC_TYPES[di.doc_type]
    year = datetime.now(UTC).year
    di.number = next_number(db, f"DOC:{di.doc_type}", f"{prefix}/{year}/", period=str(year), padding=5)
    di.verification_token = secrets.token_urlsafe(24)
    data = di.data or {}
    di.snapshot = {
        "institution": {"name": (t.branding or {}).get("institution_name", t.name), "campus": "", "address": ""},
        "document": {"number": di.number, "date": datetime.now(UTC).date().isoformat(), "title": title},
        "subject": {"name": subj["name"], "id_no": subj["id_no"]},
        "student": {"name": subj["name"], "admission_no": subj["id_no"], "class": subj["class"]},
        "data": {**{k: str(v) for k, v in data.items()},
                 **{k: str(data.get(k, "")) for k in ("purpose", "detail", "period", "remarks")}},
        "refund": {"amount": money(data.get("refund_amount_minor")) if data.get("refund_amount_minor") else "",
                   "original_receipt": str(data.get("original_receipt", ""))},
        "verification": {"url": f"{get_settings().public_base_url}/verify/{di.verification_token}"},
        "template_version_id": str(tv.id) if tv else "builtin",
    }
    di.template_version_id = tv.id if tv else None
    di.status, di.render_status = "issued", "render_pending"
    emit(db, "documents.render_issue", f"render:{di.id}", {"issue_id": str(di.id)})


def approve_issue(db: Session, di: DocumentIssue, actor) -> DocumentIssue:
    if di.status != "pending":
        raise Conflict("Document is not awaiting approval", code="invalid_state")
    if di.created_by == actor:
        raise Conflict("Requester cannot approve their own document", code="self_approval")
    di.approved_by = actor
    _finalize_issue(db, di)
    return di


def revoke_issue(db: Session, di: DocumentIssue, reason: str) -> DocumentIssue:
    if di.status not in ("issued", "pending"):
        raise Conflict("Document cannot be revoked in this state", code="invalid_state")
    di.status, di.reason = "revoked", reason
    return di


def replace_issue(db: Session, di: DocumentIssue, data: dict, reason: str, actor) -> DocumentIssue:
    if di.status != "issued":
        raise Conflict("Only issued documents can be replaced", code="invalid_state")
    new = issue_document(db, doc_type=di.doc_type, subject_type=di.subject_type, subject_id=di.subject_id,
                         data={**(di.data or {}), **(data or {})}, actor=actor)
    new.replaces_id = di.id
    di.status, di.reason = "replaced", reason
    return new


def render_issue(db: Session, di: DocumentIssue) -> DocumentIssue:
    if di.status != "issued" or (di.render_status == "rendered" and di.file_id):
        return di
    schema = db.get(DocumentTemplateVersion, di.template_version_id).schema if di.template_version_id else DEFAULT_DOCUMENT_SCHEMA
    data = render(schema, di.snapshot)
    f = store_pdf(db, di.tenant_id, data, f"{di.doc_type}-{di.number.replace('/', '-')}.pdf", "document_issue", di.id)
    di.file_id, di.checksum, di.render_status = f.id, f.sha256, "rendered"
    return di


def issue_out(di: DocumentIssue) -> dict:
    return {"id": str(di.id), "doc_type": di.doc_type, "number": di.number, "status": di.status,
            "subject_type": di.subject_type, "subject_id": str(di.subject_id), "render_status": di.render_status,
            "replaces_id": str(di.replaces_id) if di.replaces_id else None, "reason": di.reason,
            "checksum": di.checksum, "created_at": di.created_at.isoformat() if di.created_at else None,
            "renderer_version": RENDERER_VERSION}


# ------------------------------------------------------------------------------------------ bulk jobs
def create_bulk_job(db: Session, *, doc_type: str, subject_type: str, subject_ids: list, data: dict, actor) -> Job:
    if not subject_ids or len(subject_ids) > 2000:
        raise Unprocessable("Provide between 1 and 2000 subjects", code="job_size")
    job = Job(tenant_id=db.info["tenant_id"], kind=f"documents.bulk:{doc_type}", status="queued", total=len(subject_ids),
              params={"doc_type": doc_type, "subject_type": subject_type, "data": data}, created_by=actor)
    db.add(job)
    db.flush()
    for sid in subject_ids:
        db.add(BulkJobItem(tenant_id=job.tenant_id, job_id=job.id, subject_id=sid))
    emit(db, "documents.bulk_job", f"job:{job.id}:0", {"job_id": str(job.id)})
    return job


def run_bulk_job(db: Session, job_id) -> None:
    from ..entitlements.drain import cancel_if_disabled

    job = db.get(Job, job_id, with_for_update=True)
    if job is None or job.status == "cancelled":
        return
    if job.status in ("queued", "running") and cancel_if_disabled(db, job):
        return
    job.status = "running"
    p = job.params or {}
    for it in db.scalars(select(BulkJobItem).where(BulkJobItem.job_id == job.id, BulkJobItem.status == "pending")):
        it.attempts += 1
        try:
            with db.begin_nested():
                di = issue_document(db, doc_type=p["doc_type"], subject_type=p["subject_type"], subject_id=it.subject_id,
                                    data=p.get("data") or {}, actor=job.created_by,
                                    source_key=f"job:{job.id}:{it.subject_id}", auto_issue=True)
            it.status, it.issue_id, it.error = "succeeded", di.id, None
        except Exception as exc:  # per-item isolation: one failure never aborts the batch
            it.status, it.error = "failed", (getattr(exc, "message", None) or type(exc).__name__)[:300]
    items = db.scalars(select(BulkJobItem).where(BulkJobItem.job_id == job.id)).all()
    ok = sum(1 for i in items if i.status == "succeeded")
    failed = sum(1 for i in items if i.status == "failed")
    job.progress = ok + failed
    job.status = "succeeded" if failed == 0 else "failed"
    job.result = {"succeeded": ok, "failed": failed}
    job.error_summary = f"{failed} item(s) failed; retry processes failed items only" if failed else None


def retry_failed(db: Session, job: Job) -> int:
    items = db.scalars(select(BulkJobItem).where(BulkJobItem.job_id == job.id, BulkJobItem.status == "failed")).all()
    for it in items:
        it.status = "pending"
    n = (job.result or {}).get("retries", 0) + 1
    job.result = {**(job.result or {}), "retries": n}
    job.status = "queued"
    emit(db, "documents.bulk_job", f"job:{job.id}:{n}", {"job_id": str(job.id)})
    return len(items)


# ------------------------------------------------------------------------------------------ delivery
MAX_DELIVERY_ATTEMPTS = 3


def request_delivery(db: Session, *, target_type: str, target_id, channel: str, recipient: str, actor) -> DeliveryAttempt:
    if channel not in ("whatsapp", "email", "sms_link"):
        raise Unprocessable("Unsupported channel", code="channel_invalid")
    da = DeliveryAttempt(tenant_id=db.info["tenant_id"], target_type=target_type, target_id=target_id, channel=channel,
                         recipient_masked=mask_recipient(recipient), status="queued", requested_by=actor, sandbox=True)
    db.add(da)
    db.flush()
    emit(db, "documents.deliver", f"deliver:{da.id}:0", {"attempt_id": str(da.id), "recipient": recipient})
    return da


def _consent_denied(db: Session, student_id) -> bool:
    from ..students.models import Consent, Guardian, GuardianStudent

    if student_id is None:
        return False
    guardian_ids = select(Guardian.id).join(GuardianStudent, GuardianStudent.guardian_id == Guardian.id).where(
        GuardianStudent.student_id == student_id)
    return db.scalar(select(Consent.id).where(Consent.purpose == "transactional_messages", Consent.granted.is_(False),
                                              ((Consent.subject_type == "guardian") & Consent.subject_id.in_(guardian_ids))
                                              | ((Consent.subject_type == "student") & (Consent.subject_id == student_id)))) is not None


def deliver(db: Session, attempt_id, recipient: str) -> None:
    """Sandbox delivery. A failure is recorded and retried; it never touches the payment or receipt."""
    da = db.get(DeliveryAttempt, attempt_id, with_for_update=True)
    if da is None or da.status in ("sent", "delivered", "suppressed", "retry_exhausted"):
        return
    t = db.get(Tenant, da.tenant_id)
    student_id = None
    if da.target_type == "receipt":
        r = db.get(Receipt, da.target_id)
        student_id = r.student_id if r else None
    else:
        di = db.get(DocumentIssue, da.target_id)
        student_id = di.subject_id if di and di.subject_type == "student" else None
    if t.migration_mode:
        da.status, da.failure_reason = "suppressed", "institution is in migration mode"
        return
    if _consent_denied(db, student_id):
        da.status, da.failure_reason = "suppressed", "recipient opted out of transactional messages"
        return
    da.attempts += 1
    if "fail" in recipient:  # sandbox simulator: deterministic failure for testing retry handling
        da.failure_reason = "sandbox simulated provider failure"
        if da.attempts >= MAX_DELIVERY_ATTEMPTS:
            da.status = "retry_exhausted"
        else:
            da.status = "failed"
            emit(db, "documents.deliver", f"deliver:{da.id}:{da.attempts}", {"attempt_id": str(da.id), "recipient": recipient})
        return
    da.status, da.provider_message_id, da.failure_reason = "sent", f"sbx_msg_{uuid.uuid4().hex[:12]}", None
