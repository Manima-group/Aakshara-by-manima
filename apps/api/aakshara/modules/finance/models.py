"""Institution student-fee finance (V4-11, V4-12, V4-28, Appendix A pp6-9).

Money is always integer minor units + ISO currency. Posted journals/lines are append-only; balance
per journal per currency is enforced by a deferred constraint trigger (migration 0003).
This ledger is completely separate from Manima SaaS billing (modules/billing).
"""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from ...db import PlatformModel, TenantModel

# ---------------- configuration ----------------


class LedgerAccount(TenantModel):
    __tablename__ = "ledger_account"
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20))  # asset|liability|income|expense|equity
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class FeeHead(TenantModel):
    __tablename__ = "fee_head"
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(30), default="tuition")  # tuition|admission|exam|transport|hostel|library|lab|canteen|event|deposit|misc
    income_account: Mapped[str] = mapped_column(String(20), default="4100")
    refundable: Mapped[bool] = mapped_column(Boolean, default=False)
    priority: Mapped[int] = mapped_column(default=100)  # allocation priority (lower first)
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class FeeTemplate(TenantModel):
    __tablename__ = "fee_template"
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(200))
    campus_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campus.id"))
    academic_year_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("academic_year.id"))
    grade_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("grade.id"))
    program_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("program.id"))
    term: Mapped[str | None] = mapped_column(String(40))
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class FeeTemplateVersion(TenantModel):
    __tablename__ = "fee_template_version"
    template_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fee_template.id"))
    version_no: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|published|retired
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    lines: Mapped[list] = mapped_column(JSON)  # [{fee_head, amount_minor, due_date}]
    published_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("tenant_id", "template_id", "version_no"),)


# ---------------- receivables ----------------


class Invoice(TenantModel):
    __tablename__ = "fee_invoice"
    number: Mapped[str] = mapped_column(String(40))
    student_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("student.id"), index=True)
    applicant_ref: Mapped[str | None] = mapped_column(String(120))  # pre-admission fees (no student yet)
    campus_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campus.id"))
    academic_year_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("academic_year.id"))
    template_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("fee_template_version.id"))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|partially_paid|paid|cancelled
    source: Mapped[str] = mapped_column(String(20), default="assessment")  # assessment|charge|admission|migration|late_fee
    provenance: Mapped[dict] = mapped_column(JSON, default=dict)
    due_date: Mapped[date | None] = mapped_column(Date)
    journal_id: Mapped[uuid.UUID | None]
    __table_args__ = (
        UniqueConstraint("tenant_id", "number"),
        # one assessment invoice per student per template version (rerun-safe)
        Index("uq_invoice_assessment", "tenant_id", "student_id", "template_version_id", unique=True,
              postgresql_where=text("source = 'assessment' AND template_version_id IS NOT NULL")),
    )


class InvoiceLine(TenantModel):
    __tablename__ = "fee_invoice_line"
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fee_invoice.id"), index=True)
    student_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("student.id"), index=True)
    fee_head: Mapped[str] = mapped_column(String(30))
    description: Mapped[str] = mapped_column(String(200))
    amount_minor: Mapped[int]
    concession_minor: Mapped[int] = mapped_column(default=0)
    paid_minor: Mapped[int] = mapped_column(default=0)
    refunded_minor: Mapped[int] = mapped_column(default=0)  # refunds of collected fees (service cancelled)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    due_date: Mapped[date | None] = mapped_column(Date)
    priority: Mapped[int] = mapped_column(default=100)
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|paid|cancelled
    disputed: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (
        CheckConstraint("amount_minor >= 0", name="amount_nonneg"),
        CheckConstraint("concession_minor >= 0 AND paid_minor >= 0 AND refunded_minor >= 0", name="parts_nonneg"),
        # allocations can never exceed collectible amount (DB-level guard in addition to service locks)
        CheckConstraint("concession_minor + paid_minor + refunded_minor <= amount_minor", name="not_over_collected"),
    )

    @property
    def collectible_minor(self) -> int:
        return self.amount_minor - self.concession_minor - self.paid_minor - self.refunded_minor


