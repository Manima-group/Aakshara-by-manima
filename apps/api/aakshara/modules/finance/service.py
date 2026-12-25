"""Finance domain services. All functions run inside the caller's tenant-scoped transaction.

Invariants (V4-12): journals balance per currency (DB trigger), posted lines append-only, allocations
never exceed collectible (row locks + CHECK), refunds never exceed refundable, provider events unique,
receipts numbered once inside the posting transaction.
"""
from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from aakshara.core.clock import institution_today

from ...core.errors import Conflict, NotFound, Unprocessable
from ...core.models import NumberingSequence
from .models import (
    Allocation,
    FeeHead,
    FiscalPeriod,
    Installment,
    InstallmentPlan,
    Invoice,
    InvoiceLine,
    Journal,
    JournalLine,
    LedgerAccount,
    Payment,
    PaymentOrder,
)

CHART = [
    ("1100", "Cash on hand", "asset"), ("1110", "Bank account", "asset"), ("1120", "Payment gateway clearing", "asset"),
    ("1130", "Cheques in clearing", "asset"), ("1140", "Lender disbursement clearing", "asset"),
    ("1200", "Student fees receivable", "asset"), ("2100", "Student advances / excess credit", "liability"),
    ("2200", "Unmatched receipts suspense", "liability"), ("2300", "Security deposits held", "liability"),
    ("2400", "Payroll payable", "liability"), ("3000", "Opening balance equity", "equity"),
    ("4100", "Tuition fee income", "income"), ("4110", "Admission fee income", "income"),
    ("4120", "Transport fee income", "income"), ("4130", "Hostel fee income", "income"),
    ("4140", "Examination fee income", "income"), ("4150", "Other fee income", "income"),
    ("4200", "Late fee income", "income"), ("5100", "Gateway charges", "expense"), ("5110", "Tax on gateway charges", "expense"),
    ("5200", "Scholarships and concessions", "expense"), ("5300", "Salaries", "expense"),
    ("1150", "Petty cash", "asset"), ("5400", "Petty cash expenses", "expense"),
    ("5410", "Petty cash shortage", "expense"), ("5500", "Bad debts written off", "expense"),
]
CLEARING = {"cash": "1100", "cheque": "1130", "transfer": "2200", "online": "1120", "upi_qr": "1120",
            "lender": "1140", "migration": "3000"}


def ensure_chart(db: Session, tenant_id: uuid.UUID) -> None:
    have = set(db.scalars(select(LedgerAccount.code)))
    for code, name, kind in CHART:
        if code not in have:
            db.add(LedgerAccount(tenant_id=tenant_id, code=code, name=name, kind=kind))
    db.flush()


def next_number(db: Session, series: str, prefix: str, *, campus_id: uuid.UUID | None = None, period: str = "",
                padding: int = 6) -> str:
    """Gap-free number allocated under a row lock in the caller's transaction (rolled back with it)."""
    tid = db.info["tenant_id"]
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"num:{tid}:{campus_id}:{series}:{period}"})
    seq = db.scalar(select(NumberingSequence).where(NumberingSequence.series == series, NumberingSequence.period == period,
                                                    NumberingSequence.campus_id.is_(None) if campus_id is None
                                                    else NumberingSequence.campus_id == campus_id).with_for_update())
    if seq is None:
        seq = NumberingSequence(tenant_id=tid, campus_id=campus_id, series=series, period=period, prefix=prefix,
                                next_value=1, padding=padding)
        db.add(seq)
        db.flush()
    n = seq.next_value
    seq.next_value = n + 1
    return f"{seq.prefix}{n:0{seq.padding}d}"


def fiscal_code(d: date) -> str:
    start = d.year if d.month >= 4 else d.year - 1
    return f"FY{start}-{str(start + 1)[2:]}"


def assert_period_open(db: Session, d: date) -> str:
    p = db.scalar(select(FiscalPeriod).where(FiscalPeriod.start_date <= d, FiscalPeriod.end_date >= d))
    if p is None:
        return fiscal_code(d)
    if p.status != "open" and not (p.reopen_until and p.reopen_until >= institution_today()):
        raise Conflict(f"Fiscal period {p.code} is {p.status}", code="period_closed")
    return p.code


