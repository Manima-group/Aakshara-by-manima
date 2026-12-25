"""Fiscal close checklist (V4-12.03.01): closing a financial year checks uncleared cheques, unmatched bank lines,
manual journals and write-off/petty-cash requests still waiting, and reports receivables, advances and deposits.
Open items block the close unless acknowledged with a reason (recorded with the close) and always block locking.
The database already refuses an unbalanced journal. Synthetic data only."""
from __future__ import annotations

import uuid

from sqlalchemy import text

from .test_w1_finance import ACC
from .test_w2_academic_ops import _tid

F = "/api/v1/finance"


def test_fiscal_close_blocks_on_open_items_unless_acknowledged(login, owner_db):
    tid = _tid(owner_db, "school-a")
    pid, bank, mj = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    owner_db.execute(text("INSERT INTO fiscal_period (id, tenant_id, created_at, code, start_date, end_date, status, "
                          "checklist) VALUES (:i, :t, now(), 'FY2015-16', '2015-04-01', '2016-03-31', 'open', '{}')"),
                     {"i": pid, "t": tid})
    owner_db.execute(text("INSERT INTO bank_statement_line (id, tenant_id, created_at, bank_ref, amount_minor, currency, "
                          "value_date, status) VALUES (:b, :t, now(), 'SYN-2016-1', 5000, 'INR', '2016-03-30', 'suspense')"),
                     {"b": bank, "t": tid})
    owner_db.execute(text("INSERT INTO manual_journal_request (id, tenant_id, created_at, memo, lines, status) VALUES "
                          "(:m, :t, '2016-03-29', 'Synthetic accrual', '[]', 'requested')"), {"m": mj, "t": tid})
    owner_db.commit()
    try:
        a = login(ACC)
        cl = a.get(f"{F}/periods/{pid}/checklist").json()
        assert cl["unmatched_bank_lines"] >= 1 and cl["unposted_journal_requests"] >= 1
        assert cl["trial_balance_balanced"] is True and {"receivables_minor", "advances_minor",
                                                          "deposits_held_minor"} <= set(cl)
        r = a.post(f"{F}/periods/{pid}/close", json={})
        assert r.status_code == 409 and r.json()["error"]["code"] == "open_items"
        assert set(r.json()["error"]["details"]) >= {"unmatched_bank_lines", "unposted_journal_requests"}
        assert a.post(f"{F}/periods/{pid}/close", json={"acknowledge_open_items": True, "reason": "later"}
                      ).json()["error"]["code"] == "open_items"
        assert a.post(f"{F}/periods/{pid}/close", json={"lock": True, "acknowledge_open_items": True,
                                                        "reason": "Auditor asked to lock now"}).status_code == 409
        ok = a.post(f"{F}/periods/{pid}/close", json={"acknowledge_open_items": True,
                                                      "reason": "Bank credit under enquiry with branch; carried forward"})
        assert ok.status_code == 200 and ok.json()["status"] == "closed", ok.text
        ack = ok.json()["checklist"]["acknowledged_open_items"]
        assert ack["reason"].startswith("Bank credit") and "unmatched_bank_lines" in ack["items"]
    finally:
        owner_db.rollback()
        owner_db.execute(text("DELETE FROM bank_statement_line WHERE id = :b"), {"b": bank})
        owner_db.execute(text("DELETE FROM manual_journal_request WHERE id = :m"), {"m": mj})
        owner_db.commit()
