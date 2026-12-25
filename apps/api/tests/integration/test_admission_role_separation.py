"""Admissions roles (V4-06.04.03): applicant, counsellor, reviewer and approver hold separate permissions. A
counsellor works leads and applications but cannot review; a reviewer reviews but cannot run leads, approve merit
lists or approve offers; the approver decides. Synthetic data only."""
from __future__ import annotations

import uuid

from sqlalchemy import text

from .test_w2_admissions import _pool, _staff_app
from .w4_support import add_member

A = "/api/v1/admissions"


def test_counsellor_reviewer_and_approver_are_separate(login, owner_db):
    add_member(owner_db, "school-a", "reviewer@school-a.example", "admission_reviewer")
    p = login("principal@school-a.example")
    c = login("admissions@school-a.example")
    rv = login("reviewer@school-a.example", mfa=False)
    pool = _pool(p, owner_db, capacity=3)
    app_id = _staff_app(c, pool, f"Ravi{uuid.uuid4().hex[:4]}")
    ver = p.get(f"{A}/applications/{app_id}").json()["version"]

    r = c.post(f"{A}/applications/{app_id}/review", json={"decision": "shortlisted", "reason": "Counsellor tries", "version": ver})
    assert r.status_code == 403  # counsellor cannot review
    assert rv.post(f"{A}/leads", json={"source": "walk_in", "contact_name": "X", "contact_phone": "+91 90000 00000",
                                       "student_name": "Y", "consent_contact": True}).status_code == 403
    assert rv.post(f"{A}/applications", json={"seat_pool_id": pool, "student_first_name": "Z", "student_last_name": "Q",
                                              "contact_email": "z@example.org", "guardian_name": "G"}).status_code == 403
    r = rv.post(f"{A}/applications/{app_id}/review", json={"decision": "shortlisted", "reason": "Documents verified", "version": ver})
    assert r.status_code == 200 and r.json()["status"] == "shortlisted", r.text
    for path in (f"{A}/applications/{app_id}/offers", f"{A}/offers/{uuid.uuid4()}/approve"):
        assert rv.post(path).status_code == 403  # reviewer neither makes nor approves offers
    assert rv.post(f"{A}/seat-pools/{pool}/capacity", json={"capacity": 9, "reason": "Reviewer tries"}).status_code == 403
    owner_db.rollback()
    who = owner_db.execute(text("SELECT u.email FROM audit_event e JOIN app_user u ON u.id = e.actor_user_id WHERE "
                                "e.action = 'application.reviewed' AND e.target_id = :a"), {"a": app_id}).scalars().all()
    assert who == ["reviewer@school-a.example"]