class Concession(TenantModel):
    __tablename__ = "fee_concession"
    invoice_line_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fee_invoice_line.id"))
    kind: Mapped[str] = mapped_column(String(20))  # scholarship|sibling|staff|merit|waiver|hardship
    amount_minor: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default="requested")  # requested|approved|rejected
    reason: Mapped[str] = mapped_column(Text)
    decided_by: Mapped[uuid.UUID | None]
    journal_id: Mapped[uuid.UUID | None]
    __table_args__ = (CheckConstraint("amount_minor > 0", name="positive"),)


class FeeQuotation(TenantModel):
    __tablename__ = "fee_quotation"
    number: Mapped[str] = mapped_column(String(40))
    template_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fee_template_version.id"))
    applicant_ref: Mapped[str] = mapped_column(String(120))
    total_minor: Mapped[int]
    currency: Mapped[str] = mapped_column(String(3))
    lines: Mapped[list] = mapped_column(JSON)
    expires_at: Mapped[datetime]
    accepted_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("tenant_id", "number"),)


# ---------------- ledger ----------------


class Journal(TenantModel):
    __tablename__ = "journal"
    ref: Mapped[str] = mapped_column(String(120))
    entry_date: Mapped[date] = mapped_column(Date)
    period: Mapped[str] = mapped_column(String(20))
    memo: Mapped[str] = mapped_column(String(300))
    source_type: Mapped[str] = mapped_column(String(40))
    source_id: Mapped[str | None] = mapped_column(String(80))
    reverses_journal_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("journal.id"))
    campus_id: Mapped[uuid.UUID | None]
    __table_args__ = (UniqueConstraint("tenant_id", "ref"),)


class JournalLine(TenantModel):
    __tablename__ = "journal_line"
    journal_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("journal.id"), index=True)
    account_code: Mapped[str] = mapped_column(String(20))
    debit_minor: Mapped[int] = mapped_column(default=0)
    credit_minor: Mapped[int] = mapped_column(default=0)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    student_id: Mapped[uuid.UUID | None]
    __table_args__ = (
        CheckConstraint("debit_minor >= 0 AND credit_minor >= 0 AND (debit_minor = 0) <> (credit_minor = 0)",
                        name="one_sided"),
    )


class ManualJournalRequest(TenantModel):
    """Maker-checker manual journals; posted only when a different user approves."""

    __tablename__ = "manual_journal_request"
    memo: Mapped[str] = mapped_column(String(300))
    lines: Mapped[list] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="requested")
    decided_by: Mapped[uuid.UUID | None]
    journal_id: Mapped[uuid.UUID | None]


class FiscalPeriod(TenantModel):
    __tablename__ = "fiscal_period"
    code: Mapped[str] = mapped_column(String(20))  # e.g. FY2026-27
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|closed|locked
    reopen_until: Mapped[date | None] = mapped_column(Date)
    closed_by: Mapped[uuid.UUID | None]
    checklist: Mapped[dict] = mapped_column(JSON, default=dict)
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


# ---------------- collections ----------------


class PaymentOrder(TenantModel):
    __tablename__ = "payment_order"
    number: Mapped[str] = mapped_column(String(40))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    created_for_user_id: Mapped[uuid.UUID | None]
    amount_minor: Mapped[int]
    currency: Mapped[str] = mapped_column(String(3))
    allocations: Mapped[list] = mapped_column(JSON)  # [{invoice_line_id, amount_minor}]
    status: Mapped[str] = mapped_column(String(20), default="created")  # created|pending|paid|failed|expired|cancelled
    provider: Mapped[str] = mapped_column(String(30))
    provider_account: Mapped[str] = mapped_column(String(80))
    provider_order_id: Mapped[str | None] = mapped_column(String(120))
    checkout_url: Mapped[str | None] = mapped_column(String(500))
    channel: Mapped[str] = mapped_column(String(20), default="checkout")  # checkout|qr|link
    expires_at: Mapped[datetime]
    __table_args__ = (UniqueConstraint("tenant_id", "number"),
                      UniqueConstraint("tenant_id", "provider", "provider_account", "provider_order_id"),
                      CheckConstraint("amount_minor > 0", name="positive"))


