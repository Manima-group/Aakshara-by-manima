"""Finance operations used by routes and outbox handlers (V4-11..V4-14, Appendix A pp14-21).

Every function runs inside the caller's tenant-scoped transaction; money is integer minor units + currency.
"""
from __future__ import annotations

import csv
import io
import json
import uuid
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from aakshara.core.clock import institution_today

from ...core.errors import AppError, Conflict, NotFound, Unprocessable
from ...core.outbox import emit
from ...core.text import csv_safe
from ...db import apply_context
from ..documents.models import DocumentIssue, Receipt
from ..students.models import Student
from ..tenancy.models import Tenant
from . import service as S
from .models import (
    Allocation,
    BankStatementLine,
    CashierShift,
    Chargeback,
    Concession,
    FeeHead,
    FeeQuotation,
    FeeTemplateVersion,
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
    ProviderAccount,
    ProviderEvent,
    ReconciliationMatch,
    Refund,
    Settlement,
)
from .providers import SignatureError, get_provider, resolve_secret

ORDER_TTL = timedelta(minutes=30)


class InvalidSignature(AppError):
    status = 401
    code = "invalid_signature"


# --------------------------------------------------------------------------------------------- webhooks
def ingest_provider_event(db: Session, provider: str, account_ref: str, raw: bytes, headers) -> dict:
    """SEC-19. Verify the provider signature on the RAW body before any write or queueing.

    The session has no tenant context yet: the provider account is resolved through a narrow SECURITY
    DEFINER function. Nothing is written unless the signature verifies.
    """
    row = db.execute(text("SELECT tenant_id, mode, secret_ref, currency, active, migration_mode "
                          "FROM payment_account_lookup(:p, :a)"), {"p": provider, "a": account_ref}).first()
    if row is None or not row.active:
        raise InvalidSignature("Signature verification failed")
    try:
        prov = get_provider(provider)
        prov.verify(resolve_secret(provider, account_ref, row.secret_ref), raw, headers)
        ev = prov.normalize(raw, headers)
    except (SignatureError, ValueError, KeyError, TypeError) as exc:
        raise InvalidSignature("Signature verification failed") from exc
    apply_context(db, tenant_id=row.tenant_id)
    status = "parked" if row.migration_mode else "received"
    ins = insert(ProviderEvent).values(
        id=uuid.uuid4(), tenant_id=row.tenant_id, created_at=datetime.now(UTC), provider=provider,
        provider_account=account_ref, external_event_id=ev.event_id[:120], event_type=ev.event_type[:60],
        payload={"normalized": {k: v for k, v in asdict(ev).items() if k != "raw"}, "raw": ev.raw},
        signature_verified=True, status=status,
        detail="tenant in migration mode: parked, not processed" if row.migration_mode else None,
    ).on_conflict_do_nothing(index_elements=["tenant_id", "provider_account", "external_event_id"]).returning(ProviderEvent.id)
    new_id = db.execute(ins).scalar()
    if new_id is None:
        return {"status": "duplicate"}
    if status == "received":
        emit(db, "finance.provider_event", f"pe:{new_id}", {"provider_event_id": str(new_id)})
    return {"status": status}


def _flag(pe: ProviderEvent, detail: str) -> None:
    pe.status, pe.detail = "flagged", detail


def process_provider_event(db: Session, event_id: uuid.UUID) -> None:
    """Outbox handler body. Idempotent: provider event row lock + unique provider payment id."""
    pe = db.get(ProviderEvent, event_id, with_for_update=True)
    if pe is None or pe.status != "received":
        return
    n = pe.payload["normalized"]
    if n["status"] == "captured":
        order = S.payment_order_for(db, pe.provider, pe.provider_account, n.get("provider_order_id"))
        if order is None:
            return _flag(pe, "unknown_order")
        if n.get("amount_minor") != order.amount_minor or n.get("currency") != order.currency:
            return _flag(pe, f"amount_or_currency_mismatch expected={order.amount_minor} {order.currency} "
                             f"got={n.get('amount_minor')} {n.get('currency')}")
        if not n.get("provider_payment_id"):
            return _flag(pe, "missing_payment_id")
        dup = db.scalar(select(Payment).where(Payment.provider == pe.provider, Payment.provider_account == pe.provider_account,
                                              Payment.provider_payment_id == n["provider_payment_id"]))
        if dup is not None:
            pe.status, pe.detail = "processed", "duplicate payment id"
            return
        if order.status == "paid":
            return _flag(pe, "order_already_paid_with_different_payment")
        student = db.get(Student, order.student_id)
        pay = Payment(tenant_id=pe.tenant_id, order_id=order.id, student_id=order.student_id, campus_id=student.campus_id,
                      mode="upi_qr" if order.channel == "qr" else "online", status="captured",
                      amount_minor=order.amount_minor, currency=order.currency, provider=pe.provider,
                      provider_account=pe.provider_account, provider_payment_id=n["provider_payment_id"],
                      reference=n["provider_payment_id"], captured_at=datetime.now(UTC))
        try:
            with db.begin_nested():
                db.add(pay)
                db.flush()
        except IntegrityError:
            pe.status, pe.detail = "processed", "duplicate payment id (concurrent)"
            return
        try:
            with db.begin_nested():
                S.post_payment(db, pay, order.allocations)
        except Unprocessable:
            # dues changed after the order (e.g. paid at counter): oldest-first allocation, excess -> advance
            S.post_payment(db, pay, None)
        order.status = "paid"
        pe.status = "processed"
    elif n["status"] == "failed":
        order = S.payment_order_for(db, pe.provider, pe.provider_account, n.get("provider_order_id"))
        if order is not None and order.status in ("created", "pending"):
            order.status = "failed"
        pe.status = "processed"
    elif n["status"] == "refunded":
        pe.status = "processed"
    else:
        pe.status = "ignored"


