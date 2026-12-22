"""Finance acceptance checks that prove single spec sentences (V4-11 / V4-12)."""
from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from aakshara.core.clock import institution_today
from tests.integration.test_w1_finance import ACC, _q, _tid

F = "/api/v1/finance"


def test_quotation_acceptance_is_not_payment(login, owner_db):
    """V4-11.01.03: a quotation is versioned and expires; accepting it raises an invoice, never a payment."""
    a = login(ACC)
    v = a.get(f"{F}/fee-templates").json()[0]["versions"][0]
    q = a.post(f"{F}/quotations", json={"template_version_id": v["id"], "applicant_ref": "APP-QA-1"}).json()
    assert q["expires_at"] and q.get("template_version_id", v["id"]) == v["id"]
    pays_before = _q(owner_db, "SELECT count(*) FROM payment").scalar()
    inv = a.post(f"{F}/quotations/{q['id']}/accept")
    assert inv.status_code == 200, inv.text
    inv = inv.json()
    assert inv["status"] != "paid"
    assert sum(ln.get("paid_minor", 0) for ln in inv["lines"]) == 0
    assert _q(owner_db, "SELECT count(*) FROM payment").scalar() == pays_before
    assert _q(owner_db, "SELECT count(*) FROM payment_allocation al JOIN fee_invoice_line il ON il.id = al.invoice_line_id "
                        "WHERE il.invoice_id = :i", i=inv["id"]).scalar() == 0


