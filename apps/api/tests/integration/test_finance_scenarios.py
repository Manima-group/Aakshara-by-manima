"""Finance scenarios from the spec's expected-outcome tables (A-06..A-09, A-21, V4-11/12) that had no test."""
from __future__ import annotations

import uuid

from tests.integration.test_w1_finance import ACC, _dispatch, _invoice, _q, _student, _tid

F = "/api/v1/finance"


def _paid_online(login, owner_db, n, amount, lines=None):
    """Invoice + sandbox online payment for student n; returns (session, sid, line_ids, payment_id)."""
    sid = _student(owner_db, "school-a", n)
    a = login(ACC)
    if lines:
        inv = a.post(f"{F}/invoices", json={"student_id": sid, "lines": lines}).json()
    else:
        inv = _invoice(a, sid, amount)
    ids = [ln["id"] for ln in inv["lines"]]
    o = a.post(f"{F}/orders", json={"student_id": sid, "invoice_line_ids": ids},
               headers={"Idempotency-Key": uuid.uuid4().hex}).json()
    assert a.post(f"{F}/orders/{o['id']}/sandbox-complete", json={}).status_code == 200
    _dispatch(_tid(owner_db, "school-a"))
    pid = _q(owner_db, "SELECT id FROM payment WHERE order_id=:o", o=o["id"]).scalar()
    return a, sid, ids, str(pid), o


def _journals_balance(owner_db):
    bad = _q(owner_db, "SELECT j.id FROM journal j JOIN journal_line l ON l.journal_id=j.id GROUP BY j.id "
                       "HAVING sum(l.debit_minor) <> sum(l.credit_minor) LIMIT 1").first()
    assert bad is None


def test_lost_full_chargeback_reverses_without_deleting(login, owner_db):
    """A-21.06.02 / A-09.05.04: a chargeback changes validity and reopens dues; the payment and receipt remain."""
    a, sid, ids, pid, _ = _paid_online(login, owner_db, 13, 400000)
    due0 = a.get(f"{F}/students/{sid}/balance").json()["due_minor"]
    cb = a.post(f"{F}/payments/{pid}/chargebacks", json={"amount_minor": 400000, "provider_ref": "CB-1"})
    assert cb.status_code == 201, cb.text
    assert _q(owner_db, "SELECT status FROM payment WHERE id=:p", p=pid).scalar() == "disputed"
    assert a.post(f"{F}/payments/{pid}/chargebacks", json={"amount_minor": 400001}).status_code == 422
    assert a.post(f"{F}/chargebacks/{cb.json()['id']}/resolve", json={"outcome": "lost"}).json()["status"] == "lost"
    assert _q(owner_db, "SELECT status FROM payment WHERE id=:p", p=pid).scalar() == "reversed"
    assert a.get(f"{F}/students/{sid}/balance").json()["due_minor"] == due0 + 400000
    assert _q(owner_db, "SELECT financial_status FROM receipt WHERE payment_id=:p", p=pid).scalar() == "reversed"
    assert a.post(f"{F}/chargebacks/{cb.json()['id']}/resolve", json={"outcome": "won"}).status_code == 409
    _journals_balance(owner_db)


