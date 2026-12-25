"""Finance outbox handlers and obligation probes. Payload contracts: docs/contracts/outbox-topics.md."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import func, select

from aakshara.core.clock import institution_today

from ...core.errors import Unprocessable
from ...core.outbox import handler
from ..entitlements.service import obligation_probe
from ..students.models import Student
from . import ops
from . import service as S
from .models import Invoice, Payment, PaymentOrder, ProviderEvent, Refund


@handler("finance.provider_event")
def on_provider_event(db, tenant_id, payload):
    ops.process_provider_event(db, uuid.UUID(payload["provider_event_id"]))


def _existing(db, number: str):
    return db.scalar(select(Invoice).where(Invoice.number == number))


def _charge_key(payload: dict) -> str:
    """Module charges name their source; older events carried only {source: {type, id}} (they used to dead-letter)."""
    if payload.get("source_key"):
        return payload["source_key"]
    src = payload.get("source") or {}
    if src.get("type") and src.get("id"):
        return f"{src['type']}:{src['id']}"
    raise Unprocessable("Charge has no source", code="charge_source_missing")


def charge_number(source_key: str) -> str:
    return f"CHG-{S.stable_key(source_key)}"


@handler("finance.charge_requested")
def on_charge_requested(db, tenant_id, payload):
    """A module (transport, hostel, library fine, canteen, events...) asks finance to bill a student. Idempotent on
    source_key. A fee head the institution has not set up is billed as "Other charges" with the module's description."""
    from .models import FeeHead
    key = _charge_key(payload)
    number = charge_number(key)
    if _existing(db, number):
        return
    st = db.get(Student, uuid.UUID(payload["student_id"]))
    if st is None:
        raise Unprocessable("Unknown student", code="student_unknown")
    head = payload.get("fee_head") or payload.get("fee_head_code") or "MISC"
    if db.scalar(select(FeeHead.id).where(FeeHead.code == head)) is None:
        head = "MISC"
    S.create_invoice(db, student_id=st.id, number=number, source="charge", currency=payload.get("currency", "INR"),
                     campus_id=st.campus_id, provenance={"source_key": key, "module": payload.get("module"),
                                                         "source": payload.get("source")},
                     lines=[{"fee_head": head, "description": payload.get("description") or payload.get("reason"),
                             "amount_minor": int(payload["amount_minor"]),
                             "due_date": date.fromisoformat(payload["due_date"]) if payload.get("due_date") else institution_today()}])


@handler("finance.charge_cancelled")
def on_charge_cancelled(db, tenant_id, payload):
    """The service behind a module charge was cancelled (e.g. an event). The unpaid part is cancelled with a reversing
    journal; anything already collected is not refunded automatically but opens a refund request for the accountant,
    who refunds it against the original payment through the normal approval. Idempotent per charge line."""
    from ...core.outbox import emit
    from .models import InvoiceLine
    inv = _existing(db, charge_number(payload["source_key"]))
    if inv is None:
        return  # never billed: nothing to undo
    for ln in db.scalars(select(InvoiceLine).where(InvoiceLine.invoice_id == inv.id).with_for_update()):
        if ln.status == "cancelled":
            continue
        unpaid = ln.collectible_minor
        if unpaid > 0:
            S.post_journal(db, ref=f"chgcancel:{ln.id}", lines=[(S.head_account(db, ln.fee_head), unpaid, 0, ln.student_id),
                                                                ("1200", 0, unpaid, ln.student_id)],
                           memo=f"Charge cancelled: {payload.get('reason', '')}"[:200], source_type="invoice",
                           source_id=inv.id, currency=ln.currency, campus_id=inv.campus_id)
        if ln.paid_minor == 0:
            ln.status = "cancelled"
        else:
            ln.concession_minor += unpaid  # nothing further is due; the collected part waits for the refund decision
            emit(db, "finance.refund_requested", f"chgrefund:{ln.id}",
                 {"student_id": str(ln.student_id), "amount_minor": ln.paid_minor - ln.refunded_minor,
                  "currency": ln.currency, "reason": payload.get("reason") or "Charge cancelled",
                  "invoice_number": inv.number, "invoice_line_id": str(ln.id), "source": payload.get("source")},
                 tenant_id=tenant_id)
    db.flush()
    S.refresh_invoice_status(db, [inv.id])


@handler("finance.payroll_posting_requested")
def on_payroll_posting(db, tenant_id, payload):
    """Locked payroll run -> Dr Salaries / Cr Payroll payable (idempotent on run reference)."""
    gross = int(payload["gross_minor"])
    S.post_journal(db, ref=f"payroll:{payload['run_ref']}", lines=[("5300", gross, 0), ("2400", 0, gross)],
                   memo=f"Payroll {payload.get('period', payload['run_ref'])}", source_type="payroll",
                   source_id=payload.get("run_id"), currency=payload.get("currency", "INR"))


