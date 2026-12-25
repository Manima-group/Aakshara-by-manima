"""Finance tie-out (V4-12.05.02): ledger, receivables, receipts, settlements and bank suspense totals are compared and
every difference is explained by named items. A staff-recorded transfer is linked to its later bank credit instead of
being matched (and collected) a second time. Synthetic data only."""
from __future__ import annotations

import uuid

from sqlalchemy import text

from aakshara.core.clock import institution_today

from .test_w1_finance import ACC, _invoice, _student

T = "/api/v1/finance/reconciliation/tie-out"


def _checks(a):
    r = a.get(T)
    assert r.status_code == 200, r.text
    return r.json(), {c["check"]: c for c in r.json()["checks"]}


def test_tie_out_explains_differences_and_links_recorded_transfers(login, owner_db):
    a = login(ACC)
    assert login("teacher@school-a.example").get(T).status_code == 403
    body, by = _checks(a)
    assert {"receivables", "receipts", "settlements", "bank_suspense"} <= set(by)
    assert body["all_tie"] is True, [c for c in body["checks"] if c["unexplained_minor"]]
    for c in body["checks"]:
        assert c["difference_minor"] == c["left"]["amount_minor"] - c["right"]["amount_minor"]
        assert c["unexplained_minor"] == c["difference_minor"] - sum(e["amount_minor"] for e in c["explained"])

    sid = _student(owner_db, "school-a", 5)
    inv = _invoice(a, sid, 90000)
    line = inv["lines"][0]["id"]
    c = login("cashier@school-a.example")
    shift = c.post("/api/v1/finance/shifts", json={"opening_float_minor": 0}).json()
    ref = f"UTR-TIE-{uuid.uuid4().hex[:6]}"
    r = c.post("/api/v1/finance/collections", json={"student_id": sid, "tenders": [
        {"mode": "transfer", "amount_minor": 90000, "reference": ref}],
        "allocations": [{"invoice_line_id": line, "amount_minor": 90000}]}, headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 201, r.text
    pay = r.json()["payments"][0]["payment_id"]
    c.post(f"/api/v1/finance/shifts/{shift['id']}/close", json={"counted_cash_minor": 0})
    body, by = _checks(a)
    sus = by["bank_suspense"]
    waiting = next(e for e in sus["explained"] if e["reason"].startswith("Transfers recorded"))
    assert any(i["reference"] == ref and i["amount_minor"] == -90000 for i in waiting["items"])
    assert body["all_tie"] is True
    # the bank statement arrives: the credit is linked to the recorded transfer, not left in suspense to match again
    left0, right0 = sus["left"]["amount_minor"], sus["right"]["amount_minor"]
    imp = a.post("/api/v1/finance/bank-lines/import", json={"items": [
        {"bank_ref": ref, "amount_minor": 90000, "value_date": institution_today().isoformat()},
        {"bank_ref": f"NEFT-TIE-{uuid.uuid4().hex[:6]}", "amount_minor": 7700, "value_date": institution_today().isoformat()}]})
    assert imp.status_code == 200, imp.text
    got = {i["bank_ref"]: i for i in imp.json()["imported"]}
    assert got[ref]["linked_payment_id"] == pay
    assert ref not in {b["bank_ref"] for b in a.get("/api/v1/finance/bank-lines").json()}
    body, by = _checks(a)
    sus = by["bank_suspense"]
    assert sus["right"]["amount_minor"] == right0 + 7700  # only the unknown credit waits in suspense
    assert sus["left"]["amount_minor"] == left0 + 90000 + 7700
    waiting = next(e for e in sus["explained"] if e["reason"].startswith("Transfers recorded"))
    assert all(i["reference"] != ref for i in waiting["items"])
    assert body["all_tie"] is True
    # receipts still tie: one valid receipt for the one captured transfer
    n = owner_db.execute(text("SELECT count(*) FROM receipt WHERE payment_id = :p AND financial_status = 'valid'"),
                         {"p": pay}).scalar()
    assert n == 1