class CashierShift(TenantModel):
    __tablename__ = "cashier_shift"
    counter: Mapped[str] = mapped_column(String(40))
    campus_id: Mapped[uuid.UUID | None]
    user_id: Mapped[uuid.UUID]
    opening_float_minor: Mapped[int] = mapped_column(default=0)
    expected_cash_minor: Mapped[int] = mapped_column(default=0)
    counted_cash_minor: Mapped[int | None]
    variance_minor: Mapped[int | None]
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|closed|approved
    closed_at: Mapped[datetime | None]
    approved_by: Mapped[uuid.UUID | None]
    note: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (Index("uq_cashier_open_shift", "tenant_id", "user_id", unique=True,
                            postgresql_where=text("status = 'open'")),)


class Payment(TenantModel):
    __tablename__ = "payment"
    order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("payment_order.id"))
    student_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("student.id"), index=True)
    campus_id: Mapped[uuid.UUID | None]
    mode: Mapped[str] = mapped_column(String(20))  # online|upi_qr|cash|cheque|transfer|lender|migration
    status: Mapped[str] = mapped_column(String(20))  # initiated|authorized|captured|pending_clearance|failed|reversed|disputed
    amount_minor: Mapped[int]
    unallocated_minor: Mapped[int] = mapped_column(default=0)  # advance / excess credit
    refunded_minor: Mapped[int] = mapped_column(default=0)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    provider: Mapped[str | None] = mapped_column(String(30))
    provider_account: Mapped[str | None] = mapped_column(String(80))
    provider_payment_id: Mapped[str | None] = mapped_column(String(120))
    reference: Mapped[str | None] = mapped_column(String(120))  # cheque no / UTR / bank ref
    tender_group: Mapped[str | None] = mapped_column(String(60))  # split tender grouping
    intended_allocations: Mapped[list | None] = mapped_column(JSON)  # held until cheque clears
    cashier_shift_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cashier_shift.id"))
    journal_id: Mapped[uuid.UUID | None]
    captured_at: Mapped[datetime | None]
    settled: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (
        Index("uq_payment_provider", "tenant_id", "provider", "provider_account", "provider_payment_id", unique=True,
              postgresql_where=text("provider_payment_id IS NOT NULL")),
        CheckConstraint("amount_minor > 0", name="positive"),
        CheckConstraint("refunded_minor <= amount_minor", name="refund_cap"),
    )


class Allocation(TenantModel):
    __tablename__ = "payment_allocation"
    payment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payment.id"), index=True)
    invoice_line_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fee_invoice_line.id"), index=True)
    amount_minor: Mapped[int]
    reversed: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (CheckConstraint("amount_minor > 0", name="positive"),)


class ProviderAccount(PlatformModel):
    """Maps provider callback account refs to tenants (looked up before tenant context exists)."""

    __tablename__ = "payment_provider_account"
    __rls__ = "config"
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"), index=True)
    provider: Mapped[str] = mapped_column(String(30))
    account_ref: Mapped[str] = mapped_column(String(80))
    mode: Mapped[str] = mapped_column(String(10), default="sandbox")  # sandbox|live
    secret_ref: Mapped[str | None] = mapped_column(String(200))  # env:NAME / secretsmanager ARN; never the secret
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (UniqueConstraint("provider", "account_ref"),)


class ProviderEvent(TenantModel):
    __tablename__ = "provider_event"
    provider: Mapped[str] = mapped_column(String(30))
    provider_account: Mapped[str] = mapped_column(String(80))
    external_event_id: Mapped[str] = mapped_column(String(120))
    event_type: Mapped[str] = mapped_column(String(60))
    payload: Mapped[dict] = mapped_column(JSON)
    signature_verified: Mapped[bool] = mapped_column(Boolean)
    status: Mapped[str] = mapped_column(String(20), default="received")  # received|processed|ignored|flagged|parked|failed
    detail: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (UniqueConstraint("tenant_id", "provider_account", "external_event_id"),)