@handler("admissions.fee_due")
def on_admission_fee_due(db, tenant_id, payload):
    # Older events carried only the amount (no source_key/lines/applicant_ref): accept both shapes so none dead-letter.
    source_key = payload.get("source_key") or f"appfee:{payload['application_id']}"
    number = f"ADM-{S.stable_key(source_key)}"
    if _existing(db, number):
        return
    applicant_ref = payload.get("applicant_ref")
    if applicant_ref is None and payload.get("application_id"):
        from ..admissions.models import Application

        a = db.get(Application, uuid.UUID(payload["application_id"]))
        applicant_ref = a.application_no if a else None
    lines = payload.get("lines") or [{"fee_head": payload.get("fee_head_code", "APPLICATION"), "description": "Application fee",
                                      "amount_minor": payload["amount_minor"]}]
    sid = uuid.UUID(payload["student_id"]) if payload.get("student_id") else None
    deposit = all(ln.get("fee_head") == "DEPOSIT" for ln in lines)  # a seat deposit is held, not earned
    S.create_invoice(db, student_id=sid, applicant_ref=applicant_ref, number=number, source="admission",
                     currency=payload.get("currency", "INR"), credit_account="2300" if deposit else None,
                     provenance={"source_key": source_key, "application_id": payload.get("application_id")},
                     lines=[{"fee_head": ln.get("fee_head", "ADMISSION"), "description": ln.get("description"),
                             "amount_minor": int(ln["amount_minor"]), "due_date": institution_today()} for ln in lines])


@handler("migration.opening_balance")
def on_opening_balance(db, tenant_id, payload):
    """Opening dues (positive) or advance (negative). Provenance 'migration'; no paid receipt, no notifications."""
    amount = int(payload["amount_minor"])
    st = db.get(Student, uuid.UUID(payload["student_id"]))
    if st is None or amount == 0:
        raise Unprocessable("Invalid opening balance", code="opening_balance_invalid")
    as_of = date.fromisoformat(payload["as_of"]) if payload.get("as_of") else institution_today()
    # The migration engine sends {fee_head_code, source_ref}; older events had neither key and used to dead-letter.
    head = payload.get("fee_head") or payload.get("fee_head_code") or "MISC"
    source_key = payload.get("source_key") or f"ob:{head}:{payload['source_ref']}"
    key = S.stable_key(source_key)
    from .models import FeeHead
    if db.scalar(select(FeeHead.id).where(FeeHead.code == head)) is None:
        head = "MISC"
    if amount > 0:
        number = f"OPB-{key}"
        if _existing(db, number):
            return
        S.create_invoice(db, student_id=st.id, number=number, source="migration", campus_id=st.campus_id,
                         credit_account="3000", provenance={"provenance": "migration", "source_key": source_key,
                                                            "source_ref": payload.get("source_ref")},
                         lines=[{"fee_head": head, "description": "Opening balance (migrated)",
                                 "amount_minor": amount, "due_date": as_of}])
        return
    ref = f"opb-adv:{key}"
    if db.scalar(select(Payment.id).where(Payment.reference == ref)):
        return
    pay = Payment(tenant_id=st.tenant_id, student_id=st.id, campus_id=st.campus_id, mode="migration", status="captured",
                  amount_minor=-amount, unallocated_minor=-amount, currency="INR", reference=ref,
                  captured_at=datetime.now(UTC))
    db.add(pay)
    db.flush()
    j = S.post_journal(db, ref=ref, lines=[("3000", -amount, 0, st.id), ("2100", 0, -amount, st.id)],
                       memo="Opening advance (migrated)", source_type="migration", source_id=pay.id, entry_date=as_of)
    pay.journal_id = j.id


# ------------------------------------------------------------------ obligation probes (V4-04)
def _count(db, stmt) -> int:
    return int(db.scalar(stmt) or 0)


@obligation_probe("finance.pay")
def probe_pay(db, tenant_id):
    return {"pending_orders": _count(db, select(func.count()).select_from(PaymentOrder).where(PaymentOrder.status == "pending")),
            "unprocessed_provider_events": _count(db, select(func.count()).select_from(ProviderEvent).where(
                ProviderEvent.status.in_(["received", "flagged", "parked"]))),
            "open_refunds": _count(db, select(func.count()).select_from(Refund).where(
                Refund.status.in_(["requested", "approved", "submitted"])))}


@obligation_probe("finance.fees")
def probe_fees(db, tenant_id):
    return {"open_invoices": _count(db, select(func.count()).select_from(Invoice).where(
        Invoice.status.in_(["open", "partially_paid"]))),
            "advances_held": _count(db, select(func.count()).select_from(Payment).where(Payment.unallocated_minor > 0,
                                                                                         Payment.status == "captured"))}