def post_journal(db: Session, *, ref: str, lines: list[tuple], memo: str, source_type: str, source_id=None,
                 currency: str = "INR", entry_date: date | None = None, reverses: uuid.UUID | None = None,
                 campus_id=None) -> Journal:
    """lines: (account_code, debit_minor, credit_minor[, student_id]). Idempotent on ref."""
    existing = db.scalar(select(Journal).where(Journal.ref == ref))
    if existing is not None:
        return existing
    lines = [ln for ln in lines if ln[1] or ln[2]]
    if not lines:
        raise Unprocessable("Journal has no lines", code="empty_journal")
    if sum(ln[1] for ln in lines) != sum(ln[2] for ln in lines):
        raise Unprocessable("Journal does not balance", code="unbalanced_journal")
    if any(ln[1] < 0 or ln[2] < 0 for ln in lines):
        raise Unprocessable("Negative journal amount", code="negative_amount")
    entry_date = entry_date or institution_today()
    period = assert_period_open(db, entry_date)
    j = Journal(tenant_id=db.info["tenant_id"], ref=ref, entry_date=entry_date, period=period, memo=memo[:300],
                source_type=source_type, source_id=str(source_id) if source_id else None, reverses_journal_id=reverses,
                campus_id=campus_id)
    db.add(j)
    db.flush()
    for ln in lines:
        db.add(JournalLine(tenant_id=j.tenant_id, journal_id=j.id, account_code=ln[0], debit_minor=ln[1],
                           credit_minor=ln[2], currency=currency, student_id=ln[3] if len(ln) > 3 else None))
    db.flush()
    return j


def reverse_journal(db: Session, journal_id: uuid.UUID, *, ref: str, memo: str) -> Journal:
    orig = db.get(Journal, journal_id)
    if orig is None:
        raise NotFound("Journal not found")
    lines = db.scalars(select(JournalLine).where(JournalLine.journal_id == orig.id)).all()
    cur = lines[0].currency if lines else "INR"
    return post_journal(db, ref=ref, lines=[(ln.account_code, ln.credit_minor, ln.debit_minor, ln.student_id) for ln in lines],
                        memo=memo, source_type="reversal", source_id=orig.id, currency=cur, reverses=orig.id)


def head_account(db: Session, code: str) -> str:
    h = db.scalar(select(FeeHead).where(FeeHead.code == code))
    return h.income_account if h else "4150"


def create_invoice(db: Session, *, student_id, lines: list[dict], source: str, currency: str = "INR", campus_id=None,
                   academic_year_id=None, template_version_id=None, provenance: dict | None = None, number: str | None = None,
                   applicant_ref: str | None = None, credit_account: str | None = None, actor=None) -> Invoice:
    """lines: [{fee_head, description, amount_minor, due_date, priority}] ; posts Dr receivable / Cr income."""
    if not lines or any(int(ln["amount_minor"]) <= 0 for ln in lines):
        raise Unprocessable("Invoice lines must have positive amounts", code="invalid_lines")
    tid = db.info["tenant_id"]
    inv = Invoice(tenant_id=tid, number=number or next_number(db, "INV", "INV-"), student_id=student_id,
                  applicant_ref=applicant_ref, campus_id=campus_id, academic_year_id=academic_year_id,
                  template_version_id=template_version_id, currency=currency, source=source, provenance=provenance or {},
                  due_date=min((ln.get("due_date") for ln in lines if ln.get("due_date")), default=None), created_by=actor)
    db.add(inv)
    db.flush()
    jl = []
    for ln in lines:
        h = db.scalar(select(FeeHead).where(FeeHead.code == ln["fee_head"]))
        il = InvoiceLine(tenant_id=tid, invoice_id=inv.id, student_id=student_id, fee_head=ln["fee_head"],
                         description=ln.get("description") or (h.name if h else ln["fee_head"]),
                         amount_minor=int(ln["amount_minor"]), currency=currency, due_date=ln.get("due_date"),
                         priority=ln.get("priority", h.priority if h else 100))
        db.add(il)
        jl.append((credit_account or (h.income_account if h else "4150"), 0, il.amount_minor, student_id))
    total = sum(int(ln["amount_minor"]) for ln in lines)
    j = post_journal(db, ref=f"inv:{inv.number}", lines=[("1200", total, 0, student_id), *jl], memo=f"Invoice {inv.number}",
                     source_type="invoice", source_id=inv.id, currency=currency, campus_id=campus_id)
    inv.journal_id = j.id
    db.flush()
    return inv