def sandbox_event(db: Session, order: PaymentOrder, *, outcome: str = "captured", amount_minor: int | None = None,
                  currency: str | None = None, event_id: str | None = None) -> tuple[bytes, dict]:
    """Build a correctly signed sandbox provider event (used by the sandbox checkout and tests)."""
    from .providers import SandboxProvider

    acct = db.scalar(select(ProviderAccount).where(ProviderAccount.provider == "sandbox",
                                                   ProviderAccount.account_ref == order.provider_account))
    body = {"id": event_id or f"evt_{uuid.uuid4().hex[:16]}", "type": f"payment.{outcome}",
            "data": {"order_ref": order.provider_order_id, "payment_id": f"sbx_pay_{order.number}",
                     "amount_minor": order.amount_minor if amount_minor is None else amount_minor,
                     "currency": currency or order.currency}}
    raw = json.dumps(body).encode()
    secret = resolve_secret("sandbox", order.provider_account, acct.secret_ref if acct else None)
    return raw, {"X-Aakshara-Signature": SandboxProvider.sign(secret, raw), "Content-Type": "application/json"}


# --------------------------------------------------------------------------------------------- orders
def active_account(db: Session) -> ProviderAccount:
    acct = db.scalar(select(ProviderAccount).where(ProviderAccount.active.is_(True)).order_by(ProviderAccount.mode.desc()))
    if acct is None:
        raise Conflict("No payment provider account is configured", code="provider_not_ready")
    return acct


def create_order(db: Session, *, student_id: uuid.UUID, invoice_line_ids: list[uuid.UUID] | None, channel: str,
                 actor: uuid.UUID | None, installment_id: uuid.UUID | None = None) -> PaymentOrder:
    """SEC-03: the payable amount is derived on the server from authoritative open dues."""
    if installment_id:
        inst = db.get(Installment, installment_id)
        plan = db.get(InstallmentPlan, inst.plan_id) if inst else None
        if inst is None or plan.student_id != student_id:
            raise NotFound("Instalment not found")
        due = inst.amount_minor - inst.paid_minor
        if due <= 0:
            raise Conflict("Instalment already paid", code="nothing_due")
        lines, left = [], due
        for ln in S.open_lines(db, student_id, plan.currency, lock=False):
            if ln.invoice_id != plan.invoice_id or left == 0:
                continue
            take = min(left, ln.collectible_minor)
            lines.append((ln, take))
            left -= take
    else:
        cand = S.open_lines(db, student_id, "INR", lock=False)
        if invoice_line_ids:
            wanted = {uuid.UUID(str(i)) for i in invoice_line_ids}
            cand = [ln for ln in cand if ln.id in wanted]
            if len(cand) != len(wanted):
                raise Unprocessable("Some selected dues are not payable", code="line_invalid")
        lines = [(ln, ln.collectible_minor) for ln in cand]
    amount = sum(a for _, a in lines)
    if amount <= 0:
        raise Conflict("Nothing is due", code="nothing_due")
    acct = active_account(db)
    order = PaymentOrder(tenant_id=db.info["tenant_id"], number=S.order_number(db), student_id=student_id,
                         created_for_user_id=actor, amount_minor=amount, currency=acct.currency,
                         allocations=[{"invoice_line_id": str(ln.id), "amount_minor": a} for ln, a in lines],
                         status="pending", provider=acct.provider, provider_account=acct.account_ref, channel=channel,
                         expires_at=datetime.now(UTC) + ORDER_TTL, created_by=actor)
    res = get_provider(acct.provider).create_order(order_number=order.number, amount_minor=amount, currency=acct.currency,
                                                   channel=channel)
    order.provider_order_id, order.checkout_url = res["provider_order_id"], res["checkout_url"]
    db.add(order)
    db.flush()
    return order


def order_out(o: PaymentOrder) -> dict:
    return {"id": str(o.id), "number": o.number, "student_id": str(o.student_id), "amount_minor": o.amount_minor,
            "currency": o.currency, "status": o.status, "provider": o.provider, "channel": o.channel,
            "checkout_url": o.checkout_url, "expires_at": o.expires_at.isoformat(), "allocations": o.allocations,
            "mode_label": "SANDBOX - no real money moves" if o.provider == "sandbox" else o.provider}


# --------------------------------------------------------------------------------------------- counter collections
def _open_shift(db: Session, user_id) -> CashierShift:
    sh = db.scalar(select(CashierShift).where(CashierShift.user_id == user_id, CashierShift.status == "open").with_for_update())
    if sh is None:
        raise Conflict("Open a cashier shift before accepting cash", code="shift_not_open")
    return sh


def collect(db: Session, *, student_id: uuid.UUID, tenders: list[dict], allocations: list[dict] | None, actor) -> list[dict]:
    """Counter collection with split tender. Each tender is its own payment and receipt (tender_group links them).
    Cheques are held pending clearance (no receipt, no dues reduction) until cleared."""
    student = db.get(Student, student_id)
    if student is None:
        raise NotFound("Student not found")
    group = uuid.uuid4().hex[:12] if len(tenders) > 1 else None
    total = sum(int(t["amount_minor"]) for t in tenders)
    if allocations:
        S.plan_allocations(db, student_id, total, "INR", allocations)  # validates against authoritative lines
    remaining_alloc = [dict(a) for a in (allocations or [])]
    out = []
    for t in tenders:
        mode, amt = t["mode"], int(t["amount_minor"])
        explicit = None
        if remaining_alloc:
            explicit, left = [], amt
            for a in remaining_alloc:
                take = min(left, int(a["amount_minor"]))
                if take > 0:
                    explicit.append({"invoice_line_id": a["invoice_line_id"], "amount_minor": take})
                    a["amount_minor"] = int(a["amount_minor"]) - take
                    left -= take
            remaining_alloc = [a for a in remaining_alloc if a["amount_minor"] > 0]
        pay = Payment(tenant_id=db.info["tenant_id"], student_id=student_id, campus_id=student.campus_id, mode=mode,
                      status="pending_clearance" if mode == "cheque" else "captured", amount_minor=amt, currency="INR",
                      reference=t.get("reference"), tender_group=group, created_by=actor,
                      captured_at=None if mode == "cheque" else datetime.now(UTC))
        if mode == "cash":
            sh = _open_shift(db, actor)
            pay.cashier_shift_id = sh.id
            sh.expected_cash_minor += amt
        db.add(pay)
        db.flush()
        if mode == "cheque":
            pay.intended_allocations = explicit
            out.append({"payment_id": str(pay.id), "mode": mode, "status": pay.status, "receipt": None,
                        "note": "Cheque held pending clearance; receipt issued on clearance"})
            continue
        posted = S.post_payment(db, pay, explicit)
        out.append({"payment_id": str(pay.id), "mode": mode, "status": pay.status, "amount_minor": amt,
                    "receipt": {"id": str(posted.receipt.id), "number": posted.receipt.number}})
    return out


