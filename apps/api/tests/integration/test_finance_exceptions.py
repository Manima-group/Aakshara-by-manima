"""Finance exceptions (V4-12.02.03/05): approval limits are set per institution and role by the owner; debt write-offs
and petty cash top-ups need evidence or a cash count, a different approver and a limit that covers the amount; each
approval posts a balanced journal. Ledger records only. Synthetic data only."""
from __future__ import annotations

from sqlalchemy import text

from .test_w1_finance import ACC, _invoice, _student
from .test_w3_lms import PDF
from .w4_support import add_member

F = "/api/v1/finance"


def _up(s):
    r = s.c.post(f"{F}/evidence", files={"file": ("voucher.pdf", PDF, "application/pdf")}, headers={"X-CSRF-Token": s.csrf})
    assert r.status_code == 201, r.text
    return r.json()["file_id"]


def test_write_off_needs_evidence_second_person_and_a_covering_limit(login, owner_db):
    add_member(owner_db, "school-a", "accounts2@school-a.example", "accountant", mfa=True)
    a, a2 = login(ACC), login("accounts2@school-a.example")
    o, p = login("owner@school-a.example"), login("principal@school-a.example")
    sid = _student(owner_db, "school-a", 14)
    inv = _invoice(a, sid, 500000)
    line = str(owner_db.execute(text("SELECT id FROM fee_invoice_line WHERE invoice_id = :i"), {"i": inv["id"]}).scalar())
    owner_db.rollback()
    body = {"invoice_line_id": line, "amount_minor": 200000, "reason": "Family relocated abroad; uncollectable",
            "evidence_file_id": _up(a)}
    assert a.post(f"{F}/write-offs", json={**body, "amount_minor": 900000}).json()["error"]["code"] == "over_due"
    assert a2.post(f"{F}/write-offs", json={**body, "evidence_file_id": _up(a)}).json()["error"]["code"] == \
        "evidence_invalid"  # someone else's upload
    w = a.post(f"{F}/write-offs", json=body)
    assert w.status_code == 201 and w.json()["status"] == "pending", w.text
    wid = w.json()["id"]
    assert a.post(f"{F}/write-offs/{wid}/decide", json={"approve": True}).json()["error"]["code"] == "separation_of_duties"
    # no limit configured: nobody but the owner can approve
    assert a2.post(f"{F}/write-offs/{wid}/decide", json={"approve": True}).json()["error"]["code"] == "over_approval_limit"
    assert p.put(f"{F}/approval-limits", json={"action": "write_off", "role": "accountant", "max_minor": 100000,
                                               "reason": "Board resolution 7"}).status_code == 403
    assert o.put(f"{F}/approval-limits", json={"action": "write_off", "role": "accountant", "max_minor": 100000,
                                               "reason": "Board resolution 7"}).status_code == 200
    assert a2.post(f"{F}/write-offs/{wid}/decide", json={"approve": True}).json()["error"]["code"] == "over_approval_limit"
    o.put(f"{F}/approval-limits", json={"action": "write_off", "role": "accountant", "max_minor": 300000,
                                        "reason": "Board resolution 8"})
    ok = a2.post(f"{F}/write-offs/{wid}/decide", json={"approve": True, "note": "Within limit"})
    assert ok.status_code == 200 and ok.json()["status"] == "approved" and ok.json()["journal_id"], ok.text
    j = owner_db.execute(text("SELECT account_code, debit_minor, credit_minor FROM journal_line WHERE journal_id = :j "
                              "ORDER BY account_code"), {"j": ok.json()["journal_id"]}).all()
    assert [tuple(x) for x in j] == [("1200", 0, 200000), ("5500", 200000, 0)]
    due = owner_db.execute(text("SELECT amount_minor - concession_minor - paid_minor - refunded_minor FROM "
                                "fee_invoice_line WHERE id = :l"), {"l": line}).scalar()
    assert due == 300000
    assert any(x["action"] == "write_off" and x["max_minor"] == 300000 for x in o.get(f"{F}/approval-limits").json())


def test_petty_cash_book_vouchers_count_variance_and_top_up_approval(login, owner_db):
    owner_db.execute(text("DELETE FROM petty_cash_entry"))
    owner_db.commit()
    c = login("cashier@school-a.example")
    o, p = login("owner@school-a.example"), login("principal@school-a.example")
    assert c.post(f"{F}/petty-cash/expenses", json={"amount_minor": 500, "description": "Chalk boxes",
                                                    "evidence_file_id": _up(login(ACC))}).status_code in (403, 422)
    first = c.post(f"{F}/petty-cash/replenish", json={"amount_minor": 1000000, "counted_minor": 0,
                                                      "description": "Opening float"}).json()
    assert first["status"] == "pending" and first["variance_minor"] == 0
    assert c.post(f"{F}/petty-cash/{first['id']}/decide", json={"approve": True}).status_code == 403
    assert o.post(f"{F}/petty-cash/{first['id']}/decide", json={"approve": True}).json()["book_balance_minor"] == 1000000
    ev = c.c.post(f"{F}/evidence", files={"file": ("bill.pdf", PDF, "application/pdf")}, headers={"X-CSRF-Token": c.csrf})
    assert ev.status_code == 201, ev.text
    e = c.post(f"{F}/petty-cash/expenses", json={"amount_minor": 120000, "description": "Plumber for staff room",
                                                 "evidence_file_id": ev.json()["file_id"]})
    assert e.status_code == 201, e.text
    assert c.get(f"{F}/petty-cash").json()["book_balance_minor"] == 880000
    r = c.post(f"{F}/petty-cash/replenish", json={"amount_minor": 120000, "counted_minor": 870000, "description": "Top up"})
    assert r.json()["error"]["code"] == "variance_reason_required"
    r = c.post(f"{F}/petty-cash/replenish", json={"amount_minor": 120000, "counted_minor": 870000,
                                                  "description": "Top up; Rs 100 short, receipt for auto fare lost"})
    assert r.status_code == 201 and r.json()["variance_minor"] == 10000
    assert p.post(f"{F}/petty-cash/{r.json()['id']}/decide", json={"approve": True}).json()["error"]["code"] == \
        "over_approval_limit"
    o.put(f"{F}/approval-limits", json={"action": "petty_cash_replenish", "role": "principal", "max_minor": 200000,
                                        "reason": "Petty cash policy v1"})
    ok = p.post(f"{F}/petty-cash/{r.json()['id']}/decide", json={"approve": True}).json()
    assert ok["status"] == "approved" and ok["book_balance_minor"] == 870000 + 120000
