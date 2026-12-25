"""Advances, cancelled checkouts and receipt rendering (V4-11.01.05, A-07.03.01, A-23.04.03).
- Money paid beyond what was due is held as advance and can be applied to a later invoice (2100 -> 1200).
- A cancelled checkout changes nothing and issues no receipt; a capture that still arrives is recorded.
- A failed receipt render is retried without changing the receipt number or the payment.
Synthetic data only."""
from __future__ import annotations

import uuid

from sqlalchemy import text

from .test_w1_finance import ACC, _dispatch, _invoice, _q, _student, _tid

F = "/api/v1/finance"


def test_advance_is_applied_to_a_later_invoice(login, owner_db):
    a = login(ACC)
    sid = _student(owner_db, "school-a", 17)
    first = _invoice(a, sid, 50000)
    c = login("cashier@school-a.example")
    shift = c.post(f"{F}/shifts", json={"opening_float_minor": 0}).json()
    due0 = a.get(f"{F}/students/{sid}/balance").json()["due_minor"]
    r = c.post(f"{F}/collections", json={"student_id": sid, "tenders": [{"mode": "cash", "amount_minor": due0 + 80000}]},
               headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 201, r.text
    c.post(f"{F}/shifts/{shift['id']}/close", json={"counted_cash_minor": due0 + 80000})
    bal = a.get(f"{F}/students/{sid}/balance").json()
    assert bal["due_minor"] == 0 and bal["advance_minor"] >= 80000
    assert first["lines"]
    later = _invoice(a, sid, 60000)
    assert a.get(f"{F}/students/{sid}/balance").json()["due_minor"] == 60000
    assert login("teacher@school-a.example").post(f"{F}/students/{sid}/apply-advance").status_code == 403
    out = a.post(f"{F}/students/{sid}/apply-advance")
    assert out.status_code == 200, out.text
    assert out.json()["applied_minor"] == 60000
    bal = out.json()["balance"]
    assert bal["due_minor"] == 0 and bal["advance_minor"] >= 20000
    line = _q(owner_db, "SELECT status, paid_minor FROM fee_invoice_line WHERE id=:l", l=later["lines"][0]["id"]).one()
    assert line.paid_minor == 60000
    j = _q(owner_db, "SELECT j.id FROM journal j WHERE j.source_type='advance' AND j.source_id=:p",
           p=r.json()["payments"][0]["payment_id"]).scalar()
    legs = dict(_q(owner_db, "SELECT account_code, debit_minor - credit_minor FROM journal_line WHERE journal_id=:j", j=j).all())
    assert legs == {"2100": 60000, "1200": -60000}
    # nothing left to apply: a second run applies nothing and changes nothing
    again = a.post(f"{F}/students/{sid}/apply-advance").json()
    assert again["applied_minor"] == 0
    # one receipt for the one payment: applying an advance is not a new collection
    n = _q(owner_db, "SELECT count(*) FROM receipt WHERE payment_id=:p", p=r.json()["payments"][0]["payment_id"]).scalar()
    assert n == 1


def test_cancelled_checkout_changes_nothing_but_a_late_capture_is_recorded(login, owner_db):
    sid = _student(owner_db, "school-a", 18)
    a = login(ACC)
    inv = _invoice(a, sid, 45000)
    due0 = a.get(f"{F}/students/{sid}/balance").json()["due_minor"]
    o = a.post(f"{F}/orders", json={"student_id": sid, "invoice_line_ids": [inv["lines"][0]["id"]]},
               headers={"Idempotency-Key": uuid.uuid4().hex}).json()
    r = a.post(f"{F}/orders/{o['id']}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert a.post(f"{F}/orders/{o['id']}/cancel").json()["error"]["code"] == "invalid_state"
    assert a.get(f"{F}/students/{sid}/balance").json()["due_minor"] == due0
    assert _q(owner_db, "SELECT count(*) FROM receipt r JOIN payment p ON p.id=r.payment_id WHERE p.order_id=:o",
              o=o["id"]).scalar() == 0
    tid = _tid(owner_db, "school-a")
    assert a.post(f"{F}/orders/{o['id']}/sandbox-complete", json={}).status_code == 200
    _dispatch(tid)
    assert _q(owner_db, "SELECT count(*) FROM payment WHERE order_id=:o AND status='captured'", o=o["id"]).scalar() == 1
    assert a.get(f"{F}/students/{sid}/balance").json()["due_minor"] == due0 - 45000


def test_failed_receipt_render_is_retried_with_the_same_number(login, owner_db, monkeypatch):
    from aakshara.modules.documents import receipts as R

    real = R.render_receipt_bytes
    calls = {"n": 0}

    def flaky(db, r, copy_label=None):
        calls["n"] += 1
        raise RuntimeError("renderer unavailable (simulated)")

    sid = _student(owner_db, "school-a", 19)
    a = login(ACC)
    _invoice(a, sid, 3300)
    c = login("cashier@school-a.example")
    shift = c.post(f"{F}/shifts", json={"opening_float_minor": 0}).json()
    tid = _tid(owner_db, "school-a")
    _dispatch(tid)  # clear anything already queued
    monkeypatch.setattr(R, "render_receipt_bytes", flaky)
    res = c.post(f"{F}/collections", json={"student_id": sid, "tenders": [{"mode": "cash", "amount_minor": 3300}]},
                 headers={"Idempotency-Key": uuid.uuid4().hex})
    assert res.status_code == 201, res.text
    c.post(f"{F}/shifts/{shift['id']}/close", json={"counted_cash_minor": 3300})
    rc = res.json()["payments"][0]["receipt"]
    _dispatch(tid)
    assert calls["n"] >= 1
    ev = owner_db.execute(text("SELECT status, attempts FROM outbox_event WHERE dedupe_key = :k"),
                          {"k": f"render:{rc['id']}"}).one()
    assert ev.status == "pending" and ev.attempts >= 1  # retried later, not dropped
    pay = _q(owner_db, "SELECT status FROM payment WHERE id=:p", p=res.json()["payments"][0]["payment_id"]).scalar()
    assert pay == "captured"  # a rendering failure never touches the payment
    monkeypatch.setattr(R, "render_receipt_bytes", real)
    owner_db.execute(text("UPDATE outbox_event SET available_at = now() WHERE dedupe_key = :k"), {"k": f"render:{rc['id']}"})
    owner_db.commit()
    _dispatch(tid)
    row = _q(owner_db, "SELECT number, render_status, file_id FROM receipt WHERE id=:r", r=rc["id"]).one()
    assert row.number == rc["number"] and row.render_status == "rendered" and row.file_id is not None
    assert _q(owner_db, "SELECT count(*) FROM receipt WHERE payment_id=:p",
              p=res.json()["payments"][0]["payment_id"]).scalar() == 1