def test_lost_partial_chargeback_takes_back_only_the_disputed_amount(login, owner_db):
    """A-09.05.04: a partial chargeback must not reverse the whole payment; won chargebacks restore the payment."""
    a, sid, ids, pid, _ = _paid_online(login, owner_db, 14, 0, lines=[
        {"fee_head": "TUITION", "amount_minor": 300000, "description": "Tuition"},
        {"fee_head": "EXAM", "amount_minor": 100000, "description": "Exam"}])
    due0 = a.get(f"{F}/students/{sid}/balance").json()["due_minor"]
    won = a.post(f"{F}/payments/{pid}/chargebacks", json={"amount_minor": 50000}).json()
    assert a.post(f"{F}/chargebacks/{won['id']}/resolve", json={"outcome": "won"}).json()["status"] == "won"
    assert _q(owner_db, "SELECT status FROM payment WHERE id=:p", p=pid).scalar() == "captured"
    cb = a.post(f"{F}/payments/{pid}/chargebacks", json={"amount_minor": 70000}).json()
    assert a.post(f"{F}/chargebacks/{cb['id']}/resolve", json={"outcome": "lost"}).json()["status"] == "lost"
    assert _q(owner_db, "SELECT status FROM payment WHERE id=:p", p=pid).scalar() == "captured"
    assert a.get(f"{F}/students/{sid}/balance").json()["due_minor"] == due0 + 70000
    live = _q(owner_db, "SELECT coalesce(sum(amount_minor),0) FROM payment_allocation WHERE payment_id=:p AND NOT reversed",
              p=pid).scalar()
    assert live == 400000 - 70000
    assert _q(owner_db, "SELECT financial_status FROM receipt WHERE payment_id=:p", p=pid).scalar() == "valid"
    assert _q(owner_db, "SELECT count(*) FROM journal WHERE ref=:r", r=f"chargeback:{cb['id']}").scalar() == 1
    # what is left can still be charged back or refunded, but never more than remains
    assert a.post(f"{F}/payments/{pid}/chargebacks", json={"amount_minor": 400000 - 70000 + 1}).status_code == 422
    _journals_balance(owner_db)


def test_failed_checkout_and_late_failure_event_never_change_dues(login, owner_db):
    """A-09.05.02 / A-21.05.01 / A-21.05.03: a failed payment issues nothing; a failure arriving after capture
    (out of order) does not undo the confirmed collection."""
    sid = _student(owner_db, "school-a", 15)
    a = login(ACC)
    inv = _invoice(a, sid, 120000)
    due0 = a.get(f"{F}/students/{sid}/balance").json()["due_minor"]
    o = a.post(f"{F}/orders", json={"student_id": sid, "invoice_line_ids": [inv["lines"][0]["id"]]},
               headers={"Idempotency-Key": uuid.uuid4().hex}).json()
    assert a.post(f"{F}/orders/{o['id']}/sandbox-complete", json={"outcome": "failed"}).status_code == 200
    _dispatch(_tid(owner_db, "school-a"))
    assert a.get(f"{F}/orders/{o['id']}").json()["status"] == "failed"
    assert a.get(f"{F}/students/{sid}/balance").json()["due_minor"] == due0
    assert _q(owner_db, "SELECT count(*) FROM payment WHERE order_id=:o AND status='captured'", o=o["id"]).scalar() == 0
    assert _q(owner_db, "SELECT count(*) FROM receipt r JOIN payment p ON p.id=r.payment_id WHERE p.order_id=:o",
              o=o["id"]).scalar() == 0

    a2, sid2, _, pid, o2 = _paid_online(login, owner_db, 16, 90000)
    due_paid = a2.get(f"{F}/students/{sid2}/balance").json()["due_minor"]
    r = a2.post(f"{F}/orders/{o2['id']}/sandbox-complete", json={"outcome": "failed"})
    assert r.status_code in (200, 409)
    _dispatch(_tid(owner_db, "school-a"))
    assert a2.get(f"{F}/orders/{o2['id']}").json()["status"] == "paid"
    assert _q(owner_db, "SELECT status FROM payment WHERE id=:p", p=pid).scalar() == "captured"
    assert a2.get(f"{F}/students/{sid2}/balance").json()["due_minor"] == due_paid


def test_each_instalment_gets_its_own_receipt(login, owner_db):
    """A-21.01.02 / A-21.01.01: every verified instalment payment issues one receipt for the amount actually paid."""
    sid = _student(owner_db, "school-a", 17)
    a = login(ACC)
    inv = _invoice(a, sid, 300000)
    plan = a.post(f"{F}/flex/plans", json={"invoice_id": inv["id"], "deposit_minor": 0, "count": 3,
                                           "first_due": "2027-02-10"}).json()
    numbers = []
    for inst in plan["installments"][:2]:
        o = a.post(f"{F}/orders", json={"student_id": sid, "installment_id": inst["id"]},
                   headers={"Idempotency-Key": uuid.uuid4().hex}).json()
        a.post(f"{F}/orders/{o['id']}/sandbox-complete", json={})
        _dispatch(_tid(owner_db, "school-a"))
        row = _q(owner_db, "SELECT r.number, p.amount_minor FROM receipt r JOIN payment p ON p.id=r.payment_id "
                           "WHERE p.order_id=:o", o=o["id"]).all()
        assert len(row) == 1 and row[0].amount_minor == inst["amount_minor"]
        numbers.append(row[0].number)
    assert len(set(numbers)) == 2


