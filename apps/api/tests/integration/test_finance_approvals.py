"""Maker-checker for money changes (V4-12.02.01/.02): receipt cancellation, salary bank account changes, budget
exceptions on purchase requests. Synthetic data only."""
from __future__ import annotations

import uuid

from sqlalchemy import text

from tests.integration.w4_support import add_member, set_features

from .test_w1_finance import ACC, _invoice, _student

F = "/api/v1/finance"


def _collect(s, sid: str, amount: int) -> dict:
    r = s.post(f"{F}/collections", headers={"Idempotency-Key": uuid.uuid4().hex},
               json={"student_id": sid, "tenders": [{"mode": "cash", "amount_minor": amount}]})
    assert r.status_code == 201, r.text
    return r.json()["payments"][0]


def _paid(db, sid: str) -> int:
    db.rollback()
    v = db.execute(text("SELECT coalesce(sum(l.paid_minor), 0) FROM fee_invoice_line l JOIN fee_invoice i ON i.id = l.invoice_id "
                        "WHERE i.student_id = :s"), {"s": sid}).scalar()
    db.rollback()
    return int(v)


def test_receipt_cancellation_needs_a_second_person(login, owner_db):
    sid = _student(owner_db, "school-a", 9)
    acc = login(ACC)
    _invoice(acc, sid, 90000)
    c = login("cashier@school-a.example")
    o = login("owner@school-a.example")
    shift = c.post(f"{F}/shifts", json={"counter": "Approvals test"}).json()
    try:
        pay = _collect(c, sid, 40000)
        rid = pay["receipt"]["id"]
        before = _paid(owner_db, sid)
        # one person cannot cancel alone: a request with a reason comes first
        assert acc.post(f"/api/v1/receipts/{rid}/cancel", json={}).json()["error"]["code"] == "no_cancel_request"
        assert c.post(f"/api/v1/receipts/{rid}/cancel-request", json={"reason": "x"}).status_code == 422
        req = c.post(f"/api/v1/receipts/{rid}/cancel-request", json={"reason": "Wrong student selected at the counter"})
        assert req.status_code == 200 and req.json()["cancel_pending"] is True, req.text
        assert c.post(f"/api/v1/receipts/{rid}/cancel-request", json={"reason": "again please"}
                      ).json()["error"]["code"] == "cancel_pending"
        assert c.post(f"/api/v1/receipts/{rid}/cancel", json={}).status_code == 403  # cashier cannot cancel
        # a rejection clears the request and leaves the receipt valid
        rej = acc.post(f"/api/v1/receipts/{rid}/cancel", json={"approve": False, "note": "Collected correctly"}).json()
        assert rej["financial_status"] == "valid" and rej["cancel_pending"] is False
        assert _paid(owner_db, sid) == before
        c.post(f"/api/v1/receipts/{rid}/cancel-request", json={"reason": "Wrong student selected at the counter"})
        done = acc.post(f"/api/v1/receipts/{rid}/cancel", json={"approve": True})
        assert done.status_code == 200 and done.json()["financial_status"] == "cancelled", done.text
        assert _paid(owner_db, sid) == before - 40000  # dues are open again

        # the person who collected the money cannot approve its cancellation, even when someone else asked
        ashift = acc.post(f"{F}/shifts", json={"counter": "Accounts desk"}).json()
        try:
            p2 = _collect(acc, sid, 10000)
            r2 = p2["receipt"]["id"]
            c.post(f"/api/v1/receipts/{r2}/cancel-request", json={"reason": "Duplicate entry by accounts"})
            assert acc.post(f"/api/v1/receipts/{r2}/cancel", json={}).json()["error"]["code"] == "second_person_required"
            assert o.post(f"/api/v1/receipts/{r2}/cancel", json={}).json()["financial_status"] == "cancelled"
        finally:
            acc.post(f"{F}/shifts/{ashift['id']}/close", json={"counted_cash_minor": 10000})
        audit = owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action IN "
                                      "('documents.receipt_cancel_requested','documents.receipt_cancel_rejected',"
                                      "'documents.receipt_cancelled') AND target_id = :r"), {"r": rid}).scalar()
        assert audit == 4
    finally:
        c.post(f"{F}/shifts/{shift['id']}/close", json={"counted_cash_minor": 40000})