def reverse_payment(db: Session, pay: Payment, *, reason: str, new_status: str, ref: str) -> None:
    """Reverse a posted payment: reverse journal, reverse allocations (dues reopen), mark receipt."""
    if pay.journal_id is None:
        pay.status = new_status
        return
    S.reverse_journal(db, pay.journal_id, ref=ref, memo=f"Reversal: {reason}"[:300])
    inv_ids = set()
    for a in db.scalars(select(Allocation).where(Allocation.payment_id == pay.id, Allocation.reversed.is_(False))):
        ln = db.get(InvoiceLine, a.invoice_line_id, with_for_update=True)
        ln.paid_minor -= a.amount_minor
        a.reversed = True
        inv_ids.add(ln.invoice_id)
    db.flush()
    S.refresh_invoice_status(db, inv_ids)
    pay.status, pay.unallocated_minor = new_status, 0
    for r in db.scalars(select(Receipt).where(Receipt.payment_id == pay.id)):
        if r.financial_status == "valid":
            r.financial_status, r.status_reason = ("cancelled" if new_status == "cancelled" else "reversed"), reason


def clear_cheque(db: Session, pay: Payment) -> dict:
    if pay.mode != "cheque" or pay.status != "pending_clearance":
        raise Conflict("Cheque is not pending clearance", code="invalid_state")
    pay.status, pay.captured_at = "captured", datetime.now(UTC)
    try:
        with db.begin_nested():
            posted = S.post_payment(db, pay, pay.intended_allocations)
    except Unprocessable:
        posted = S.post_payment(db, pay, None)
    return {"payment_id": str(pay.id), "status": pay.status, "receipt": {"id": str(posted.receipt.id),
                                                                        "number": posted.receipt.number}}


def bounce_cheque(db: Session, pay: Payment, reason: str) -> dict:
    if pay.mode != "cheque" or pay.status not in ("pending_clearance", "captured"):
        raise Conflict("Cheque cannot be bounced in this state", code="invalid_state")
    if pay.status == "pending_clearance":
        pay.status = "failed"
    else:
        reverse_payment(db, pay, reason=f"Cheque bounced: {reason}", new_status="reversed", ref=f"bounce:{pay.id}")
    return {"payment_id": str(pay.id), "status": pay.status}


# --------------------------------------------------------------------------------------------- cashier shifts
def close_shift(db: Session, sh: CashierShift, counted: int, note: str | None) -> CashierShift:
    if sh.status != "open":
        raise Conflict("Shift is not open", code="invalid_state")
    sh.counted_cash_minor = counted
    sh.variance_minor = counted - (sh.opening_float_minor + sh.expected_cash_minor)
    sh.status, sh.closed_at, sh.note = "closed", datetime.now(UTC), note
    return sh


def approve_shift(db: Session, sh: CashierShift, approver) -> CashierShift:
    if sh.status != "closed":
        raise Conflict("Only closed shifts can be approved", code="invalid_state")
    if sh.user_id == approver:
        raise Conflict("A supervisor other than the cashier must approve", code="self_approval")
    sh.status, sh.approved_by = "approved", approver
    return sh


# --------------------------------------------------------------------------------------------- refunds
def refundable(db: Session, pay: Payment) -> int:
    pending = db.scalar(select(func.coalesce(func.sum(Refund.amount_minor), 0)).where(
        Refund.payment_id == pay.id, Refund.status.in_(["requested", "approved", "submitted"]))) or 0
    return pay.amount_minor - pay.refunded_minor - int(pending)


def request_refund(db: Session, *, payment_id, amount_minor: int, reason: str, source: str, invoice_line_id, actor) -> Refund:
    pay = db.get(Payment, payment_id, with_for_update=True)
    if pay is None:
        raise NotFound("Payment not found")
    if pay.status != "captured":
        raise Conflict("Only captured payments can be refunded", code="invalid_state")
    if amount_minor <= 0 or amount_minor > refundable(db, pay):
        raise Unprocessable("Refund exceeds refundable amount", code="refund_exceeds_refundable",
                            details={"refundable_minor": refundable(db, pay)})
    if source == "advance":
        if amount_minor > pay.unallocated_minor:
            raise Unprocessable("Refund exceeds advance balance", code="refund_exceeds_refundable")
        invoice_line_id = None
    else:
        alloc = db.scalar(select(func.coalesce(func.sum(Allocation.amount_minor), 0)).where(
            Allocation.payment_id == pay.id, Allocation.invoice_line_id == invoice_line_id, Allocation.reversed.is_(False)))
        if not invoice_line_id or amount_minor > int(alloc or 0):
            raise Unprocessable("Refund exceeds amount collected for this fee line", code="refund_exceeds_refundable")
    r = Refund(tenant_id=db.info["tenant_id"], payment_id=pay.id, amount_minor=amount_minor, currency=pay.currency,
               source=source, invoice_line_id=invoice_line_id, reason=reason, created_by=actor)
    db.add(r)
    db.flush()
    return r


def approve_refund(db: Session, r: Refund, *, approver, version: int) -> Refund:
    r = db.get(Refund, r.id, with_for_update=True)
    if r.version != version:
        raise Conflict("Refund changed since you opened it", code="stale_version")
    if r.status != "requested":
        raise Conflict("Refund is not awaiting approval", code="invalid_state")
    if r.created_by == approver:
        raise Conflict("Requester cannot approve their own refund", code="self_approval")
    r.status, r.approved_by, r.version = "approved", approver, r.version + 1
    pay = db.get(Payment, r.payment_id, with_for_update=True)
    if pay.provider:
        res = get_provider(pay.provider).refund(provider_payment_id=pay.provider_payment_id, amount_minor=r.amount_minor)
        r.status, r.provider_refund_id = "submitted", res["provider_refund_id"]
        if res.get("status") == "succeeded":
            finalize_refund(db, r)
    else:
        r.status = "submitted"  # counter / bank refunds are confirmed by finance after paying out
    return r


