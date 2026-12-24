"""Exceptional reopen of a locked academic year (V4-07.03.03): scoped to named areas, reasoned, time-bound, decided
by the named second person, audited. Synthetic data only."""
from __future__ import annotations

from sqlalchemy import text

from .test_w2_academic_ops import A, _year


def _uid(db, email):
    v = str(db.execute(text("SELECT id FROM app_user WHERE email = :e"), {"e": email}).scalar())
    db.rollback()
    return v


def test_locked_year_reopen_is_scoped_time_bound_and_second_approved(login, owner_db):
    p = login("principal@school-a.example")
    o = login("owner@school-a.example")
    locked = _year(owner_db, "school-a", "2025-26")
    owner_db.rollback()
    owner_id, principal_id = _uid(owner_db, "owner@school-a.example"), _uid(owner_db, "principal@school-a.example")
    try:
        tt = {"academic_year_id": locked, "mode": "manual"}
        term = {"academic_year_id": locked, "name": "Late term", "start_date": "2025-07-01", "end_date": "2025-09-30"}
        assert p.post(f"{A}/timetable/versions", json=tt).json()["error"]["code"] == "year_locked"
        body = {"days": 2, "reason": "Correct a published timetable error found in audit", "approver_user_id": owner_id,
                "scope": ["timetable"]}
        assert p.post(f"{A}/years/{locked}/reopen", json={**body, "approver_user_id": principal_id}
                      ).json()["error"]["code"] == "self_approval_forbidden"
        assert p.post(f"{A}/years/{locked}/reopen", json={**body, "scope": ["fees"]}).json()["error"]["code"] == "invalid_scope"
        req = p.post(f"{A}/years/{locked}/reopen", json=body)
        assert req.status_code == 201 and req.json()["status"] == "pending", req.text
        # asking does not open anything
        assert p.post(f"{A}/timetable/versions", json=tt).json()["error"]["code"] == "year_locked"
        assert p.post(f"{A}/years/{locked}/reopen", json=body).json()["error"]["code"] == "reopen_pending"
        assert p.post(f"{A}/years/reopen-requests/{req.json()['id']}/decide", json={"approve": True}
                      ).json()["error"]["code"] == "not_the_approver"
        ok = o.post(f"{A}/years/reopen-requests/{req.json()['id']}/decide", json={"approve": True, "note": "Agreed"})
        assert ok.status_code == 200 and ok.json()["status"] == "approved" and ok.json()["reopen_until"]
        # only the approved area opens
        assert p.post(f"{A}/timetable/versions", json=tt).status_code == 201
        r = p.post(f"{A}/terms", json=term)
        assert r.status_code == 409 and r.json()["error"]["code"] == "year_locked"
        assert r.json()["error"]["details"]["reopened_for"] == ["timetable"]
        # time-bound: once the window passes the year is locked again
        owner_db.execute(text("UPDATE academic_year SET reopen_until = current_date - 1 WHERE id = :y"), {"y": locked})
        owner_db.commit()
        assert p.post(f"{A}/timetable/versions", json=tt).json()["error"]["code"] == "year_locked"
        n = owner_db.execute(text("SELECT count(*) FROM audit_event WHERE target_id = :y AND action IN "
                                  "('academic_year.reopen_requested','academic_year.reopen_approved')"), {"y": locked}).scalar()
        assert n >= 2
        hist = p.get(f"{A}/years/{locked}/reopen-requests").json()
        assert hist[0]["id"] == req.json()["id"] and hist[0]["scope"] == ["timetable"]
    finally:
        owner_db.rollback()
        owner_db.execute(text("UPDATE academic_year SET reopen_until = NULL, reopen_scope = NULL, reopen_reason = NULL "
                              "WHERE id = :y"), {"y": locked})
        owner_db.commit()