def test_salary_bank_change_needs_payroll_approval(login, owner_db):
    hr = login("hr@college-c.example")
    pay = login("payroll@college-c.example")
    t = login("teacher@college-c.example")
    emp = owner_db.execute(text("SELECT e.id::text, e.bank_account_last4 FROM employee e JOIN app_user u ON u.id = e.user_id "
                                "WHERE u.email = 'teacher@college-c.example'")).first()
    owner_db.rollback()
    P = "/api/v1/people"
    try:
        assert hr.post(f"{P}/employees/{emp[0]}/bank-change", json={"new_last4": "12a4", "bank_name": "SBI", "reason": "New account"}
                       ).status_code == 422
        r = hr.post(f"{P}/employees/{emp[0]}/bank-change", json={"new_last4": "4321", "bank_name": "State Bank",
                                                               "reason": "Employee opened a salary account"})
        assert r.status_code == 201, r.text
        assert hr.post(f"{P}/employees/{emp[0]}/bank-change", json={"new_last4": "9999", "bank_name": "Other",
                                                                  "reason": "Second change"}).json()["error"]["code"] == "bank_change_pending"
        assert hr.post(f"{P}/bank-changes/{r.json()['id']}/decide", json={"approve": True}).status_code == 403
        # nothing changes until it is approved
        assert owner_db.execute(text("SELECT bank_account_last4 FROM employee WHERE id = :e"), {"e": emp[0]}).scalar() == emp[1]
        owner_db.rollback()
        ok = pay.post(f"{P}/bank-changes/{r.json()['id']}/decide", json={"approve": True, "note": "Checked passbook copy"})
        assert ok.status_code == 200 and ok.json()["status"] == "approved"
        assert owner_db.execute(text("SELECT bank_account_last4 FROM employee WHERE id = :e"), {"e": emp[0]}).scalar() == "4321"
        owner_db.rollback()
        # an employee can ask for their own change; payroll can reject it
        mine = t.post(f"{P}/me/bank-change", json={"new_last4": "7777", "bank_name": "Canara Bank", "reason": "Moved branch"})
        assert mine.status_code == 201, mine.text
        rej = pay.post(f"{P}/bank-changes/{mine.json()['id']}/decide", json={"approve": False, "note": "No proof attached"})
        assert rej.json()["status"] == "rejected"
        assert owner_db.execute(text("SELECT bank_account_last4 FROM employee WHERE id = :e"), {"e": emp[0]}).scalar() == "4321"
        owner_db.rollback()
        listed = pay.get(f"{P}/bank-changes").json()
        assert listed["can_approve"] is True and {x["status"] for x in listed["items"]} >= {"approved", "rejected"}
    finally:
        owner_db.rollback()
        owner_db.execute(text("UPDATE employee SET bank_account_last4 = :l WHERE id = :e"), {"l": emp[1], "e": emp[0]})
        owner_db.commit()


def test_purchase_requests_are_checked_against_budget(login, owner_db):
    set_features(login, "college-c", {"campus.inventory": "on", "campus.procurement": "on", "finance.budget": "on"})
    add_member(owner_db, "college-c", "campusadmin@college-c.example", "campus_admin", mfa=True)
    o = login("owner@college-c.example")
    acc = login("accounts@college-c.example")
    ca = login("campusadmin@college-c.example")
    head = f"Lab supplies {uuid.uuid4().hex[:4]}"
    b = acc.post(f"{F}/budgets", json={"fiscal_year": "2026-27", "head": head, "amount_minor": 100000,
                                       "approval_limit_minor": 60000})
    assert b.status_code == 201, b.text
    bid = b.json()["id"]
    assert acc.post(f"{F}/budgets", json={"fiscal_year": "2026-27", "head": head, "amount_minor": 1}).json()["error"]["code"] == "budget_exists"
    store = login("store@college-c.example")
    item = o.post("/api/v1/campus/inventory/items", json={"code": f"BK{uuid.uuid4().hex[:4]}", "name": "Beakers", "category": "consumable"}).json()

    def pr(amount: int) -> dict:
        r = store.post("/api/v1/campus/procurement/requests", json={"title": "Beakers", "budget_id": bid,
                                                                "lines": [{"item_id": item["id"], "qty": 1, "est_unit_minor": amount}]})
        assert r.status_code == 201, r.text
        return r.json()

    first = pr(50000)
    assert first["budget_check"]["exception"] is False
    assert ca.post(f"/api/v1/campus/procurement/requests/{first['id']}/approve").json()["over_budget"] is False
    second = pr(55000)  # 50,000 + 55,000 > 100,000
    assert {w["code"] for w in second["budget_check"]["why"]} == {"over_budget"}
    refused = ca.post(f"/api/v1/campus/procurement/requests/{second['id']}/approve")
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "budget_exception_required"
    third = pr(70000)  # above the per-request limit as well
    assert {w["code"] for w in third["budget_check"]["why"]} == {"over_budget", "over_approval_limit"}
    assert store.post(f"/api/v1/campus/procurement/requests/{second['id']}/approve").status_code == 403
    # the owner holds finance.budget.approve: the exception goes through, marked and audited
    fx = o.post(f"/api/v1/campus/procurement/requests/{second['id']}/approve")
    assert fx.status_code == 200 and fx.json()["over_budget"] is True, fx.text
    assert owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action = 'procurement.pr.approved' "
                                 "AND target_id = :p"), {"p": second["id"]}).scalar() == 1
    owner_db.rollback()
    got = acc.get(f"{F}/budgets", params={"fiscal_year": "2026-27"}).json()["items"]
    row = next(x for x in got if x["id"] == bid)
    assert row["committed_minor"] == 105000 and row["available_minor"] == -5000
    low = acc.put(f"{F}/budgets/{bid}", json={"fiscal_year": "2026-27", "head": head, "amount_minor": 10000})
    assert low.json()["error"]["code"] == "below_committed"
    assert ca.get(f"{F}/budgets").status_code == 403