def finalize_refund(db: Session, r: Refund, *, failed: bool = False) -> Refund:
    if r.status != "submitted":
        raise Conflict("Refund is not submitted", code="invalid_state")
    if failed:
        r.status = "failed"
        return r
    pay = db.get(Payment, r.payment_id, with_for_update=True)
    if pay.refunded_minor + r.amount_minor > pay.amount_minor:
        raise Conflict("Refund exceeds refundable amount", code="refund_exceeds_refundable")
    clearing = S.CLEARING.get(pay.mode, "1120")
    if r.source == "advance":
        pay.unallocated_minor -= r.amount_minor
        debit = "2100"
    else:
        ln = db.get(InvoiceLine, r.invoice_line_id, with_for_update=True)
        ln.paid_minor -= r.amount_minor
        ln.refunded_minor += r.amount_minor
        debit = S.head_account(db, ln.fee_head)
        db.flush()
        S.refresh_invoice_status(db, [ln.invoice_id])
    pay.refunded_minor += r.amount_minor
    j = S.post_journal(db, ref=f"refund:{r.id}", lines=[(debit, r.amount_minor, 0, pay.student_id),
                                                       (clearing, 0, r.amount_minor, pay.student_id)],
                       memo=f"Refund {r.reason}"[:300], source_type="refund", source_id=r.id, currency=r.currency,
                       campus_id=pay.campus_id)
    r.journal_id, r.status = j.id, "succeeded"
    r.acknowledgement_no = S.next_number(db, "REF", "REF-")
    rc = db.scalar(select(Receipt).where(Receipt.payment_id == pay.id, Receipt.corrects_receipt_id.is_(None)))
    from ..documents.service import issue_document

    issue_document(db, doc_type="refund_ack", subject_type="student", subject_id=pay.student_id,
                   data={"purpose": "Refund acknowledgement", "detail": r.reason[:200],
                         "refund_amount_minor": r.amount_minor, "original_receipt": rc.number if rc else "",
                         "acknowledgement_no": r.acknowledgement_no},
                   actor=r.approved_by, source_key=f"refund:{r.id}", auto_issue=True)
    return r


def refund_out(r: Refund) -> dict:
    return {"id": str(r.id), "payment_id": str(r.payment_id), "amount_minor": r.amount_minor, "currency": r.currency,
            "source": r.source, "status": r.status, "reason": r.reason, "version": r.version,
            "acknowledgement_no": r.acknowledgement_no, "provider_refund_id": r.provider_refund_id,
            "requested_by": str(r.created_by) if r.created_by else None,
            "approved_by": str(r.approved_by) if r.approved_by else None}


def chargeback(db: Session, pay: Payment, *, amount_minor: int, provider_ref: str | None) -> Chargeback:
    cb = Chargeback(tenant_id=db.info["tenant_id"], payment_id=pay.id, amount_minor=amount_minor, provider_ref=provider_ref)
    pay.status = "disputed"
    db.add(cb)
    db.flush()
    return cb


def resolve_chargeback(db: Session, cb: Chargeback, outcome: str) -> Chargeback:
    if cb.status != "open":
        raise Conflict("Chargeback already resolved", code="invalid_state")
    pay = db.get(Payment, cb.payment_id, with_for_update=True)
    if outcome == "won":
        cb.status, pay.status = "won", "captured"
        return cb
    cb.status = "lost"
    if cb.amount_minor >= pay.amount_minor - pay.refunded_minor:
        reverse_payment(db, pay, reason="Chargeback lost", new_status="reversed", ref=f"chargeback:{cb.id}")
    else:
        cb.journal_id = _partial_chargeback(db, pay, cb)
        pay.status = "captured"
    return cb


def _partial_chargeback(db: Session, pay: Payment, cb: Chargeback):
    """A lost chargeback for part of a payment takes back only the disputed amount: first from any unallocated
    advance, then from the most recent allocations (those dues reopen). The receipt stays valid for the rest and
    gets a status note; nothing is deleted."""
    left = cb.amount_minor
    from_advance = min(left, pay.unallocated_minor)
    pay.unallocated_minor -= from_advance
    left -= from_advance
    from_dues, inv_ids = 0, set()
    for a in db.scalars(select(Allocation).where(Allocation.payment_id == pay.id, Allocation.reversed.is_(False))
                        .order_by(Allocation.created_at.desc(), Allocation.id.desc())):
        if left == 0:
            break
        take = min(left, a.amount_minor)
        ln = db.get(InvoiceLine, a.invoice_line_id, with_for_update=True)
        ln.paid_minor -= take
        a.reversed = True  # allocations are never edited: reverse it and re-add what still stands
        if take < a.amount_minor:
            db.add(Allocation(tenant_id=pay.tenant_id, payment_id=pay.id, invoice_line_id=ln.id,
                              amount_minor=a.amount_minor - take))
        inv_ids.add(ln.invoice_id)
        from_dues += take
        left -= take
    db.flush()
    S.refresh_invoice_status(db, inv_ids)
    pay.refunded_minor += cb.amount_minor  # no longer collectible from this payment (refund/chargeback cap)
    clearing = S.CLEARING.get(pay.mode, "1120")
    j = S.post_journal(db, ref=f"chargeback:{cb.id}", lines=[("1200", from_dues, 0, pay.student_id),
                                                            ("2100", from_advance, 0, pay.student_id),
                                                            (clearing, 0, cb.amount_minor, pay.student_id)],
                       memo="Chargeback lost (partial)", source_type="chargeback", source_id=cb.id,
                       currency=pay.currency, campus_id=pay.campus_id)
    for r in db.scalars(select(Receipt).where(Receipt.payment_id == pay.id)):
        if r.financial_status == "valid":
            r.status_reason = f"Partial chargeback {cb.amount_minor} minor units"
    return j.id


