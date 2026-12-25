"""Academic year close (V4-07.03.01/02/04): statuses move draft > active > closing > locked > archived; locking checks a
closing checklist (attendance, corrections, exams, outcomes, fee disputes and reconciliation, library, hostel,
pending approvals); only the owner can lock with open items, with a reason that is recorded; academic close never
touches fiscal periods. Synthetic data only."""
from __future__ import annotations

from sqlalchemy import text

from .test_w2_academic_ops import A, _year

KEYS = {"attendance", "attendance_corrections", "exams", "enrollment", "fee_disputes", "fee_reconciliation", "library",
        "hostel", "approvals"}


def test_year_statuses_and_closing_checklist(login, owner_db):
    o = login("owner@school-a.example")
    p = login("principal@school-a.example")
    # a new, empty year walks the whole lifecycle; transitions out of order are refused
    y = o.post(f"{A}/years", json={"code": "2041-42", "start_date": "2041-06-01", "end_date": "2042-03-31"})
    assert y.status_code == 201, y.text
    yid = y.json()["id"]
    try:
        st = lambda s, **kw: p.post(f"{A}/years/{yid}/status", json={"status": s, "reason": "Synthetic close", **kw})  # noqa: E731
        assert st("locked").json()["error"]["code"] == "invalid_transition"
        assert st("active").json()["status"] == "active"
        assert st("closing").json()["status"] == "closing"
        cl = p.get(f"{A}/years/{yid}/closing-checklist").json()
        assert {i["key"] for i in cl["items"]} == KEYS and cl["clear"] is True
        assert st("locked").json() == {"status": "locked", "checklist_overridden": []}
        assert st("archived").json()["status"] == "archived"
        assert st("active").json()["error"]["code"] == "invalid_transition"
    finally:
        owner_db.execute(text("DELETE FROM academic_year WHERE id = :y"), {"y": yid})
        owner_db.commit()

    # the live year has open items: lock is refused, and only the owner may override with a reason
    cur = _year(owner_db, "school-a", "2026-27")
    fiscal_before = owner_db.execute(text("SELECT id, status FROM fiscal_period WHERE tenant_id = (SELECT tenant_id FROM "
                                          "academic_year WHERE id = :y) ORDER BY id"), {"y": cur}).all()
    owner_db.rollback()
    try:
        owner_db.execute(text("UPDATE academic_year SET status = 'closing' WHERE id = :y"), {"y": cur})
        owner_db.commit()
        cl = p.get(f"{A}/years/{cur}/closing-checklist").json()
        pend = {i["key"] for i in cl["items"] if i["status"] == "pending"}
        assert cl["clear"] is False and "enrollment" in pend and cl["can_override"] is False
        r = p.post(f"{A}/years/{cur}/status", json={"status": "locked", "reason": "Close the year"})
        assert r.status_code == 409 and r.json()["error"]["code"] == "checklist_pending"
        assert {d["key"] for d in r.json()["error"]["details"]} == pend
        assert p.post(f"{A}/years/{cur}/status", json={"status": "locked", "reason": "Close the year anyway",
                                                       "override_checklist": True}
                      ).json()["error"]["code"] == "override_not_allowed"
        assert o.post(f"{A}/years/{cur}/status", json={"status": "locked", "reason": "short",
                                                       "override_checklist": True}
                      ).json()["error"]["code"] == "reason_required"
        ok = o.post(f"{A}/years/{cur}/status", json={"status": "locked", "override_checklist": True,
                                                     "reason": "Board inspection; outcomes entered next week"})
        assert ok.status_code == 200 and set(ok.json()["checklist_overridden"]) == pend
        n = owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action = 'academic_year.status' AND "
                                  "target_id = :y AND after::text LIKE '%checklist_overridden%enrollment%'"),
                             {"y": cur}).scalar()
        assert n == 1
        # academic close is independent of the financial year
        fiscal_after = owner_db.execute(text("SELECT id, status FROM fiscal_period WHERE tenant_id = (SELECT tenant_id "
                                             "FROM academic_year WHERE id = :y) ORDER BY id"), {"y": cur}).all()
        assert fiscal_after == fiscal_before
    finally:
        owner_db.rollback()
        owner_db.execute(text("UPDATE academic_year SET status = 'active', reopen_until = NULL, reopen_scope = NULL "
                              "WHERE id = :y"), {"y": cur})
        owner_db.commit()
