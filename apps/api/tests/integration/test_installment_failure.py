"""Instalment failure (V4-11.04.04): a failed online payment for an instalment leaves that instalment and the
invoice due, issues no receipt, and the family can pay the same instalment again. Sandbox provider only."""
from __future__ import annotations

import uuid

from .test_w1_finance import ACC, _dispatch, _invoice, _student, _tid
from .w4_support import set_features

F = "/api/v1/finance"


def test_failed_installment_payment_changes_nothing_and_can_be_retried(login, owner_db):
    set_features(login, "school-a", {"finance.flex": "on"})
    sid = _student(owner_db, "school-a", 9)
    a = login(ACC)
    inv = _invoice(a, sid, 90_000)
    plan = a.post(f"{F}/flex/plans", json={"invoice_id": inv["id"], "deposit_minor": 0, "count": 3,
                                           "first_due": "2099-02-01"}).json()
    first = plan["installments"][0]
    tid = _tid(owner_db, "school-a")
    receipts_before = len(a.get("/api/v1/receipts", params={"student_id": sid}).json()["items"])

    o = a.post(f"{F}/orders", json={"student_id": sid, "installment_id": first["id"]},
               headers={"Idempotency-Key": uuid.uuid4().hex}).json()
    assert o["amount_minor"] == first["amount_minor"]
    assert a.post(f"{F}/orders/{o['id']}/sandbox-complete", json={"outcome": "failed"}).status_code == 200
    _dispatch(tid)
    got = a.get(f"{F}/flex/plans/{plan['id']}").json()
    assert got["paid_minor"] == 0 and got["installments"][0]["paid_minor"] == 0
    assert got["installments"][0]["status"] != "paid"
    assert len(a.get("/api/v1/receipts", params={"student_id": sid}).json()["items"]) == receipts_before

    retry = a.post(f"{F}/orders", json={"student_id": sid, "installment_id": first["id"]},
                   headers={"Idempotency-Key": uuid.uuid4().hex}).json()
    assert retry["id"] != o["id"] and retry["amount_minor"] == first["amount_minor"]
    assert a.post(f"{F}/orders/{retry['id']}/sandbox-complete", json={}).status_code == 200
    _dispatch(tid)
    got = a.get(f"{F}/flex/plans/{plan['id']}").json()
    assert got["paid_minor"] == first["amount_minor"] and got["installments"][0]["status"] == "paid"
    assert got["installments"][1]["paid_minor"] == 0  # the next instalment is untouched
    assert len(a.get("/api/v1/receipts", params={"student_id": sid}).json()["items"]) == receipts_before + 1