# --------------------------------------------------------------------------------------------- settlements / bank
def import_settlements(db: Session, items: list[dict]) -> dict:
    created, duplicates = [], []
    for it in items:
        ref = str(it["settlement_ref"])
        if db.scalar(select(Settlement.id).where(Settlement.provider_account == it["provider_account"],
                                                 Settlement.settlement_ref == ref)):
            duplicates.append(ref)
            continue
        st = Settlement(tenant_id=db.info["tenant_id"], provider=it.get("provider", "sandbox"),
                        provider_account=it["provider_account"], settlement_ref=ref, gross_minor=int(it["gross_minor"]),
                        fee_minor=int(it.get("fee_minor", 0)), tax_minor=int(it.get("tax_minor", 0)),
                        net_minor=int(it["net_minor"]), currency=it.get("currency", "INR"),
                        settled_on=date.fromisoformat(it["settled_on"]))
        if st.gross_minor - st.fee_minor - st.tax_minor != st.net_minor:
            raise Unprocessable("Settlement net does not equal gross - fees - tax", code="settlement_inconsistent",
                                details={"settlement_ref": ref})
        db.add(st)
        db.flush()
        j = S.post_journal(db, ref=f"settlement:{st.id}", lines=[("1110", st.net_minor, 0), ("5100", st.fee_minor, 0),
                                                                ("5110", st.tax_minor, 0), ("1120", 0, st.gross_minor)],
                           memo=f"Settlement {ref}", source_type="settlement", source_id=st.id, currency=st.currency,
                           entry_date=st.settled_on)
        st.journal_id = j.id
        ok = True
        for p in it.get("payments", []):
            pay = db.scalar(select(Payment).where(Payment.provider_account == st.provider_account,
                                                  Payment.provider_payment_id == p["provider_payment_id"]))
            status = "unmatched" if pay is None else ("matched" if pay.amount_minor == int(p["amount_minor"]) else "amount_mismatch")
            ok &= status == "matched"
            db.add(ReconciliationMatch(tenant_id=st.tenant_id, settlement_id=st.id, payment_id=pay.id if pay else None,
                                       provider_payment_id=p["provider_payment_id"], amount_minor=int(p["amount_minor"]),
                                       status=status))
            if pay is not None and status == "matched":
                pay.settled = True
        matched_sum = sum(int(p["amount_minor"]) for p in it.get("payments", []))
        st.status = "matched" if ok and matched_sum == st.gross_minor else "exception"
        created.append(ref)
    db.flush()
    return {"imported": created, "duplicates": duplicates}


def variance_report(db: Session) -> dict:
    rows = []
    for st in db.scalars(select(Settlement).order_by(Settlement.settled_on)):
        ms = db.scalars(select(ReconciliationMatch).where(ReconciliationMatch.settlement_id == st.id)).all()
        matched = sum(m.amount_minor for m in ms if m.status == "matched")
        rows.append({"settlement_ref": st.settlement_ref, "gross_minor": st.gross_minor, "matched_minor": matched,
                     "variance_minor": st.gross_minor - matched, "status": st.status,
                     "exceptions": [{"provider_payment_id": m.provider_payment_id, "status": m.status} for m in ms
                                    if m.status != "matched"]})
    unsettled = db.scalars(select(Payment).where(Payment.mode.in_(["online", "upi_qr"]), Payment.status == "captured",
                                                 Payment.settled.is_(False))).all()
    suspense = db.scalars(select(BankStatementLine).where(BankStatementLine.status == "suspense")).all()
    return {"settlements": rows,
            "unsettled_payments": [{"payment_id": str(p.id), "provider_payment_id": p.provider_payment_id,
                                    "amount_minor": p.amount_minor} for p in unsettled],
            "suspense": [{"id": str(b.id), "bank_ref": b.bank_ref, "amount_minor": b.amount_minor} for b in suspense]}


def import_bank_lines(db: Session, items: list[dict]) -> dict:
    created, duplicates = [], []
    for it in items:
        ref = str(it["bank_ref"])
        if db.scalar(select(BankStatementLine.id).where(BankStatementLine.bank_ref == ref)):
            duplicates.append(ref)
            continue
        b = BankStatementLine(tenant_id=db.info["tenant_id"], bank_ref=ref, amount_minor=int(it["amount_minor"]),
                              currency=it.get("currency", "INR"), value_date=date.fromisoformat(it["value_date"]),
                              narration=(it.get("narration") or "")[:300])
        if b.amount_minor <= 0:
            raise Unprocessable("Bank credit must be positive", code="invalid_amount")
        db.add(b)
        db.flush()
        j = S.post_journal(db, ref=f"bank:{b.id}", lines=[("1110", b.amount_minor, 0), ("2200", 0, b.amount_minor)],
                           memo=f"Unmatched bank credit {ref}", source_type="bank_line", source_id=b.id,
                           currency=b.currency, entry_date=b.value_date)
        b.journal_id = j.id
        # A transfer that staff already recorded from the same reference and amount has debited suspense: link the
        # bank credit to it instead of leaving it for a second "match" that would collect the fee twice.
        linked = set(db.scalars(select(BankStatementLine.matched_payment_id).where(
            BankStatementLine.matched_payment_id.is_not(None))))
        pre = next((p for p in db.scalars(select(Payment).where(
            Payment.mode == "transfer", Payment.status == "captured", Payment.reference == ref,
            Payment.amount_minor == b.amount_minor, Payment.currency == b.currency).order_by(Payment.created_at))
            if p.id not in linked), None)
        if pre is not None:
            b.status, b.matched_payment_id = "matched", pre.id
        created.append({"id": str(b.id), "bank_ref": ref, "linked_payment_id": str(pre.id) if pre else None})
    return {"imported": created, "duplicates": duplicates}