def refresh_invoice_status(db: Session, invoice_ids) -> None:
    for iid in set(invoice_ids):
        inv = db.get(Invoice, iid)
        lines = db.scalars(select(InvoiceLine).where(InvoiceLine.invoice_id == iid)).all()
        for ln in lines:
            ln.status = "paid" if ln.collectible_minor == 0 and ln.status != "cancelled" else ("open" if ln.status != "cancelled" else ln.status)
        due = sum(ln.collectible_minor for ln in lines if ln.status != "cancelled")
        paid = sum(ln.paid_minor for ln in lines)
        inv.status = "paid" if due == 0 else ("partially_paid" if paid > 0 else "open")


def open_lines(db: Session, student_id: uuid.UUID, currency: str, lock: bool = True) -> list[InvoiceLine]:
    stmt = (select(InvoiceLine).where(InvoiceLine.student_id == student_id, InvoiceLine.currency == currency,
                                      InvoiceLine.status == "open", InvoiceLine.disputed.is_(False))
            .order_by(InvoiceLine.due_date.asc().nulls_last(), InvoiceLine.priority, InvoiceLine.created_at, InvoiceLine.id))
    if lock:
        stmt = stmt.with_for_update()
    return [ln for ln in db.scalars(stmt) if ln.collectible_minor > 0]


def plan_allocations(db: Session, student_id: uuid.UUID, amount_minor: int, currency: str,
                     explicit: list[dict] | None = None, lock: bool = True) -> tuple[list[tuple[InvoiceLine, int]], int]:
    """Return [(line, amount)], remainder. Explicit allocations are validated against authoritative lines."""
    if amount_minor <= 0:
        raise Unprocessable("Amount must be positive", code="invalid_amount")
    out: list[tuple[InvoiceLine, int]] = []
    if explicit:
        ids = [uuid.UUID(str(a["invoice_line_id"])) for a in explicit]
        stmt = select(InvoiceLine).where(InvoiceLine.id.in_(ids))
        if lock:
            stmt = stmt.with_for_update()
        lines = {ln.id: ln for ln in db.scalars(stmt)}
        total = 0
        for a in explicit:
            ln = lines.get(uuid.UUID(str(a["invoice_line_id"])))
            amt = int(a["amount_minor"])
            if ln is None or ln.student_id != student_id or ln.currency != currency:
                raise Unprocessable("Invoice line not payable for this student", code="line_invalid")
            if amt <= 0 or amt > ln.collectible_minor:
                raise Unprocessable("Allocation exceeds collectible amount", code="allocation_exceeds_due",
                                    details={"invoice_line_id": str(ln.id), "collectible_minor": ln.collectible_minor})
            out.append((ln, amt))
            total += amt
        if total > amount_minor:
            raise Unprocessable("Allocations exceed payment amount", code="allocation_exceeds_payment")
        return out, amount_minor - total
    remaining = amount_minor
    for ln in open_lines(db, student_id, currency, lock=lock):
        if remaining == 0:
            break
        amt = min(ln.collectible_minor, remaining)
        out.append((ln, amt))
        remaining -= amt
    return out, remaining


def apply_to_installments(db: Session, invoice_ids: set, amounts_by_invoice: dict) -> None:
    for iid in invoice_ids:
        plan = db.scalar(select(InstallmentPlan).where(InstallmentPlan.invoice_id == iid,
                                                       InstallmentPlan.status.in_(["active", "paused"])).with_for_update())
        if plan is None:
            continue
        left = amounts_by_invoice.get(iid, 0)
        for inst in db.scalars(select(Installment).where(Installment.plan_id == plan.id).order_by(Installment.seq)):
            if left <= 0:
                break
            due = inst.amount_minor - inst.paid_minor
            if due <= 0:
                continue
            take = min(due, left)
            inst.paid_minor += take
            left -= take
            inst.status = "paid" if inst.paid_minor == inst.amount_minor else inst.status
        if all(i.status in ("paid", "waived") for i in db.scalars(select(Installment).where(Installment.plan_id == plan.id))):
            plan.status = "completed"


@dataclass
class PostedPayment:
    payment: Payment
    allocations: list[tuple[InvoiceLine, int]]
    receipt: object | None


