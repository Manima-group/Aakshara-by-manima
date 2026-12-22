"""Manima subscription billing: quote > order > subscription > invoice > payment > receipt/credit note."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...core.errors import Conflict, NotFound, Unprocessable
from ..entitlements.models import PlanVersion, Subscription
from ..tenancy.models import Tenant
from .models import (
    PlatformSequence,
    SaasCreditNote,
    SaasInvoice,
    SaasInvoiceLine,
    SaasLedgerEntry,
    SaasPayment,
)

GRACE_DAYS = 7  # default policy; a signed contract may set another (V4-05.02.06)


def next_number(db: Session, series: str, prefix: str) -> str:
    seq = db.scalar(select(PlatformSequence).where(PlatformSequence.series == series).with_for_update())
    if seq is None:
        seq = PlatformSequence(series=series, prefix=prefix, next_value=1)
        db.add(seq)
        db.flush()
        seq = db.scalar(select(PlatformSequence).where(PlatformSequence.series == series).with_for_update())
    n = seq.next_value
    seq.next_value += 1
    return f"{seq.prefix}{n:06d}"


def post(db: Session, ref: str, lines: list[tuple[str, int, int]], tenant_id, memo: str) -> None:
    dr = sum(x[1] for x in lines)
    cr = sum(x[2] for x in lines)
    if dr != cr:
        raise Unprocessable("Unbalanced SaaS journal", code="unbalanced_journal")
    for acct, d, c in lines:
        db.add(SaasLedgerEntry(journal_ref=ref, account=acct, debit_minor=d, credit_minor=c, tenant_id=tenant_id, memo=memo))


def amount_for(pv: PlanVersion, quantity: int) -> int:
    return pv.price_minor * (quantity if pv.billing_unit != "flat" else 1)


def issue_invoice(db: Session, sub: Subscription, *, kind: str = "subscription", lines: list[tuple[str, int, int]] | None = None,
                  tax_bps: int = 0, at: datetime | None = None) -> SaasInvoice:
    pv = db.get(PlanVersion, sub.plan_version_id)
    if lines is None:
        lines = [(f"Subscription {sub.current_period_start:%d %b %Y} - {sub.current_period_end:%d %b %Y}",
                  sub.quantity if pv.billing_unit != "flat" else 1, pv.price_minor)]
    subtotal = sum(q * u for _, q, u in lines)
    tax = (subtotal * tax_bps + 5000) // 10000  # finance-approved tax rate is configuration (bps)
    inv = SaasInvoice(number=next_number(db, "saas_invoice", "MAN-INV-"), tenant_id=sub.tenant_id, subscription_id=sub.id,
                      period_start=sub.current_period_start, period_end=sub.current_period_end, currency=pv.currency,
                      subtotal_minor=subtotal, tax_minor=tax, total_minor=subtotal + tax, status="issued",
                      due_at=(at or datetime.now(UTC)) + timedelta(days=15), kind=kind)
    db.add(inv)
    db.flush()
    for d, q, u in lines:
        db.add(SaasInvoiceLine(invoice_id=inv.id, description=d, quantity=q, unit_minor=u, amount_minor=q * u))
    post(db, f"inv:{inv.number}", [("saas_receivable", inv.total_minor, 0), ("saas_revenue", 0, subtotal),
                                   ("saas_tax", 0, tax)], sub.tenant_id, "invoice issued")
    return inv


def apply_payment(db: Session, *, invoice: SaasInvoice, provider: str, account: str, payment_id: str, amount_minor: int,
                  currency: str) -> SaasPayment | None:
    """Idempotent: unique (provider, account, payment_id). Amount/currency must match outstanding."""
    existing = db.scalar(select(SaasPayment).where(SaasPayment.provider == provider, SaasPayment.provider_account == account,
                                                   SaasPayment.provider_payment_id == payment_id))
    if existing:
        return None
    if currency != invoice.currency:
        raise Unprocessable("Currency mismatch", code="currency_mismatch")
    outstanding = invoice.total_minor - invoice.paid_minor - invoice.credited_minor
    if amount_minor <= 0 or amount_minor > outstanding:
        raise Unprocessable("Amount does not match outstanding balance", code="amount_mismatch")
    pay = SaasPayment(invoice_id=invoice.id, provider=provider, provider_account=account, provider_payment_id=payment_id,
                      amount_minor=amount_minor, currency=currency, status="captured",
                      receipt_number=next_number(db, "saas_receipt", "MAN-RCT-"))
    db.add(pay)
    invoice.paid_minor += amount_minor
    invoice.status = "paid" if invoice.paid_minor + invoice.credited_minor == invoice.total_minor else "partially_paid"
    post(db, f"pay:{provider}:{payment_id}", [("saas_clearing", amount_minor, 0), ("saas_receivable", 0, amount_minor)],
         invoice.tenant_id, f"payment {pay.receipt_number}")
    db.flush()
    sub = db.get(Subscription, invoice.subscription_id) if invoice.subscription_id else None
    if sub and invoice.status == "paid" and sub.status in ("trial", "grace", "suspended"):
        sub.status = "active"
        t = db.get(Tenant, sub.tenant_id)
        t.lifecycle = "active"
        t.config_version += 1
    return pay


def credit_note(db: Session, invoice: SaasInvoice, amount_minor: int, reason: str, approver: uuid.UUID) -> SaasCreditNote:
    outstanding = invoice.total_minor - invoice.paid_minor - invoice.credited_minor
    if amount_minor <= 0 or amount_minor > outstanding:
        raise Unprocessable("Credit exceeds outstanding amount", code="credit_exceeds_outstanding")
    cn = SaasCreditNote(number=next_number(db, "saas_credit", "MAN-CN-"), invoice_id=invoice.id, amount_minor=amount_minor,
                        reason=reason, approved_by=approver)
    db.add(cn)
    invoice.credited_minor += amount_minor
    if invoice.paid_minor + invoice.credited_minor == invoice.total_minor:
        invoice.status = "paid" if invoice.paid_minor else "void"
    post(db, f"cn:{cn.number}", [("saas_revenue", amount_minor, 0), ("saas_receivable", 0, amount_minor)],
         invoice.tenant_id, "credit note")
    return cn


def proration_preview(db: Session, sub: Subscription, new_pv: PlanVersion, at: datetime | None = None) -> dict:
    at = at or datetime.now(UTC)
    old_pv = db.get(PlanVersion, sub.plan_version_id)
    start = sub.current_period_start.replace(tzinfo=sub.current_period_start.tzinfo or UTC)
    end = sub.current_period_end.replace(tzinfo=sub.current_period_end.tzinfo or UTC)
    total_s = max(int((end - start).total_seconds()), 1)
    remain_s = max(min(int((end - at).total_seconds()), total_s), 0)
    old_amt, new_amt = amount_for(old_pv, sub.quantity), amount_for(new_pv, sub.quantity)
    credit = (old_amt * remain_s + total_s // 2) // total_s
    charge = (new_amt * remain_s + total_s // 2) // total_s
    return {"remaining_fraction_ppm": remain_s * 1_000_000 // total_s, "credit_unused_minor": credit,
            "charge_new_minor": charge, "net_minor": charge - credit, "currency": new_pv.currency,
            "upgrade": new_amt > old_amt,
            "policy": "Upgrades take effect immediately with prorated charge; downgrades are scheduled for period end."}


def change_plan(db: Session, sub: Subscription, new_pv: PlanVersion, *, confirm_net_minor: int) -> dict:
    prev = proration_preview(db, sub, new_pv)
    if prev["net_minor"] != confirm_net_minor:
        raise Conflict("Proration changed; preview again", code="proration_changed", details=prev)
    if prev["upgrade"]:
        sub.plan_version_id = new_pv.id
        inv = None
        if prev["net_minor"] > 0:
            inv = issue_invoice(db, sub, kind="proration", lines=[("Plan upgrade proration", 1, prev["net_minor"])])
        t = db.get(Tenant, sub.tenant_id)
        t.config_version += 1
        return {"applied": "immediately", "invoice": inv.number if inv else None}
    sub.scheduled_plan_version_id = new_pv.id
    sub.scheduled_change_at = sub.current_period_end
    return {"applied": "scheduled", "effective_at": sub.current_period_end.isoformat()}


def run_lifecycle(db: Session, now: datetime | None = None) -> dict:
    """Daily job: trial expiry -> grace -> suspended; scheduled downgrades; renewals."""
    now = now or datetime.now(UTC)
    out = {"grace": 0, "suspended": 0, "downgraded": 0, "renewed": 0}
    for sub in db.scalars(select(Subscription)):
        t = db.get(Tenant, sub.tenant_id)
        tz = lambda d: d.replace(tzinfo=d.tzinfo or UTC) if d else None  # noqa: E731
        if sub.status == "trial" and sub.trial_ends_at and tz(sub.trial_ends_at) <= now:
            sub.status, sub.grace_ends_at = "grace", now + timedelta(days=GRACE_DAYS)
            t.lifecycle = "grace"
            t.config_version += 1
            out["grace"] += 1
        elif sub.status == "active" and db.scalar(
                select(SaasInvoice.id).where(SaasInvoice.subscription_id == sub.id,
                                             SaasInvoice.status.in_(("issued", "partially_paid")),
                                             SaasInvoice.due_at <= now).limit(1)):
            # Failed or missing recurring payment: an overdue invoice moves the customer to grace, never to paid.
            sub.status, sub.grace_ends_at = "grace", now + timedelta(days=GRACE_DAYS)
            t.lifecycle = "grace"
            t.config_version += 1
            out["grace"] += 1
        elif sub.status == "grace" and sub.grace_ends_at and tz(sub.grace_ends_at) <= now:
            sub.status = "suspended"
            t.lifecycle = "suspended"
            t.config_version += 1
            out["suspended"] += 1
        if sub.scheduled_plan_version_id and sub.scheduled_change_at and tz(sub.scheduled_change_at) <= now:
            sub.plan_version_id, sub.scheduled_plan_version_id, sub.scheduled_change_at = sub.scheduled_plan_version_id, None, None
            t.config_version += 1
            out["downgraded"] += 1
        if sub.status == "active" and tz(sub.current_period_end) <= now and not sub.cancel_at:
            length = tz(sub.current_period_end) - tz(sub.current_period_start)
            sub.current_period_start, sub.current_period_end = tz(sub.current_period_end), tz(sub.current_period_end) + length
            issue_invoice(db, sub, at=now)
            out["renewed"] += 1
        if sub.cancel_at and tz(sub.cancel_at) <= now and sub.status != "cancelled":
            sub.status = "cancelled"
            t.lifecycle = "cancelled"
            t.config_version += 1
    return out


def get_invoice(db: Session, number: str) -> SaasInvoice:
    inv = db.scalar(select(SaasInvoice).where(SaasInvoice.number == number))
    if inv is None:
        raise NotFound("Invoice not found")
    return inv
