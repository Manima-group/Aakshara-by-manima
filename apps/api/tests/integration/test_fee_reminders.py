"""Aakshara Collect fee reminders (V4-11.02.06/07/08, A-07.05.01..03)."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import text

from aakshara.core.clock import institution_today
from tests.integration.test_w1_finance import ACC, _dispatch, _q, _student, _tid

from .w4_support import set_features

F = "/api/v1/finance"


def _reminders(owner_db, line_id):
    return {r[0] for r in _q(owner_db, "SELECT payload->>'stage' FROM outbox_event WHERE topic='connect.notification_requested' "
                                       "AND dedupe_key LIKE :k", k=f"fee-reminder:{line_id}:%").all()}


def test_reminders_by_stage_only_to_guardians_and_paused_for_disputes_and_hardship(login, owner_db):
    from aakshara.db import scoped_session
    from aakshara.workers.jobs import fee_reminders, fee_reminders_for_tenant

    set_features(login, "school-a", {"finance.collect": "on"})
    tid = _tid(owner_db, "school-a")
    g = login("parent@school-a.example", mfa=False)
    child = g.get(f"{F}/guardian/fee-summary").json()["students"][0]["student_id"]
    a = login(ACC)
    today = institution_today()
    inv = a.post(f"{F}/invoices", json={"student_id": child, "lines": [
        {"fee_head": "EXAM", "amount_minor": 11100, "description": "Due in 3 days", "due_date": str(today + timedelta(days=3))},
        {"fee_head": "MISC", "amount_minor": 22200, "description": "Due today", "due_date": str(today)},
        {"fee_head": "LATE", "amount_minor": 33300, "description": "7 days late", "due_date": str(today - timedelta(days=7))},
        {"fee_head": "TRANSPORT", "amount_minor": 44400, "description": "Disputed", "due_date": str(today)}]}).json()
    by = {ln["description"]: ln["id"] for ln in inv["lines"]}
    soon, due, late, disp = by["Due in 3 days"], by["Due today"], by["7 days late"], by["Disputed"]
    # a guardian disputes a line of their own child; another family cannot touch it
    assert login("parent2@school-a.example", mfa=False).post(f"{F}/invoice-lines/{disp}/dispute",
                                                              json={"reason": "Not using the bus"}).status_code == 404
    assert g.post(f"{F}/invoice-lines/{disp}/dispute", json={"reason": "Not using the bus"}).json()["disputed"] is True

    out = fee_reminders()
    assert out.get(str(tid), 0) >= 3
    assert _reminders(owner_db, soon) == {"before"} and _reminders(owner_db, due) == {"on"}
    assert _reminders(owner_db, late) == {"after"} and _reminders(owner_db, disp) == set()
    # idempotent: running again queues nothing new for the same lines
    before = _q(owner_db, "SELECT count(*) FROM outbox_event WHERE dedupe_key LIKE 'fee-reminder:%'").scalar()
    fee_reminders()
    assert _q(owner_db, "SELECT count(*) FROM outbox_event WHERE dedupe_key LIKE 'fee-reminder:%'").scalar() == before
    # delivered in-app to the child's guardians only, with neutral wording and no other family's data
    _dispatch(tid)
    # (other families' reminders may be due today too: look only at the reminders for this invoice's lines)
    keys = [f"fee-reminder:{x}:%" for x in (soon, due, late, disp)]
    rows = _q(owner_db, "SELECT d.recipient_type, d.recipient_id FROM message_delivery d WHERE d.event='fee_due' "
              "AND d.tenant_id=:t AND d.dedupe_key LIKE ANY(:k)", t=tid, k=keys).all()
    linked = {str(x[0]) for x in _q(owner_db, "SELECT guardian_id FROM guardian_student WHERE student_id=:s", s=child).all()}
    assert rows and all(r.recipient_type == "guardian" and str(r.recipient_id) in linked for r in rows)
    body = _q(owner_db, "SELECT body FROM message_template WHERE key='fee_due' AND channel='inapp' AND tenant_id=:t", t=tid).scalar()
    assert not any(w in body.lower() for w in ("legal", "penalty", "defaulter", "action will be taken"))

    # resolving the dispute lets the next stage remind again; an approved hardship pause stops reminders
    assert g.post(f"{F}/invoice-lines/{disp}/resolve-dispute", json={"reason": "x" * 6}).status_code == 403
    assert a.post(f"{F}/invoice-lines/{disp}/resolve-dispute", json={"reason": "Bus fee confirmed"}).json()["disputed"] is False
    sid2 = _student(owner_db, "school-a", 19)
    inv2 = a.post(f"{F}/invoices", json={"student_id": sid2, "lines": [
        {"fee_head": "TUITION", "amount_minor": 90000, "description": "Plan", "due_date": str(today)}]}).json()
    plan = a.post(f"{F}/flex/plans", json={"invoice_id": inv2["id"], "deposit_minor": 0, "count": 1,
                                           "first_due": str(today)}).json()
    assert a.post(f"{F}/flex/plans/{plan['id']}/pause", json={"reason": "Hardship approved"}).status_code == 200
    with scoped_session(tenant_id=tid) as db:
        fee_reminders_for_tenant(tid, db)
    assert _reminders(owner_db, inv2["lines"][0]["id"]) == set()
    assert a.post(f"{F}/flex/plans/{plan['id']}/resume", json={"reason": "Hardship ended"}).status_code == 200

    # finance.collect off: the job does nothing for this tenant
    set_features(login, "school-a", {"finance.collect": "off"})
    try:
        owner_db.execute(text("DELETE FROM outbox_event WHERE dedupe_key LIKE :k"), {"k": f"fee-reminder:{soon}:%"})
        owner_db.commit()
        assert str(tid) not in fee_reminders()
        assert _reminders(owner_db, soon) == set()
    finally:
        set_features(login, "school-a", {"finance.collect": "inherit"})
