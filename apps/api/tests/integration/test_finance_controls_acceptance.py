"""Finance acceptance (V4-12.05.03): two approvers acting on one refund at once give exactly one approval; amounts
above an approver's limit are refused; when fee creation is switched off, history (balances, receipts, refunds)
stays readable while new invoices are refused. Synthetic data only."""
from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import text

from .test_w1_finance import ACC, _invoice, _student
from .w4_support import set_features

F = "/api/v1/finance"


def _paid_line(login, owner_db, n, amount=200000):
    a = login(ACC)
    sid = _student(owner_db, "school-a", n)
    inv = _invoice(a, sid, amount)
    line = inv["lines"][0]["id"]
    c = login("cashier@school-a.example")
    shift = c.post(f"{F}/shifts", json={"opening_float_minor": 0}).json()
    r = c.post(f"{F}/collections", json={"student_id": sid, "tenders": [{"mode": "cash", "amount_minor": amount}],
                                         "allocations": [{"invoice_line_id": line, "amount_minor": amount}]},
               headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 201, r.text
    c.post(f"{F}/shifts/{shift['id']}/close", json={"counted_cash_minor": amount})
    return a, sid, line, r.json()["payments"][0]


def test_concurrent_refund_approvals_give_exactly_one(login, owner_db):
    a, sid, line, pay = _paid_line(login, owner_db, 14)
    rf = a.post(f"{F}/refunds", json={"payment_id": pay["payment_id"], "invoice_line_id": line, "amount_minor": 50000,
                                       "reason": "Duplicate charge"}).json()
    p, o = login("principal@school-a.example"), login("owner@school-a.example")
    body = {"version": rf["version"]}
    with ThreadPoolExecutor(2) as ex:
        res = [f.result() for f in [ex.submit(p.post, f"{F}/refunds/{rf['id']}/approve", json=body),
                                    ex.submit(o.post, f"{F}/refunds/{rf['id']}/approve", json=body)]]
    codes = sorted(r.status_code for r in res)
    assert codes == [200, 409], [r.text for r in res]
    assert next(r for r in res if r.status_code == 409).json()["error"]["code"] in ("stale_version", "invalid_state")
    assert owner_db.execute(text("SELECT count(*) FROM journal WHERE ref = :r"), {"r": f"refund:{rf['id']}"}).scalar() <= 1
    # a stale screen cannot approve or reject what was already decided
    assert p.post(f"{F}/refunds/{rf['id']}/reject", json={"version": rf["version"], "reason": "Too late to reject"}).status_code == 409


def test_approval_limit_refuses_amounts_above_the_approvers_limit(login, owner_db):
    a, sid, line, _ = _paid_line(login, owner_db, 15, amount=100)
    o = login("owner@school-a.example")
    assert o.put(f"{F}/approval-limits", json={"action": "write_off", "role": "principal", "max_minor": 1000,
                                                "reason": "Principal writes off small amounts only"}).status_code == 200
    inv = _invoice(a, sid, 500000)
    ev = a.c.post(f"{F}/evidence", files={"file": ("note.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
                  headers={"X-CSRF-Token": a.csrf}).json()["file_id"]
    wo = a.post(f"{F}/write-offs", json={"invoice_line_id": inv["lines"][0]["id"], "amount_minor": 400000,
                                          "reason": "Family left the city; dues not recoverable", "evidence_file_id": ev})
    assert wo.status_code == 201, wo.text
    r = login("principal@school-a.example").post(f"{F}/write-offs/{wo.json()['id']}/decide",
                                                 json={"approve": True, "note": "Agreed by management"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "over_approval_limit"
    assert r.json()["error"]["details"]["limit_minor"] == 1000


def test_fees_switched_off_keeps_history_and_refuses_new_invoices(login, owner_db):
    a, sid, line, pay = _paid_line(login, owner_db, 16, amount=7000)
    set_features(login, "school-a", {"finance.fees": "off"})
    try:
        a = login(ACC)
        r = a.post(f"{F}/invoices", json={"student_id": sid, "lines": [{"fee_head": "MISC", "amount_minor": 100,
                                                                         "description": "After switch-off"}]})
        assert r.status_code == 403 and r.json()["error"]["code"] == "feature_not_enabled"
        assert a.get(f"{F}/students/{sid}/balance").status_code == 200  # history stays readable
        assert a.get(f"/api/v1/receipts/{pay['receipt']['id']}").status_code == 200
        assert a.get(f"{F}/refunds").status_code == 200
    finally:
        set_features(login, "school-a", {"finance.fees": "on"})
    assert login(ACC).post(f"{F}/invoices", json={"student_id": sid, "lines": [
        {"fee_head": "MISC", "amount_minor": 100, "description": "Back on"}]}).status_code == 201
