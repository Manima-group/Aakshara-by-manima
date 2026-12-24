"""Exam scheme immutability (V4-09.01.02) and approved exam arrangements without reasons (V4-09.02.05, V4-09.05.02).
Synthetic data only."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from .test_w2_exams import E, _one, _roster, _subject, _tid


def _session(ex, owner_db, code: str):
    year = str(_one(owner_db, "SELECT id FROM academic_year WHERE tenant_id=:t AND code='2026-27'", t=_tid(owner_db, "school-a")))
    sec, roster = _roster(owner_db, "school-a", "Class 8-A")
    scheme = ex.post(f"{E}/schemes", json={"code": code}).json()
    sid = ex.post(f"{E}/sessions", json={"academic_year_id": year, "name": f"Rules {code}", "scheme_version_id": scheme["id"],
                                         "section_ids": [sec], "min_attendance_pct": 0}).json()["id"]
    return scheme, sid, roster


def test_scheme_versions_are_immutable_and_sessions_keep_theirs(login, owner_db):
    ex = login("exams@school-a.example")
    code = f"IMM-{uuid.uuid4().hex[:4]}"
    v1, sid, _ = _session(ex, owner_db, code)
    assert v1["version_no"] == 1
    rules2 = {"components": [{"key": "internal", "max": 50}, {"key": "external", "max": 50}], "pass_pct": 40,
              "grades": [{"min_pct": 0, "grade": "F", "points": 0}, {"min_pct": 40, "grade": "P", "points": 5}]}
    v2 = ex.post(f"{E}/schemes", json={"code": code, "rules": rules2}).json()
    assert v2["version_no"] == 2 and v2["id"] != v1["id"]
    versions = [s for s in ex.get(f"{E}/schemes").json() if s["code"] == code]
    assert [s["version_no"] for s in versions] == [1, 2]
    assert versions[0]["rules"]["components"][0]["max"] == 40  # version 1 unchanged
    owner_db.rollback()
    assert str(_one(owner_db, "SELECT scheme_version_id FROM exam_session WHERE id=:s", s=sid)) == v1["id"]
    with pytest.raises(DBAPIError):
        owner_db.execute(text("UPDATE exam_scheme_version SET rules = '{}' WHERE id = :i"), {"i": v1["id"]})
    owner_db.rollback()
    with pytest.raises(DBAPIError):
        owner_db.execute(text("DELETE FROM exam_scheme_version WHERE id = :i"), {"i": v1["id"]})
    owner_db.rollback()


def test_extra_time_and_accessible_formats_without_reasons(login, owner_db):
    ex = login("exams@school-a.example")
    math = _subject(owner_db, "school-a", "MATH8")
    _, sid, roster = _session(ex, owner_db, f"ACC-{uuid.uuid4().hex[:4]}")
    ex.post(f"{E}/sessions/{sid}/papers", json={"subject_id": math, "on_date": "2026-12-14"})
    ex.post(f"{E}/sessions/{sid}/advance")
    ex.post(f"{E}/sessions/{sid}/register")
    regs = ex.get(f"{E}/sessions/{sid}/registrations").json()
    reg = next(r for r in regs if r["student_id"] == roster[0])
    url = f"{E}/registrations/{reg['id']}/accommodations"
    assert ex.post(url, json={"accommodations": {"extra_time_min": 30, "reason": "dyslexia"}}).json()["error"]["code"] == "invalid_accommodation"
    assert ex.post(url, json={"accommodations": {"extra_time_min": 500}}).status_code == 422
    t = login("teacher@school-a.example")
    assert t.post(url, json={"accommodations": {"extra_time_min": 30}}).status_code == 403
    ok = ex.post(url, json={"accommodations": {"extra_time_min": 30, "large_print": True, "scribe": False}})
    assert ok.status_code == 200, ok.text
    assert ok.json()["accommodations"] == {"extra_time_min": 30, "large_print": True}
    assert ok.json()["eligible"] == reg["eligible"]  # arrangements never change eligibility
    owner_db.rollback()
    stored = _one(owner_db, "SELECT accommodations FROM exam_registration WHERE id=:r", r=reg["id"])
    assert stored == {"extra_time_min": 30, "large_print": True}
    # the hall ticket carries the arrangement, not a reason
    assert ex.post(f"{E}/sessions/{sid}/hall-tickets").status_code == 200
    owner_db.rollback()
    payload = _one(owner_db, "SELECT payload FROM outbox_event WHERE dedupe_key = :k", k=f"hall_ticket:{reg['id']}")
    assert "extra_time_min: 30" in payload["data"]["accommodations"] and "large_print" in payload["data"]["accommodations"]
    assert "dyslexia" not in str(payload)