def post_payment(db: Session, payment: Payment, explicit: list[dict] | None, *, issue_receipt: bool = True,
                 clearing_account: str | None = None) -> PostedPayment:
    """Allocate a verified/captured payment, post the journal and issue the receipt atomically."""
    from ..documents.receipts import issue_receipt as _issue

    allocs, remainder = plan_allocations(db, payment.student_id, payment.amount_minor, payment.currency, explicit)
    by_invoice: dict = {}
    for ln, amt in allocs:
        db.add(Allocation(tenant_id=payment.tenant_id, payment_id=payment.id, invoice_line_id=ln.id, amount_minor=amt))
        ln.paid_minor += amt
        by_invoice[ln.invoice_id] = by_invoice.get(ln.invoice_id, 0) + amt
    payment.unallocated_minor = remainder
    allocated = payment.amount_minor - remainder
    account = clearing_account or CLEARING.get(payment.mode, "1120")
    j = post_journal(db, ref=f"pay:{payment.id}", lines=[(account, payment.amount_minor, 0, payment.student_id),
                                                         ("1200", 0, allocated, payment.student_id),
                                                         ("2100", 0, remainder, payment.student_id)],
                     memo=f"Collection {payment.mode} {payment.reference or ''}".strip(), source_type="payment",
                     source_id=payment.id, currency=payment.currency, campus_id=payment.campus_id)
    payment.journal_id = j.id
    db.flush()
    refresh_invoice_status(db, by_invoice.keys())
    apply_to_installments(db, set(by_invoice), by_invoice)
    receipt = _issue(db, payment, allocs) if issue_receipt else None
    return PostedPayment(payment, allocs, receipt)


def student_balance(db: Session, student_id: uuid.UUID) -> dict:
    lines = db.scalars(select(InvoiceLine).where(InvoiceLine.student_id == student_id, InvoiceLine.status != "cancelled")).all()
    today = institution_today()
    advance = db.scalar(select(func.coalesce(func.sum(Payment.unallocated_minor), 0)).where(
        Payment.student_id == student_id, Payment.status == "captured")) or 0
    return {
        "assessed_minor": sum(ln.amount_minor for ln in lines),
        "concession_minor": sum(ln.concession_minor for ln in lines),
        "paid_minor": sum(ln.paid_minor for ln in lines),
        "refunded_minor": sum(ln.refunded_minor for ln in lines),
        "due_minor": sum(ln.collectible_minor for ln in lines),
        "overdue_minor": sum(ln.collectible_minor for ln in lines if ln.due_date and ln.due_date < today),
        "advance_minor": int(advance),
        "currency": lines[0].currency if lines else "INR",
        "definitions": {"due": "assessed - concession - paid - refunded (refunded = cancelled service, not reopened)",
                        "advance": "verified collections not yet allocated to dues"},
    }


def order_number(db: Session) -> str:
    return next_number(db, "ORD", "ORD-")


def payment_order_for(db: Session, provider: str, account: str, provider_order_id: str | None) -> PaymentOrder | None:
    if not provider_order_id:
        return None
    return db.scalar(select(PaymentOrder).where(PaymentOrder.provider == provider, PaymentOrder.provider_account == account,
                                                PaymentOrder.provider_order_id == provider_order_id).with_for_update())


def amount_in_words(minor: int, currency: str = "INR") -> str:
    rupees, paise = divmod(int(minor), 100)
    ones = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
            "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
    tens = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]

    def two(n):
        return ones[n] if n < 20 else (tens[n // 10] + (" " + ones[n % 10] if n % 10 else ""))

    def three(n):
        h, r = divmod(n, 100)
        return ((ones[h] + " Hundred" + (" " if r else "")) if h else "") + (two(r) if r else "")

    if rupees == 0:
        words = "Zero"
    else:
        parts = []
        crore, rest = divmod(rupees, 10_000_000)
        lakh, rest = divmod(rest, 100_000)
        thousand, rest = divmod(rest, 1000)
        if crore:
            parts.append(three(crore) + " Crore")
        if lakh:
            parts.append(two(lakh) + " Lakh")
        if thousand:
            parts.append(two(thousand) + " Thousand")
        if rest:
            parts.append(three(rest))
        words = " ".join(parts)
    unit = "Rupees" if currency == "INR" else currency
    return f"{unit} {words}" + (f" and {two(paise)} Paise" if paise else "") + " Only"


def stable_key(*parts) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:24]


def now() -> datetime:
    return datetime.now(UTC)