def test_online_order_does_not_reduce_due_without_verified_webhook(login, owner_db):
    """V4-11.02.04 / V4-11.02.05: creating an order or returning from checkout never reduces dues or issues a receipt;
    only a signature-verified provider event does (see test_sec19_payment_webhooks)."""
    g = login("parent@school-a.example")
    kid = next(s for s in g.get(f"{F}/guardian/fee-summary").json()["students"] if s["can_pay"] and s["open_lines"])
    line = kid["open_lines"][-1]
    due_before = kid["balance"]["due_minor"]
    receipts_before = _q(owner_db, "SELECT count(*) FROM receipt").scalar()
    r = g.post(f"{F}/orders", json={"student_id": kid["student_id"], "invoice_line_ids": [line["id"]], "amount_minor": 1},
               headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 201, r.text
    assert r.json()["status"] in ("created", "pending")
    after = next(s for s in g.get(f"{F}/guardian/fee-summary").json()["students"] if s["student_id"] == kid["student_id"])
    assert after["balance"]["due_minor"] == due_before
    assert _q(owner_db, "SELECT count(*) FROM receipt").scalar() == receipts_before


def test_sandbox_simulator_cannot_settle_in_production(app, login, monkeypatch):
    """V4-11.02.04 / SEC-19: in production the checkout simulator is gone and sandbox signatures never verify,
    so nothing but a real provider's signed webhook can reduce a due."""
    from aakshara.config import get_settings
    from aakshara.modules.finance.providers import SignatureError, resolve_secret

    g = login("parent@school-a.example")
    kid = next(s for s in g.get(f"{F}/guardian/fee-summary").json()["students"] if s["can_pay"] and s["open_lines"])
    o = g.post(f"{F}/orders", json={"student_id": kid["student_id"], "invoice_line_ids": [kid["open_lines"][-1]["id"]],
                                    "amount_minor": 1}, headers={"Idempotency-Key": uuid.uuid4().hex}).json()
    monkeypatch.setattr(get_settings(), "env", "production")
    assert g.post(f"{F}/orders/{o['id']}/sandbox-complete", json={}).status_code == 404
    with pytest.raises(SignatureError):
        resolve_secret("sandbox", "sandbox-school-a", None)


def test_closed_period_rejects_postings_and_reopen_is_scoped_and_audited(login, owner_db):
    """V4-12.03.02: a closed period refuses postings; reopening needs a second person, has an end date, is audited;
    a locked period cannot be reopened."""
    from aakshara.core.errors import Conflict
    from aakshara.modules.finance import service as S

    tid = _tid(owner_db, "school-a")
    pid = uuid.uuid4()
    owner_db.execute(text("INSERT INTO fiscal_period (id, tenant_id, created_at, code, start_date, end_date, status, checklist) "
                          "VALUES (:i, :t, now(), 'FY2019-20', '2019-04-01', '2020-03-31', 'open', '{}')"), {"i": pid, "t": tid})
    owner_db.commit()
    try:
        a = login(ACC)
        assert a.post(f"{F}/periods/{pid}/close", json={}).json()["status"] == "closed"
        owner_db.rollback()
        with pytest.raises(Conflict) as e:
            S.assert_period_open(owner_db, date(2019, 6, 1))
        assert e.value.code == "period_closed"
        until = (institution_today() + timedelta(days=2)).isoformat()
        assert a.post(f"{F}/periods/{pid}/reopen", json={"until": until, "reason": "fix"}).status_code == 409
        o = login("owner@school-a.example")
        assert o.post(f"{F}/periods/{pid}/reopen", json={"until": until, "reason": "Audit fix"}).status_code == 200
        owner_db.rollback()
        assert S.assert_period_open(owner_db, date(2019, 6, 1)) == "FY2019-20"  # open only until the end date
        assert _q(owner_db, "SELECT count(*) FROM audit_event WHERE action='finance.period_reopened' AND target_id=:i "
                            "AND reason='Audit fix'", i=str(pid)).scalar() == 1
        owner_db.execute(text("UPDATE fiscal_period SET status='locked', reopen_until=NULL WHERE id=:i"), {"i": pid})
        owner_db.commit()
        r = o.post(f"{F}/periods/{pid}/reopen", json={"until": until, "reason": "Again"})
        assert r.status_code == 409 and r.json()["error"]["code"] == "period_locked"
    finally:
        owner_db.rollback()
        owner_db.execute(text("DELETE FROM fiscal_period WHERE id=:i"), {"i": pid})
        owner_db.commit()


def test_manual_journal_maker_cannot_approve_own(login):
    """V4-12.02.02 / V4-12.02.04 (journal postings): the maker of a manual journal cannot approve it."""
    o = login("owner@school-a.example")
    m = o.post(f"{F}/ledger/journal-requests", json={"memo": "Self approval check", "lines": [
        {"account": "1110", "credit_minor": 100}, {"account": "2200", "debit_minor": 100}]}).json()
    r = o.post(f"{F}/ledger/journal-requests/{m['id']}/approve")
    assert r.status_code == 409 and r.json()["error"]["code"] == "self_approval"
    a = login(ACC)
    assert a.post(f"{F}/ledger/journal-requests/{m['id']}/reject", json={"reason": "Test cleanup"}).status_code in (200, 403)
    if o.get(f"{F}/ledger/journal-requests", params={"status": "requested"}).status_code == 200:
        pr = login("principal@school-a.example")
        pr.post(f"{F}/ledger/journal-requests/{m['id']}/reject", json={"reason": "Test cleanup"})


def test_cashier_cannot_approve_own_shift_variance(login, owner_db):
    """V4-12.02.02 (cashier reversal / drawer variance): the cashier who closed a shift cannot approve it."""
    c = login("cashier@school-a.example")
    cur = c.get(f"{F}/shifts/current")
    if cur.status_code == 200 and cur.json() and cur.json().get("id"):
        shift = cur.json()
    else:
        shift = c.post(f"{F}/shifts", json={"opening_float_minor": 0}).json()
    closed = c.post(f"{F}/shifts/{shift['id']}/close", json={"counted_cash_minor": 1}).json()
    assert closed["status"] in ("closed", "pending_approval")
    assert c.post(f"{F}/shifts/{shift['id']}/approve").status_code in (403, 409)
    assert login(ACC).post(f"{F}/shifts/{shift['id']}/approve").json()["status"] == "approved"


def test_auto_allocation_by_due_date_then_head_priority_and_excess_kept_as_advance(login, owner_db):
    """V4-11.01.05: without explicit allocations a collection pays the oldest due first, then by fee-head priority
    (TUITION 10 before EXAM 40); anything beyond all dues stays on the payment as an unallocated advance."""
    from tests.integration.test_w1_finance import _student

    sid = _student(owner_db, "school-a", 9)
    a = login(ACC)
    inv = a.post(f"{F}/invoices", json={"student_id": sid, "lines": [
        {"fee_head": "EXAM", "amount_minor": 30000, "description": "Exam fee", "due_date": "2001-01-01"},
        {"fee_head": "TUITION", "amount_minor": 50000, "description": "Tuition", "due_date": "2001-01-01"},
        {"fee_head": "MISC", "amount_minor": 10000, "description": "Older misc", "due_date": "2000-06-01"}]})
    assert inv.status_code == 201, inv.text
    lines = {ln["fee_head"]: ln["id"] for ln in inv.json()["lines"]}
    c = login("cashier@school-a.example")
    cur = c.get(f"{F}/shifts/current").json()
    shift = cur if (cur and cur.get("id")) else c.post(f"{F}/shifts", json={"opening_float_minor": 0}).json()
    try:
        _collect_and_check(a, c, owner_db, sid, lines)
    finally:  # leave no open shift behind (other tests expect the cashier to start with none)
        c.post(f"{F}/shifts/{shift['id']}/close", json={"counted_cash_minor": 0})
        a.post(f"{F}/shifts/{shift['id']}/approve")


def _collect_and_check(a, c, owner_db, sid, lines):
    r = c.post(f"{F}/collections", json={"student_id": sid, "tenders": [{"mode": "cash", "amount_minor": 40000}]},
               headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 201, r.text
    pid = r.json()["payments"][0]["payment_id"]
    alloc = dict(_q(owner_db, "SELECT invoice_line_id::text, amount_minor FROM payment_allocation WHERE payment_id=:p", p=pid).all())
    assert alloc == {lines["MISC"]: 10000, lines["TUITION"]: 30000}  # oldest first, then priority; EXAM untouched
    due = a.get(f"{F}/students/{sid}/balance").json()["due_minor"]
    r = c.post(f"{F}/collections", json={"student_id": sid, "tenders": [{"mode": "cash", "amount_minor": due + 777}]},
               headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 201, r.text
    pid2 = r.json()["payments"][0]["payment_id"]
    assert _q(owner_db, "SELECT unallocated_minor FROM payment WHERE id=:p", p=pid2).scalar() == 777
    assert a.get(f"{F}/students/{sid}/balance").json()["due_minor"] == 0