def match_bank_line(db: Session, b: BankStatementLine, student_id: uuid.UUID, allocations, actor) -> dict:
    if b.status != "suspense":
        raise Conflict("Bank line already matched", code="invalid_state")
    student = db.get(Student, student_id)
    if student is None:
        raise NotFound("Student not found")
    pay = Payment(tenant_id=b.tenant_id, student_id=student_id, campus_id=student.campus_id, mode="transfer",
                  status="captured", amount_minor=b.amount_minor, currency=b.currency, reference=b.bank_ref,
                  captured_at=datetime.now(UTC), created_by=actor)
    db.add(pay)
    db.flush()
    posted = S.post_payment(db, pay, allocations, clearing_account="2200")
    b.status, b.matched_payment_id = "matched", pay.id
    return {"payment_id": str(pay.id), "receipt": {"id": str(posted.receipt.id), "number": posted.receipt.number}}


# --------------------------------------------------------------------------------------------- fees
def publish_fee_version(db: Session, v: FeeTemplateVersion) -> FeeTemplateVersion:
    if v.status != "draft":
        raise Conflict("Only draft versions can be published", code="invalid_state")
    for ln in v.lines:
        if not db.scalar(select(FeeHead.id).where(FeeHead.code == ln["fee_head"])):
            raise Unprocessable("Unknown fee head", code="fee_head_unknown", details=ln["fee_head"])
    for old in db.scalars(select(FeeTemplateVersion).where(FeeTemplateVersion.template_id == v.template_id,
                                                           FeeTemplateVersion.status == "published")):
        old.status = "retired"
    v.status, v.published_at = "published", datetime.now(UTC)
    return v


def _template_lines(v: FeeTemplateVersion) -> list[dict]:
    return [{"fee_head": ln["fee_head"], "amount_minor": int(ln["amount_minor"]), "description": ln.get("description"),
             "due_date": date.fromisoformat(ln["due_date"]) if ln.get("due_date") else None} for ln in v.lines]


def assess(db: Session, v: FeeTemplateVersion, student_ids: list[uuid.UUID], actor, *, academic_year_id=None) -> dict:
    """Idempotent assessment: one invoice per (student, template version) - partial unique index."""
    from .models import FeeTemplate

    if v.status != "published":
        raise Conflict("Only published fee versions can be assessed", code="invalid_state")
    tpl = db.get(FeeTemplate, v.template_id)
    created, skipped = [], 0
    for sid in student_ids:
        if db.scalar(select(Invoice.id).where(Invoice.student_id == sid, Invoice.template_version_id == v.id,
                                              Invoice.source == "assessment")):
            skipped += 1
            continue
        st = db.get(Student, sid)
        if st is None:
            continue
        inv = S.create_invoice(db, student_id=sid, lines=_template_lines(v), source="assessment", currency=v.currency,
                               campus_id=st.campus_id, academic_year_id=academic_year_id or tpl.academic_year_id,
                               template_version_id=v.id, provenance={"template": tpl.code, "version": v.version_no},
                               actor=actor)
        created.append(inv.number)
    return {"created": len(created), "skipped_existing": skipped, "numbers": created[:50]}


def request_concession(db: Session, *, invoice_line_id, kind: str, amount_minor: int, reason: str, actor) -> Concession:
    ln = db.get(InvoiceLine, invoice_line_id)
    if ln is None:
        raise NotFound("Invoice line not found")
    if amount_minor <= 0 or amount_minor > ln.collectible_minor:
        raise Unprocessable("Concession exceeds collectible amount", code="concession_exceeds_due")
    c = Concession(tenant_id=db.info["tenant_id"], invoice_line_id=ln.id, kind=kind, amount_minor=amount_minor,
                   reason=reason, created_by=actor)
    db.add(c)
    db.flush()
    return c


def decide_concession(db: Session, c: Concession, *, approve: bool, actor) -> Concession:
    if c.status != "requested":
        raise Conflict("Concession already decided", code="invalid_state")
    if c.created_by == actor:
        raise Conflict("Maker cannot approve their own concession", code="self_approval")
    c.decided_by = actor
    if not approve:
        c.status = "rejected"
        return c
    ln = db.get(InvoiceLine, c.invoice_line_id, with_for_update=True)
    if c.amount_minor > ln.collectible_minor:
        raise Conflict("Concession now exceeds collectible amount", code="concession_exceeds_due")
    ln.concession_minor += c.amount_minor
    j = S.post_journal(db, ref=f"concession:{c.id}", lines=[("5200", c.amount_minor, 0, ln.student_id),
                                                           ("1200", 0, c.amount_minor, ln.student_id)],
                       memo=f"Concession {c.kind}", source_type="concession", source_id=c.id, currency=ln.currency)
    c.journal_id, c.status = j.id, "approved"
    db.flush()
    S.refresh_invoice_status(db, [ln.invoice_id])
    return c


def apply_late_fees(db: Session, *, as_of: date, flat_minor: int, grace_days: int, actor) -> dict:
    """Idempotent per invoice per month (deterministic invoice number)."""
    cutoff = as_of - timedelta(days=grace_days)
    created = []
    invs = db.scalars(select(Invoice).where(Invoice.source != "late_fee", Invoice.status.in_(["open", "partially_paid"]),
                                            Invoice.student_id.isnot(None))).all()
    for inv in invs:
        overdue = [ln for ln in db.scalars(select(InvoiceLine).where(InvoiceLine.invoice_id == inv.id))
                   if ln.due_date and ln.due_date < cutoff and ln.collectible_minor > 0 and not ln.disputed]
        if not overdue:
            continue
        number = f"LATE-{inv.number}-{as_of:%Y%m}"
        if db.scalar(select(Invoice.id).where(Invoice.number == number)):
            continue
        S.create_invoice(db, student_id=inv.student_id, number=number, source="late_fee", currency=inv.currency,
                         campus_id=inv.campus_id, credit_account="4200", provenance={"for_invoice": inv.number},
                         lines=[{"fee_head": "LATE", "description": f"Late fee for {inv.number}", "amount_minor": flat_minor,
                                 "due_date": as_of, "priority": 900}], actor=actor)
        created.append(number)
    return {"created": created}


