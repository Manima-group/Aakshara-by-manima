"""Finance tie-out (V4-12.05.02): compare totals across the ledger, invoices, payments, receipts, gateway
settlements and bank suspense, and explain each difference by the items that cause it. Read-only."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..documents.models import Receipt
from .models import (
    BankStatementLine,
    Invoice,
    InvoiceLine,
    Journal,
    JournalLine,
    Payment,
    ReconciliationMatch,
    Settlement,
)

LIMIT = 50  # items listed per explanation; totals always cover everything


def _ledger(db: Session, code: str, currency: str, *, exclude_source: tuple[str, ...] = ()) -> int:
    q = (select(func.coalesce(func.sum(JournalLine.debit_minor - JournalLine.credit_minor), 0))
         .join(Journal, Journal.id == JournalLine.journal_id)
         .where(JournalLine.account_code == code, JournalLine.currency == currency))
    if exclude_source:
        q = q.where(Journal.source_type.not_in(exclude_source))
    return int(db.scalar(q) or 0)


def _ledger_by_source(db: Session, code: str, currency: str, sources: tuple[str, ...]) -> list[dict]:
    rows = db.execute(select(Journal.id, Journal.ref, Journal.source_type, Journal.entry_date,
                             func.sum(JournalLine.debit_minor - JournalLine.credit_minor))
                      .join(JournalLine, JournalLine.journal_id == Journal.id)
                      .where(JournalLine.account_code == code, JournalLine.currency == currency,
                             Journal.source_type.in_(sources))
                      .group_by(Journal.id).order_by(Journal.entry_date)).all()
    return [{"journal_id": str(j), "ref": r, "source": s, "date": d.isoformat(), "amount_minor": int(a)}
            for j, r, s, d, a in rows if a]


def _check(name: str, left_label: str, left: int, right_label: str, right: int, explained: list[dict]) -> dict:
    diff = left - right
    accounted = sum(e["amount_minor"] for e in explained)
    return {"check": name, "left": {"label": left_label, "amount_minor": left},
            "right": {"label": right_label, "amount_minor": right}, "difference_minor": diff,
            "explained": [{**e, "items": e["items"][:LIMIT], "item_count": len(e["items"])} for e in explained],
            "unexplained_minor": diff - accounted, "ties": diff == 0}


def tie_out(db: Session, currency: str = "INR") -> dict:
    checks = []

    # 1. Receivables: ledger 1200 against what is still collectible on posted invoice lines.
    lines = db.execute(select(Invoice.id, Invoice.number, Invoice.journal_id, InvoiceLine.amount_minor,
                              InvoiceLine.concession_minor, InvoiceLine.paid_minor, InvoiceLine.refunded_minor)
                       .join(InvoiceLine, InvoiceLine.invoice_id == Invoice.id)
                       .where(Invoice.currency == currency, Invoice.status != "cancelled",
                              InvoiceLine.status != "cancelled")).all()
    sub = sum(a - c - p - r for _, _, _, a, c, p, r in lines)
    unposted: dict = {}
    for iid, num, jid, a, c, p, r in lines:
        if jid is None and a - c - p - r:
            unposted.setdefault(iid, {"invoice": num, "amount_minor": 0})["amount_minor"] -= a - c - p - r
    manual = _ledger_by_source(db, "1200", currency, ("manual", "migration"))
    checks.append(_check("receivables", "Ledger 1200 Student fees receivable", _ledger(db, "1200", currency),
                         "Collectible on open invoices", sub, [
        {"reason": "Manual or migration journals posted straight to receivables",
         "amount_minor": sum(x["amount_minor"] for x in manual), "items": manual},
        {"reason": "Invoices not yet posted to the ledger", "amount_minor": sum(x["amount_minor"] for x in unposted.values()),
         "items": list(unposted.values())},
    ]))

    # 2. Receipts: every captured payment has exactly one valid receipt for the same amount.
    pays = db.execute(select(Payment.id, Payment.amount_minor, Payment.reference)
                      .where(Payment.currency == currency, Payment.status == "captured")).all()
    rec = {pid: amt for pid, amt in db.execute(select(Receipt.payment_id, func.sum(Receipt.amount_minor))
                                               .where(Receipt.currency == currency, Receipt.financial_status == "valid")
                                               .group_by(Receipt.payment_id))}
    paid_ids = {p for p, _, _ in pays}
    no_receipt = [{"payment_id": str(p), "reference": ref, "amount_minor": a - rec.get(p, 0)}
                  for p, a, ref in pays if a != rec.get(p, 0)]
    orphan = [{"payment_id": str(p), "amount_minor": -a} for p, a in rec.items() if p not in paid_ids]
    checks.append(_check("receipts", "Captured payments", sum(a for _, a, _ in pays), "Valid receipts",
                         sum(rec.values()), [
        {"reason": "Captured payments without a matching valid receipt", "amount_minor": sum(x["amount_minor"] for x in no_receipt),
         "items": no_receipt},
        {"reason": "Valid receipts whose payment is no longer captured (reversed, refunded or in dispute)",
         "amount_minor": sum(x["amount_minor"] for x in orphan), "items": orphan},
    ]))

    # 3. Gateway settlements: what the provider settled against the payments it matched.
    sts = db.scalars(select(Settlement).where(Settlement.currency == currency).order_by(Settlement.settled_on)).all()
    matched = {s.id: int(db.scalar(select(func.coalesce(func.sum(ReconciliationMatch.amount_minor), 0)).where(
        ReconciliationMatch.settlement_id == s.id, ReconciliationMatch.status == "matched")) or 0) for s in sts}
    var = [{"settlement_ref": s.settlement_ref, "settled_on": s.settled_on.isoformat(),
            "amount_minor": s.gross_minor - matched[s.id],
            "exceptions": [m.provider_payment_id for m in db.scalars(select(ReconciliationMatch).where(
                ReconciliationMatch.settlement_id == s.id, ReconciliationMatch.status != "matched"))][:LIMIT]}
           for s in sts if s.gross_minor != matched[s.id]]
    checks.append(_check("settlements", "Settled by the gateway (gross)", sum(s.gross_minor for s in sts),
                         "Matched to captured payments", sum(matched.values()), [
        {"reason": "Settlement lines not matched to a payment, or matched for a different amount",
         "amount_minor": sum(x["amount_minor"] for x in var), "items": var},
    ]))

    # 4. Bank suspense: ledger 2200 credit balance against unmatched bank credits still in suspense.
    susp = db.scalars(select(BankStatementLine).where(BankStatementLine.currency == currency,
                                                      BankStatementLine.status == "suspense")).all()
    linked = set(db.scalars(select(BankStatementLine.matched_payment_id).where(
        BankStatementLine.matched_payment_id.is_not(None))))
    waiting = [{"payment_id": str(p.id), "reference": p.reference, "amount_minor": -p.amount_minor}
               for p in db.scalars(select(Payment).where(Payment.currency == currency, Payment.mode == "transfer",
                                                         Payment.status.in_(("captured", "reversed", "disputed"))))
               if p.id not in linked]
    other = [{**x, "amount_minor": -x["amount_minor"]}
             for x in _ledger_by_source(db, "2200", currency, ("manual", "migration", "refund", "reversal", "chargeback"))]
    checks.append(_check("bank_suspense", "Ledger 2200 Unmatched receipts suspense (credit)",
                         -_ledger(db, "2200", currency), "Bank credits in suspense", sum(b.amount_minor for b in susp), [
        {"reason": "Transfers recorded by staff whose bank credit has not arrived on a statement yet",
         "amount_minor": sum(x["amount_minor"] for x in waiting), "items": waiting},
        {"reason": "Manual, migration, refund or reversal journals on the suspense account",
         "amount_minor": sum(x["amount_minor"] for x in other), "items": other},
    ]))
    return {"currency": currency, "checks": checks, "all_tie": all(c["unexplained_minor"] == 0 for c in checks)}