class Refund(TenantModel):
    __tablename__ = "refund"
    payment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payment.id"), index=True)
    amount_minor: Mapped[int]
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    source: Mapped[str] = mapped_column(String(20), default="allocated")  # allocated|advance
    invoice_line_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("fee_invoice_line.id"))
    status: Mapped[str] = mapped_column(String(20), default="requested")  # requested|approved|submitted|succeeded|failed|rejected
    reason: Mapped[str] = mapped_column(Text)
    approved_by: Mapped[uuid.UUID | None]
    provider_refund_id: Mapped[str | None] = mapped_column(String(120))
    journal_id: Mapped[uuid.UUID | None]
    acknowledgement_no: Mapped[str | None] = mapped_column(String(40))
    version: Mapped[int] = mapped_column(default=1)
    __table_args__ = (CheckConstraint("amount_minor > 0", name="positive"),)


class Chargeback(TenantModel):
    __tablename__ = "chargeback"
    payment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payment.id"))
    amount_minor: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|won|lost
    provider_ref: Mapped[str | None] = mapped_column(String(120))
    journal_id: Mapped[uuid.UUID | None]


class Settlement(TenantModel):
    __tablename__ = "settlement"
    provider: Mapped[str] = mapped_column(String(30))
    provider_account: Mapped[str] = mapped_column(String(80))
    settlement_ref: Mapped[str] = mapped_column(String(120))
    gross_minor: Mapped[int]
    fee_minor: Mapped[int] = mapped_column(default=0)
    tax_minor: Mapped[int] = mapped_column(default=0)
    net_minor: Mapped[int]
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    settled_on: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="imported")  # imported|matched|exception
    journal_id: Mapped[uuid.UUID | None]
    __table_args__ = (UniqueConstraint("tenant_id", "provider_account", "settlement_ref"),
                      CheckConstraint("gross_minor - fee_minor - tax_minor = net_minor", name="net_consistent"))


class ReconciliationMatch(TenantModel):
    __tablename__ = "reconciliation_match"
    settlement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("settlement.id"))
    payment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("payment.id"))
    provider_payment_id: Mapped[str] = mapped_column(String(120))
    amount_minor: Mapped[int]
    status: Mapped[str] = mapped_column(String(20))  # matched|unmatched|amount_mismatch
    __table_args__ = (UniqueConstraint("tenant_id", "settlement_id", "provider_payment_id"),)


class BankStatementLine(TenantModel):
    __tablename__ = "bank_statement_line"
    bank_ref: Mapped[str] = mapped_column(String(120))
    amount_minor: Mapped[int]
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    value_date: Mapped[date] = mapped_column(Date)
    narration: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(20), default="suspense")  # suspense|matched
    matched_payment_id: Mapped[uuid.UUID | None]
    journal_id: Mapped[uuid.UUID | None]
    __table_args__ = (UniqueConstraint("tenant_id", "bank_ref"),)


# ---------------- Flex, mandates, credit ----------------


class InstallmentPlan(TenantModel):
    __tablename__ = "installment_plan"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fee_invoice.id"))
    total_minor: Mapped[int]
    deposit_minor: Mapped[int]
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    status: Mapped[str] = mapped_column(String(20), default="active")  # active|completed|cancelled|paused
    version: Mapped[int] = mapped_column(default=1)
    terms: Mapped[dict] = mapped_column(JSON, default=dict)
    __table_args__ = (Index("uq_plan_active_invoice", "tenant_id", "invoice_id", unique=True,
                            postgresql_where=text("status IN ('active','paused')")),)


class Installment(TenantModel):
    __tablename__ = "installment"
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("installment_plan.id"), index=True)
    seq: Mapped[int]
    due_date: Mapped[date] = mapped_column(Date)
    amount_minor: Mapped[int]
    paid_minor: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(20), default="scheduled")  # scheduled|due|processing|paid|failed|overdue|waived
    __table_args__ = (UniqueConstraint("tenant_id", "plan_id", "seq"),)


