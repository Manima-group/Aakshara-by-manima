"""Receipts and Document Studio (V4-13, Appendix A pp18-23)."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from ...db import TenantModel


class DocumentType(TenantModel):
    __tablename__ = "document_type"
    code: Mapped[str] = mapped_column(String(40))  # fee_receipt|refund_ack|bonafide|transfer_certificate|hall_ticket|report_card|payslip|id_card|...
    name: Mapped[str] = mapped_column(String(120))
    numbering_prefix: Mapped[str] = mapped_column(String(20))
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=True)
    allowed_fields: Mapped[list] = mapped_column(JSON, default=list)
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class DocumentTemplate(TenantModel):
    __tablename__ = "document_template"
    doc_type: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    campus_id: Mapped[uuid.UUID | None]
    language: Mapped[str] = mapped_column(String(10), default="en")
    page_size: Mapped[str] = mapped_column(String(10), default="A4")  # A4|A5|80mm|58mm


class DocumentTemplateVersion(TenantModel):
    __tablename__ = "document_template_version"
    template_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("document_template.id"), index=True)
    version_no: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|approved|published|retired
    schema: Mapped[dict] = mapped_column(JSON)  # structured blocks only; validated, no HTML/JS
    approved_by: Mapped[uuid.UUID | None]
    published_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("tenant_id", "template_id", "version_no"),)


class Receipt(TenantModel):
    """Immutable fee receipt. number/snapshot/amount/template cannot change after insert (DB trigger)."""

    __tablename__ = "receipt"
    number: Mapped[str] = mapped_column(String(40))
    campus_id: Mapped[uuid.UUID | None]
    payment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payment.id"))
    student_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("student.id"), index=True)
    amount_minor: Mapped[int]
    currency: Mapped[str] = mapped_column(String(3))
    snapshot: Mapped[dict] = mapped_column(JSON)
    template_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("document_template_version.id"))
    verification_token: Mapped[str] = mapped_column(String(64), unique=True)
    financial_status: Mapped[str] = mapped_column(String(20), default="valid")  # valid|cancelled|superseded|reversed
    render_status: Mapped[str] = mapped_column(String(20), default="render_pending")  # render_pending|rendered|render_failed
    render_attempts: Mapped[int] = mapped_column(default=0)
    file_id: Mapped[uuid.UUID | None]
    checksum: Mapped[str | None] = mapped_column(String(64))
    renderer_version: Mapped[str | None] = mapped_column(String(20))
    corrects_receipt_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("receipt.id"))
    status_reason: Mapped[str | None] = mapped_column(Text)
    print_count: Mapped[int] = mapped_column(default=0)
    # cancellation is maker-checker (V4-12.02.02): one person asks with a reason, a different person cancels
    cancel_requested_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    cancel_requested_at: Mapped[datetime | None]
    cancel_request_reason: Mapped[str | None] = mapped_column(String(500))
    __table_args__ = (UniqueConstraint("tenant_id", "number"),
                      # exactly one receipt per verified collection event (T-04)
                      Index("uq_receipt_payment", "tenant_id", "payment_id", unique=True,
                            postgresql_where=text("corrects_receipt_id IS NULL")))


class DocumentIssue(TenantModel):
    __tablename__ = "document_issue"
    doc_type: Mapped[str] = mapped_column(String(40))
    number: Mapped[str | None] = mapped_column(String(40))
    subject_type: Mapped[str] = mapped_column(String(30))
    subject_id: Mapped[uuid.UUID]
    template_version_id: Mapped[uuid.UUID | None]
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|approved|issued|revoked|replaced|rejected
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    snapshot: Mapped[dict | None] = mapped_column(JSON)
    verification_token: Mapped[str | None] = mapped_column(String(64), unique=True)
    file_id: Mapped[uuid.UUID | None]
    checksum: Mapped[str | None] = mapped_column(String(64))
    render_status: Mapped[str | None] = mapped_column(String(20))
    approved_by: Mapped[uuid.UUID | None]
    replaces_id: Mapped[uuid.UUID | None]
    reason: Mapped[str | None] = mapped_column(Text)
    source_key: Mapped[str | None] = mapped_column(String(200))
    __table_args__ = (UniqueConstraint("tenant_id", "number"), UniqueConstraint("tenant_id", "source_key"),
                      Index("ix_document_issue_subject", "tenant_id", "subject_type", "subject_id"))


class DeliveryAttempt(TenantModel):
    __tablename__ = "delivery_attempt"
    target_type: Mapped[str] = mapped_column(String(20))  # receipt|document
    target_id: Mapped[uuid.UUID] = mapped_column(index=True)
    channel: Mapped[str] = mapped_column(String(20))  # whatsapp|email|sms_link|in_app
    recipient_masked: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|submitted|sent|delivered|read|failed|suppressed|retry_exhausted
    attempts: Mapped[int] = mapped_column(default=0)
    provider_message_id: Mapped[str | None] = mapped_column(String(120))
    failure_reason: Mapped[str | None] = mapped_column(Text)
    sandbox: Mapped[bool] = mapped_column(Boolean, default=True)
    requested_by: Mapped[uuid.UUID | None]


class PrintRequest(TenantModel):
    __tablename__ = "print_request"
    target_type: Mapped[str] = mapped_column(String(20))
    target_id: Mapped[uuid.UUID]
    copy_kind: Mapped[str] = mapped_column(String(20))  # original|duplicate|office|parent
    layout: Mapped[str] = mapped_column(String(10), default="A4")


class BulkJobItem(TenantModel):
    __tablename__ = "bulk_job_item"
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("job.id"), index=True)
    subject_id: Mapped[uuid.UUID]
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|succeeded|failed
    error: Mapped[str | None] = mapped_column(Text)
    issue_id: Mapped[uuid.UUID | None]
    attempts: Mapped[int] = mapped_column(default=0)
