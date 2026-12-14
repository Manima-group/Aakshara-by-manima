"""Manima SaaS billing. A separate ledger from institution student-fee accounting (V4-05, V4-28)."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ...db import PlatformModel


class SaasInvoice(PlatformModel):
    __tablename__ = "saas_invoice"
    __rls__ = "config"
    number: Mapped[str] = mapped_column(String(40), unique=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"), index=True)
    subscription_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("subscription.id"))
    period_start: Mapped[datetime | None]
    period_end: Mapped[datetime | None]
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    subtotal_minor: Mapped[int] = mapped_column(default=0)
    tax_minor: Mapped[int] = mapped_column(default=0)
    total_minor: Mapped[int] = mapped_column(default=0)
    paid_minor: Mapped[int] = mapped_column(default=0)
    credited_minor: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(20), default="issued")  # draft|issued|partially_paid|paid|void
    due_at: Mapped[datetime | None]
    kind: Mapped[str] = mapped_column(String(20), default="subscription")  # subscription|proration|service|migration
    __table_args__ = (CheckConstraint("total_minor >= 0", name="total_nonneg"),
                      CheckConstraint("paid_minor + credited_minor <= total_minor", name="not_overpaid"))


class SaasInvoiceLine(PlatformModel):
    __tablename__ = "saas_invoice_line"
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("saas_invoice.id"), index=True)
    description: Mapped[str] = mapped_column(String(300))
    quantity: Mapped[int] = mapped_column(default=1)
    unit_minor: Mapped[int]
    amount_minor: Mapped[int]


class SaasPayment(PlatformModel):
    __tablename__ = "saas_payment"
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("saas_invoice.id"), index=True)
    provider: Mapped[str] = mapped_column(String(40))
    provider_account: Mapped[str] = mapped_column(String(80))
    provider_payment_id: Mapped[str] = mapped_column(String(120))
    amount_minor: Mapped[int]
    currency: Mapped[str] = mapped_column(String(3))
    status: Mapped[str] = mapped_column(String(20))  # captured|failed|refunded
    receipt_number: Mapped[str | None] = mapped_column(String(40), unique=True)
    __table_args__ = (UniqueConstraint("provider", "provider_account", "provider_payment_id"),)


class SaasCreditNote(PlatformModel):
    __tablename__ = "saas_credit_note"
    number: Mapped[str] = mapped_column(String(40), unique=True)
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("saas_invoice.id"))
    amount_minor: Mapped[int]
    reason: Mapped[str] = mapped_column(Text)
    approved_by: Mapped[uuid.UUID | None]


class SaasLedgerEntry(PlatformModel):
    """Manima's own double-entry ledger lines (never shared with tenant journals)."""

    __tablename__ = "saas_ledger_entry"
    __rls__ = "platform_only"
    journal_ref: Mapped[str] = mapped_column(String(80), index=True)
    account: Mapped[str] = mapped_column(String(60))  # saas_receivable|saas_revenue|saas_clearing|saas_tax|saas_credit
    debit_minor: Mapped[int] = mapped_column(default=0)
    credit_minor: Mapped[int] = mapped_column(default=0)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    tenant_id: Mapped[uuid.UUID | None]
    memo: Mapped[str | None] = mapped_column(String(300))


class SaasProviderEvent(PlatformModel):
    __tablename__ = "saas_provider_event"
    provider: Mapped[str] = mapped_column(String(40))
    provider_account: Mapped[str] = mapped_column(String(80))
    event_id: Mapped[str] = mapped_column(String(120))
    event_type: Mapped[str] = mapped_column(String(80))
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="received")
    __table_args__ = (UniqueConstraint("provider", "provider_account", "event_id"),)


class PlatformSequence(PlatformModel):
    __tablename__ = "platform_sequence"
    series: Mapped[str] = mapped_column(String(40), unique=True)
    prefix: Mapped[str] = mapped_column(String(20))
    next_value: Mapped[int] = mapped_column(default=1)


class CrmLead(PlatformModel):
    __tablename__ = "crm_lead"
    __rls__ = "platform_only"
    institution_name: Mapped[str] = mapped_column(String(200))
    institution_type: Mapped[str] = mapped_column(String(20))  # school|college
    size_students: Mapped[int | None]
    source: Mapped[str] = mapped_column(String(40), default="website")
    stage: Mapped[str] = mapped_column(String(30), default="new")  # new|contacted|demo|quotation|proposal|won|lost
    owner_user_id: Mapped[uuid.UUID | None]
    reseller_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    contact_name: Mapped[str | None] = mapped_column(String(200))
    contact_email: Mapped[str | None] = mapped_column(String(254))
    contact_phone: Mapped[str | None] = mapped_column(String(32))
    city: Mapped[str | None] = mapped_column(String(100))
    message: Mapped[str | None] = mapped_column(Text)
    lost_reason: Mapped[str | None] = mapped_column(Text)
    consent_contact: Mapped[bool] = mapped_column(default=False)
    verified: Mapped[bool] = mapped_column(default=False)
    tenant_id: Mapped[uuid.UUID | None]
    next_follow_up: Mapped[datetime | None]
    activities: Mapped[list] = mapped_column(JSON, default=list)


class SupportCase(PlatformModel):
    __tablename__ = "support_case"
    __rls__ = "usage"
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"), index=True)
    subject: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(40))
    priority: Mapped[str] = mapped_column(String(10), default="p3")
    status: Mapped[str] = mapped_column(String(20), default="open")
    sla_due_at: Mapped[datetime | None]
    assigned_to: Mapped[uuid.UUID | None]
    opened_by: Mapped[uuid.UUID | None]
    thread: Mapped[list] = mapped_column(JSON, default=list)
