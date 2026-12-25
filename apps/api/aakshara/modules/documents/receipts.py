"""Receipt issuance, rendering and delivery (V4-13; Appendix A pp18-21)."""
from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...config import get_settings
from ...core.models import StoredFile
from ...core.outbox import emit
from ...core.storage import object_key, storage
from ..tenancy.models import Campus, Tenant
from .models import DocumentTemplate, DocumentTemplateVersion, Receipt
from .renderer import DEFAULT_RECEIPT_SCHEMA, RENDERER_VERSION, money, render


def published_template(db: Session, doc_type: str, campus_id=None) -> DocumentTemplateVersion | None:
    """Deterministic precedence: campus-specific published > tenant default published > none (built-in)."""
    stmt = (select(DocumentTemplateVersion).join(DocumentTemplate, DocumentTemplate.id == DocumentTemplateVersion.template_id)
            .where(DocumentTemplate.doc_type == doc_type, DocumentTemplateVersion.status == "published"))
    if campus_id:
        v = db.scalar(stmt.where(DocumentTemplate.campus_id == campus_id).order_by(DocumentTemplateVersion.version_no.desc()))
        if v:
            return v
    return db.scalar(stmt.where(DocumentTemplate.campus_id.is_(None)).order_by(DocumentTemplateVersion.version_no.desc()))


def receipt_prefix(t: Tenant, d: date) -> str:
    initials = "".join(w[0] for w in t.slug.split("-") if w).upper()
    return f"{initials}/{d.year}/"


def _student_ctx(db: Session, student_id):
    from ..academics.models import AcademicYear, Enrollment, Section
    from ..students.models import Student

    if not student_id:
        return {"name": "", "admission_no": "", "class": "", "year": ""}
    s = db.get(Student, student_id)
    # the enrolment in the running year first (draft next-year copies exist after rollover preparation)
    row = db.execute(select(Section.name, AcademicYear.code).join(Enrollment, Enrollment.section_id == Section.id)
                     .join(AcademicYear, AcademicYear.id == Enrollment.academic_year_id)
                     .where(Enrollment.student_id == student_id, Enrollment.status == "active")
                     .order_by((AcademicYear.status == "active").desc(), AcademicYear.start_date.desc())).first()
    return {"name": s.full_name, "admission_no": s.admission_no, "class": row[0] if row else "", "year": row[1] if row else ""}


def issue_receipt(db: Session, payment, allocations) -> Receipt:
    """Called inside the financial posting transaction. Unique per payment (DB index) -> one receipt."""
    from ..finance.service import amount_in_words, next_number, student_balance

    existing = db.scalar(select(Receipt).where(Receipt.payment_id == payment.id, Receipt.corrects_receipt_id.is_(None)))
    if existing:
        return existing
    t = db.get(Tenant, payment.tenant_id)
    today = datetime.now(UTC).date()
    number = next_number(db, "RCT", receipt_prefix(t, today), period=str(today.year))
    campus = db.get(Campus, payment.campus_id) if payment.campus_id else None
    tv = published_template(db, "fee_receipt", payment.campus_id)
    token = secrets.token_urlsafe(24)
    bal = student_balance(db, payment.student_id) if payment.student_id else {}
    snapshot = {
        "institution": {"name": (t.branding or {}).get("institution_name", t.name), "campus": campus.name if campus else "",
                        "address": campus.address if campus and campus.address else ""},
        "document": {"number": number, "date": today.isoformat(), "title": "Fee Receipt"},
        "student": (stu := _student_ctx(db, payment.student_id)),
        "academic_year": stu.pop("year", ""),  # was always blank on real receipts (D-DOC-04)
        "lines": [{"description": ln.description, "fee_head": ln.fee_head, "amount_minor": amt} for ln, amt in allocations]
        + ([{"description": "Advance / excess credit", "fee_head": "ADVANCE", "amount_minor": payment.unallocated_minor}]
           if payment.unallocated_minor else []),
        "currency": payment.currency,
        "payment": {"mode": payment.mode.upper(), "reference": payment.reference or payment.provider_payment_id or "",
                    "amount_minor": payment.amount_minor, "amount": money(payment.amount_minor, payment.currency),
                    "amount_words": amount_in_words(payment.amount_minor, payment.currency)},
        "balance": {"paid_to_date": money(bal.get("paid_minor"), payment.currency),
                    "remaining": money(bal.get("due_minor"), payment.currency),
                    "assessed": money(bal.get("assessed_minor"), payment.currency)},
        "verification": {"url": f"{get_settings().public_base_url}/verify/{token}"},
        "template_version_id": str(tv.id) if tv else "builtin",
    }
    r = Receipt(tenant_id=payment.tenant_id, number=number, campus_id=payment.campus_id, payment_id=payment.id,
                student_id=payment.student_id, amount_minor=payment.amount_minor, currency=payment.currency,
                snapshot=snapshot, template_version_id=tv.id if tv else None, verification_token=token)
    db.add(r)
    db.flush()
    emit(db, "documents.render_receipt", f"render:{r.id}", {"receipt_id": str(r.id)})
    return r


def schema_for(db: Session, r: Receipt) -> dict:
    if r.template_version_id:
        return db.get(DocumentTemplateVersion, r.template_version_id).schema
    return DEFAULT_RECEIPT_SCHEMA


def render_receipt_bytes(db: Session, r: Receipt, copy_label: str | None = None) -> bytes:
    snap = dict(r.snapshot)
    if copy_label:
        snap["copy_label"] = copy_label
    return render(schema_for(db, r), snap)


def store_pdf(db: Session, tenant_id: uuid.UUID, data: bytes, name: str, owner_type: str, owner_id) -> StoredFile:
    key = object_key(tenant_id, "generated", ".pdf")
    storage().put(key, data, "application/pdf")
    f = StoredFile(tenant_id=tenant_id, object_key=key, display_name=name, content_type="application/pdf",
                   size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), scan_status="clean",
                   purpose="receipt_pdf", owner_type=owner_type, owner_id=owner_id)
    db.add(f)
    db.flush()
    return f


def render_and_store(db: Session, r: Receipt) -> Receipt:
    """Idempotent: re-rendering keeps the same receipt id/number; failures leave payment untouched."""
    if r.render_status == "rendered" and r.file_id:
        return r
    r.render_attempts += 1
    try:
        data = render_receipt_bytes(db, r)
    except Exception:
        r.render_status = "render_failed"
        raise
    f = store_pdf(db, r.tenant_id, data, f"receipt-{r.number.replace('/', '-')}.pdf", "receipt", r.id)
    r.file_id, r.checksum, r.render_status, r.renderer_version = f.id, f.sha256, "rendered", RENDERER_VERSION
    return r


def mask_recipient(v: str | None) -> str:
    if not v:
        return "unknown"
    if "@" in v:
        n, d = v.split("@", 1)
        return n[:1] + "***@" + d
    return v[:3] + "*****" + v[-2:]