def test_unmatched_bank_transfer_has_no_student_receipt_until_matched(login, owner_db):
    """A-21.05.04 / A-21.02.04 / A-07.02.04: an unmatched transfer sits in suspense with no receipt."""
    a = login(ACC)
    ref = f"NEFT-{uuid.uuid4().hex[:8]}"
    b = a.post(f"{F}/bank-lines/import", json={"items": [{"bank_ref": ref, "amount_minor": 45000,
                                                         "value_date": "2026-07-05"}]}).json()
    line = b["imported"][0]["id"]
    sus = a.get(f"{F}/reconciliation/variance").json()["suspense"]
    assert any(x.get("bank_ref") == ref or x.get("id") == line for x in sus)
    assert _q(owner_db, "SELECT count(*) FROM payment WHERE reference=:r", r=ref).scalar() == 0
    m = a.post(f"{F}/bank-lines/{line}/match", json={"student_id": _student(owner_db, "school-a", 18)}).json()
    assert m["receipt"]["number"]
    assert not any(x.get("bank_ref") == ref for x in a.get(f"{F}/reconciliation/variance").json()["suspense"])


def test_money_is_stored_as_integer_minor_units_with_currency(owner_db):
    """A-06.04.01: every *_minor column is an integer type; money tables carry a currency."""
    cols = _q(owner_db, "SELECT table_name, column_name, data_type FROM information_schema.columns "
                        "WHERE table_schema='public' AND column_name LIKE '%\\_minor'").all()
    assert cols and all(c.data_type in ("integer", "bigint") for c in cols), [c for c in cols if c.data_type not in ("integer", "bigint")]
    for t in ("fee_invoice_line", "payment", "payment_order", "refund", "journal_line"):
        assert _q(owner_db, "SELECT count(*) FROM information_schema.columns WHERE table_name=:t AND column_name='currency'",
                  t=t).scalar() == 1, t


def test_expired_checkout_issues_nothing_but_a_late_capture_is_still_recorded(login, owner_db):
    """A-07.03.01 / A-21.05.01: an unpaid order expires without touching dues; if the provider still captures money
    afterwards the payment is recorded (never lost), with its receipt."""
    from sqlalchemy import text

    from aakshara.db import scoped_session
    from aakshara.workers.jobs import expire_orders_for_tenant

    sid = _student(owner_db, "school-a", 20)
    a = login(ACC)
    inv = _invoice(a, sid, 70000)
    due0 = a.get(f"{F}/students/{sid}/balance").json()["due_minor"]
    o = a.post(f"{F}/orders", json={"student_id": sid, "invoice_line_ids": [inv["lines"][0]["id"]]},
               headers={"Idempotency-Key": uuid.uuid4().hex}).json()
    owner_db.execute(text("UPDATE payment_order SET expires_at = now() - interval '1 minute' WHERE id=:o"), {"o": o["id"]})
    owner_db.commit()
    tid = _tid(owner_db, "school-a")
    with scoped_session(tenant_id=tid) as db:
        assert expire_orders_for_tenant(tid, db) >= 1
    assert a.get(f"{F}/orders/{o['id']}").json()["status"] == "expired"
    assert a.get(f"{F}/students/{sid}/balance").json()["due_minor"] == due0
    assert _q(owner_db, "SELECT count(*) FROM receipt r JOIN payment p ON p.id=r.payment_id WHERE p.order_id=:o",
              o=o["id"]).scalar() == 0
    # the provider captures anyway (customer paid at the last second): money is recorded, not dropped
    assert a.post(f"{F}/orders/{o['id']}/sandbox-complete", json={}).status_code == 200
    _dispatch(tid)
    assert _q(owner_db, "SELECT count(*) FROM payment WHERE order_id=:o AND status='captured'", o=o["id"]).scalar() == 1
    assert a.get(f"{F}/students/{sid}/balance").json()["due_minor"] == due0 - 70000