def create_quotation(db: Session, v: FeeTemplateVersion, applicant_ref: str, valid_days: int, actor) -> FeeQuotation:
    if v.status != "published":
        raise Conflict("Only published fee versions can be quoted", code="invalid_state")
    lines = [{"fee_head": ln["fee_head"], "amount_minor": int(ln["amount_minor"])} for ln in v.lines]
    q = FeeQuotation(tenant_id=db.info["tenant_id"], number=S.next_number(db, "QUO", "QUO-"), template_version_id=v.id,
                     applicant_ref=applicant_ref, total_minor=sum(ln["amount_minor"] for ln in lines), currency=v.currency,
                     lines=lines, expires_at=datetime.now(UTC) + timedelta(days=valid_days), created_by=actor)
    db.add(q)
    db.flush()
    return q


def accept_quotation(db: Session, q: FeeQuotation, actor) -> Invoice:
    if q.accepted_at:
        raise Conflict("Quotation already accepted", code="invalid_state")
    if q.expires_at < datetime.now(UTC):
        raise Conflict("Quotation has expired; request a fresh quotation", code="quotation_expired")
    q.accepted_at = datetime.now(UTC)
    return S.create_invoice(db, student_id=None, applicant_ref=q.applicant_ref, source="admission", currency=q.currency,
                            template_version_id=None, provenance={"quotation": q.number},
                            lines=[{**ln, "due_date": institution_today()} for ln in q.lines], actor=actor)


