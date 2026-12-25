"""Security deposit refund (V4-12.02.05): refunding a caution deposit needs evidence and a second person, and the
refund comes out of 2300 Security deposits held (never out of income). Synthetic data only."""
from __future__ import annotations

import uuid

from sqlalchemy import text

from .test_w1_finance import ACC, _student

F = "/api/v1/finance"
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def test_deposit_refund_needs_evidence_second_person_and_debits_deposits_held(login, owner_db):
    a = login(ACC)
    sid = _student(owner_db, "school-a", 13)
    inv = a.post(f"{F}/invoices", json={"student_id": sid, "lines": [
        {"fee_head": "DEPOSIT", "amount_minor": 300000, "description": "Caution deposit"}]})
    assert inv.status_code == 201, inv.text
    line = inv.json()["lines"][0]["id"]
    c = login("cashier@school-a.example")
    shift = c.post(f"{F}/shifts", json={"opening_float_minor": 0}).json()
    r = c.post(f"{F}/collections", json={"student_id": sid, "tenders": [{"mode": "cash", "amount_minor": 300000}],
                                         "allocations": [{"invoice_line_id": line, "amount_minor": 300000}]},
               headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 201, r.text
    pay = r.json()["payments"][0]["payment_id"]
    c.post(f"{F}/shifts/{shift['id']}/close", json={"counted_cash_minor": 300000})
    base = {"payment_id": pay, "invoice_line_id": line, "amount_minor": 250000,
            "reason": "Leaving school; 500 rupees kept for a damaged library book"}
    no_ev = a.post(f"{F}/refunds", json=base)
    assert no_ev.status_code == 422 and no_ev.json()["error"]["code"] == "evidence_required"
    up = a.c.post(f"{F}/evidence", files={"file": ("no-dues.pdf", PDF, "application/pdf")}, headers={"X-CSRF-Token": a.csrf})
    assert up.status_code == 201, up.text
    rf = a.post(f"{F}/refunds", json={**base, "evidence_file_id": up.json()["file_id"]})
    assert rf.status_code == 201 and rf.json()["deposit"] is True, rf.text
    rf = rf.json()
    assert owner_db.execute(text("SELECT count(*) FROM stored_file WHERE owner_type = 'refund' AND owner_id = :r"),
                            {"r": rf["id"]}).scalar() == 1
    assert a.post(f"{F}/refunds/{rf['id']}/approve", json={"version": rf["version"]}).json()["error"]["code"] == "self_approval"
    p = login("principal@school-a.example")
    done = p.post(f"{F}/refunds/{rf['id']}/approve", json={"version": rf["version"]}).json()
    if done["status"] == "submitted":  # counter refunds are confirmed once paid out
        done = p.post(f"{F}/refunds/{rf['id']}/confirm", json={"failed": False}).json()
    assert done["status"] == "succeeded"
    debit = owner_db.execute(text("""SELECT l.account_code FROM journal j JOIN journal_line l ON l.journal_id = j.id
        WHERE j.ref = :r AND l.debit_minor > 0"""), {"r": f"refund:{rf['id']}"}).scalars().all()
    assert debit == ["2300"]
    # the evidence file is bound to this refund and cannot be reused for another
    again = a.post(f"{F}/refunds", json={**base, "amount_minor": 10000, "evidence_file_id": up.json()["file_id"]})
    assert again.status_code == 422 and again.json()["error"]["code"] == "evidence_invalid"