class Mandate(TenantModel):
    __tablename__ = "mandate"
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("installment_plan.id"))
    provider: Mapped[str] = mapped_column(String(30))
    kind: Mapped[str] = mapped_column(String(20))  # upi_autopay|enach
    max_amount_minor: Mapped[int]
    status: Mapped[str] = mapped_column(String(30), default="draft")  # draft|authorization_pending|active|paused|revoked|expired|failed
    provider_mandate_id: Mapped[str | None] = mapped_column(String(120))
    consent_ref: Mapped[uuid.UUID | None]


class CreditApplication(TenantModel):
    __tablename__ = "credit_application"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    lender: Mapped[str] = mapped_column(String(60))
    amount_minor: Mapped[int]
    status: Mapped[str] = mapped_column(String(30), default="started")  # started|submitted|agreement_signed|approved|rejected|expired|cancelled|disbursed
    lender_ref: Mapped[str | None] = mapped_column(String(120))


class Disbursement(TenantModel):
    __tablename__ = "disbursement"
    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("credit_application.id"))
    amount_minor: Mapped[int]
    reference: Mapped[str] = mapped_column(String(120))
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    payment_id: Mapped[uuid.UUID | None]
    __table_args__ = (UniqueConstraint("tenant_id", "reference"),)


class FeeImportBatch(TenantModel):
    """Fee dues imported from a spreadsheet (gap build 2026-12-24). Staged by one person, posted to the ledger by a
    different person with finance.invoice.approve. Rows are validated at staging and frozen in the batch."""

    __tablename__ = "fee_import_batch"
    number: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20), default="staged")  # staged|posted|cancelled
    note: Mapped[str | None] = mapped_column(String(500))
    rows: Mapped[list] = mapped_column(JSON, default=list)
    row_count: Mapped[int] = mapped_column(default=0)
    student_count: Mapped[int] = mapped_column(default=0)
    total_minor: Mapped[int] = mapped_column(default=0)
    file_sha256: Mapped[str] = mapped_column(String(64))
    posted_by: Mapped[uuid.UUID | None]
    posted_at: Mapped[datetime | None]
    invoice_count: Mapped[int] = mapped_column(default=0)
    __table_args__ = (UniqueConstraint("tenant_id", "number"),)


class Budget(TenantModel):
    """Spending budget for one head in one financial year (D-BUDGET-01). Purchase requests that would take committed
    spend above the budget, or a single request above the approval limit, need finance.budget.approve."""

    __tablename__ = "budget"
    fiscal_year: Mapped[str] = mapped_column(String(9))  # "2026-27"
    head: Mapped[str] = mapped_column(String(120))
    amount_minor: Mapped[int]
    approval_limit_minor: Mapped[int | None]
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    __table_args__ = (UniqueConstraint("tenant_id", "fiscal_year", "head"),)


class ApprovalLimit(TenantModel):
    """Per-institution monetary limit for a role and an action (V4-12.02.03). No rows = only the owner approves."""

    __tablename__ = "finance_approval_limit"
    action: Mapped[str] = mapped_column(String(30))  # write_off|petty_cash_replenish
    role: Mapped[str] = mapped_column(String(40))
    max_minor: Mapped[int] = mapped_column(BigInteger)
    __table_args__ = (UniqueConstraint("tenant_id", "action", "role"),)


class WriteOff(TenantModel):
    """Debt write-off (V4-12.02.05): evidence + reason, decided by a different person within their limit."""

    __tablename__ = "fee_write_off"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    invoice_line_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fee_invoice_line.id"))
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    reason: Mapped[str] = mapped_column(Text)
    evidence_file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stored_file.id"))
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|approved|rejected
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None]
    journal_id: Mapped[uuid.UUID | None]


class PettyCashEntry(TenantModel):
    """Petty cash book (V4-12.02.05). Expenses need a voucher; replenishment states the counted cash and is decided by
    a different person within their limit; a variance is posted as a shortage on approval."""

    __tablename__ = "petty_cash_entry"
    kind: Mapped[str] = mapped_column(String(20))  # expense|replenish
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    description: Mapped[str] = mapped_column(String(500))
    evidence_file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stored_file.id"))
    counted_minor: Mapped[int | None] = mapped_column(BigInteger)
    variance_minor: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(20), default="posted")  # posted|pending|approved|rejected
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    journal_id: Mapped[uuid.UUID | None]