# --------------------------------------------------------------------------------------------- flex plans
def create_plan(db: Session, *, invoice: Invoice, deposit_minor: int, count: int, first_due: date, actor) -> InstallmentPlan:
    total = sum(ln.collectible_minor for ln in db.scalars(select(InvoiceLine).where(InvoiceLine.invoice_id == invoice.id)))
    if total <= 0 or deposit_minor < 0 or deposit_minor >= total or count < 1 or count > 24:
        raise Unprocessable("Invalid instalment plan", code="plan_invalid")
    plan = InstallmentPlan(tenant_id=invoice.tenant_id, student_id=invoice.student_id, invoice_id=invoice.id,
                           total_minor=total, deposit_minor=deposit_minor, currency=invoice.currency, created_by=actor,
                           terms={"count": count, "interval_months": 1, "fees": "no hidden fees; terms shown before consent"})
    db.add(plan)
    db.flush()
    each, rem = divmod(total - deposit_minor, count)
    seq = 0
    if deposit_minor:
        db.add(Installment(tenant_id=plan.tenant_id, plan_id=plan.id, seq=0, due_date=institution_today(), amount_minor=deposit_minor,
                           status="due"))
    for i in range(count):
        seq = i + 1
        m = first_due.month - 1 + i
        due = date(first_due.year + m // 12, m % 12 + 1, min(first_due.day, 28))
        db.add(Installment(tenant_id=plan.tenant_id, plan_id=plan.id, seq=seq, due_date=due,
                           amount_minor=each + (rem if i == count - 1 else 0)))
    db.flush()
    return plan


def plan_out(db: Session, plan: InstallmentPlan) -> dict:
    insts = db.scalars(select(Installment).where(Installment.plan_id == plan.id).order_by(Installment.seq)).all()
    paid = sum(i.paid_minor for i in insts)
    return {"id": str(plan.id), "invoice_id": str(plan.invoice_id), "status": plan.status, "total_minor": plan.total_minor,
            "deposit_minor": plan.deposit_minor, "paid_minor": paid, "due_minor": plan.total_minor - paid,
            "currency": plan.currency, "terms": plan.terms,
            "installments": [{"id": str(i.id), "seq": i.seq, "due_date": i.due_date.isoformat(), "amount_minor": i.amount_minor,
                              "paid_minor": i.paid_minor, "status": i.status} for i in insts]}


# --------------------------------------------------------------------------------------------- ledger / periods
def trial_balance(db: Session, period: str | None = None) -> dict:
    stmt = (select(JournalLine.account_code, JournalLine.currency, func.sum(JournalLine.debit_minor),
                   func.sum(JournalLine.credit_minor))
            .join(Journal, Journal.id == JournalLine.journal_id).group_by(JournalLine.account_code, JournalLine.currency)
            .order_by(JournalLine.account_code))
    if period:
        stmt = stmt.where(Journal.period == period)
    names = {a.code: a.name for a in db.scalars(select(LedgerAccount))}
    rows = [{"account": c, "name": names.get(c, c), "currency": cur, "debit_minor": int(d or 0), "credit_minor": int(cr or 0),
             "balance_minor": int(d or 0) - int(cr or 0)} for c, cur, d, cr in db.execute(stmt)]
    totals: dict = {}
    for r in rows:
        t = totals.setdefault(r["currency"], {"debit_minor": 0, "credit_minor": 0})
        t["debit_minor"] += r["debit_minor"]
        t["credit_minor"] += r["credit_minor"]
    return {"rows": rows, "totals": totals, "balanced": all(t["debit_minor"] == t["credit_minor"] for t in totals.values())}


def tally_csv(db: Session, period: str | None = None) -> str:
    """Tally-compatible voucher export (Date, Voucher No, Ledger, Dr, Cr, Narration). Formula-injection safe."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Date", "Voucher No", "Voucher Type", "Ledger", "Debit", "Credit", "Narration"])
    names = {a.code: a.name for a in db.scalars(select(LedgerAccount))}
    stmt = select(Journal).order_by(Journal.entry_date, Journal.ref)
    if period:
        stmt = stmt.where(Journal.period == period)
    for j in db.scalars(stmt):
        for ln in db.scalars(select(JournalLine).where(JournalLine.journal_id == j.id)):
            w.writerow([j.entry_date.strftime("%d-%m-%Y"), csv_safe(j.ref), csv_safe(j.source_type.title()),
                        csv_safe(names.get(ln.account_code, ln.account_code)), f"{ln.debit_minor / 100:.2f}",
                        f"{ln.credit_minor / 100:.2f}", csv_safe(j.memo)])
    return buf.getvalue()


def close_checklist(db: Session, p: FiscalPeriod) -> dict:
    """Fiscal close checklist (V4-12.03.01): open items that block closing, and balances the closer confirms."""
    from .models import ManualJournalRequest, PettyCashEntry, WriteOff

    end = datetime.combine(p.end_date, datetime.max.time(), UTC)
    cnt = lambda q: int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)  # noqa: E731
    pending = cnt(select(Payment.id).where(Payment.status == "pending_clearance", Payment.created_at <= end))
    suspense = cnt(select(BankStatementLine.id).where(BankStatementLine.status == "suspense",
                                                      BankStatementLine.value_date <= p.end_date))
    unposted = cnt(select(ManualJournalRequest.id).where(ManualJournalRequest.status == "requested",
                                                         ManualJournalRequest.created_at <= end))
    adjustments = cnt(select(WriteOff.id).where(WriteOff.status == "pending", WriteOff.created_at <= end)) + cnt(
        select(PettyCashEntry.id).where(PettyCashEntry.status == "pending", PettyCashEntry.created_at <= end))
    tb = trial_balance(db, p.code)
    bal = {r["account"]: r["balance_minor"] for r in tb["rows"]}
    return {"pending_cheques": pending, "unmatched_bank_lines": suspense, "unposted_journal_requests": unposted,
            "pending_adjustments": adjustments, "trial_balance_balanced": tb["balanced"],
            "receivables_minor": bal.get("1200", 0), "advances_minor": -bal.get("2100", 0),
            "deposits_held_minor": -bal.get("2300", 0), "suspense_minor": -bal.get("2200", 0)}


OPEN_ITEMS = ("pending_cheques", "unmatched_bank_lines", "unposted_journal_requests", "pending_adjustments")


def close_period(db: Session, p: FiscalPeriod, actor, lock: bool = False, *, acknowledge_open_items: bool = False,
                 reason: str | None = None) -> FiscalPeriod:
    cl = close_checklist(db, p)
    if not cl["trial_balance_balanced"]:
        raise Conflict("The trial balance does not balance; the period cannot close", code="trial_balance_unbalanced")
    open_items = {k: cl[k] for k in OPEN_ITEMS if cl[k]}
    if open_items:
        if lock:
            raise Conflict("A period with open items cannot be locked", code="open_items", details=open_items)
        if not acknowledge_open_items or not reason or len(reason.strip()) < 15:
            raise Conflict("The period has open items; acknowledge them with a reason to close", code="open_items",
                           details=open_items)
        cl["acknowledged_open_items"] = {"items": open_items, "reason": reason, "by": str(actor)}
    p.checklist = cl
    p.status, p.closed_by, p.reopen_until = ("locked" if lock else "closed"), actor, None
    return p


def reopen_period(db: Session, p: FiscalPeriod, actor, until: date) -> FiscalPeriod:
    if p.status == "open":
        raise Conflict("Period is already open", code="invalid_state")
    if p.closed_by == actor:
        raise Conflict("Reopening needs approval by someone other than the closer", code="self_approval")
    if until > institution_today() + timedelta(days=30):
        raise Unprocessable("Reopen window is limited to 30 days", code="reopen_window")
    p.reopen_until, p.status = until, "closed"
    return p


def tenant_of(db: Session) -> Tenant:
    return db.get(Tenant, db.info["tenant_id"])


def invoice_out(db: Session, inv: Invoice, lines: bool = True) -> dict:
    d = {"id": str(inv.id), "number": inv.number, "student_id": str(inv.student_id) if inv.student_id else None,
         "applicant_ref": inv.applicant_ref, "status": inv.status, "source": inv.source, "currency": inv.currency,
         "due_date": inv.due_date.isoformat() if inv.due_date else None, "provenance": inv.provenance}
    if lines:
        d["lines"] = [{"id": str(ln.id), "fee_head": ln.fee_head, "description": ln.description,
                       "amount_minor": ln.amount_minor, "concession_minor": ln.concession_minor, "paid_minor": ln.paid_minor,
                       "refunded_minor": ln.refunded_minor, "collectible_minor": ln.collectible_minor,
                       "due_date": ln.due_date.isoformat() if ln.due_date else None, "status": ln.status,
                       "disputed": ln.disputed}
                      for ln in db.scalars(select(InvoiceLine).where(InvoiceLine.invoice_id == inv.id)
                                           .order_by(InvoiceLine.due_date.asc().nulls_last(), InvoiceLine.priority))]
    return d


__all__ = ["DocumentIssue"]


def apply_advance(db: Session, student_id: uuid.UUID, actor, currency: str = "INR") -> dict:
    """Use a student's unallocated advance (excess credit, 2100) on their open dues, oldest payment first, in the
    normal due-date and priority order. Allocations are recorded against the original payments, so the original
    receipts stay the evidence of the money received; the journal moves the amount from 2100 to receivables."""
    pays = list(db.scalars(select(Payment).where(Payment.student_id == student_id, Payment.currency == currency,
                                                 Payment.status == "captured", Payment.unallocated_minor > 0)
                           .order_by(Payment.captured_at, Payment.id).with_for_update()))
    applied, by_invoice, used = 0, {}, []
    for pay in pays:
        if not S.open_lines(db, student_id, currency, lock=True):
            break
        allocs, remainder = S.plan_allocations(db, student_id, pay.unallocated_minor, currency)
        amt = pay.unallocated_minor - remainder
        if amt <= 0:
            continue
        for ln, a in allocs:
            db.add(Allocation(tenant_id=pay.tenant_id, payment_id=pay.id, invoice_line_id=ln.id, amount_minor=a))
            ln.paid_minor += a
            by_invoice[ln.invoice_id] = by_invoice.get(ln.invoice_id, 0) + a
        pay.unallocated_minor = remainder
        j = S.post_journal(db, ref=f"advance:{pay.id}:{uuid.uuid4().hex[:8]}",
                           lines=[("2100", amt, 0, student_id), ("1200", 0, amt, student_id)],
                           memo="Advance applied to dues", source_type="advance", source_id=pay.id,
                           currency=currency, campus_id=pay.campus_id)
        used.append({"payment_id": str(pay.id), "applied_minor": amt, "journal_id": str(j.id),
                     "lines": [{"invoice_line_id": str(ln.id), "amount_minor": a} for ln, a in allocs]})
        applied += amt
    db.flush()
    S.refresh_invoice_status(db, by_invoice.keys())
    S.apply_to_installments(db, set(by_invoice), by_invoice)
    return {"applied_minor": applied, "payments": used, "balance": S.student_balance(db, student_id)}
