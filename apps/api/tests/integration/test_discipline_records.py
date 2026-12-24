"""Discipline incidents are restricted records (V4-07.04.03): teachers who teach the student may report and see the
status of their own reports; other teachers, the owner's wildcard read and the AI assistant never see the detail; only
the principal reads and closes. Synthetic data only."""
from __future__ import annotations

from sqlalchemy import text

from .w4_support import set_features

D = "/api/v1/discipline"


def _taught_student(db, email):
    v = db.execute(text("""SELECT e.student_id FROM teaching_assignment ta JOIN app_user u ON u.id = ta.user_id
        JOIN enrollment e ON e.section_id = ta.section_id WHERE u.email = :e AND e.status = 'active' LIMIT 1"""),
                   {"e": email}).scalar()
    db.rollback()
    return str(v)


def test_discipline_records_are_restricted_to_the_principal(login, owner_db):
    set_features(login, "school-a", {"student.discipline": "on"})
    t = login("teacher@school-a.example")
    sid = _taught_student(owner_db, "teacher@school-a.example")
    body = {"student_id": sid, "occurred_on": "2026-12-01", "category": "bullying",
            "description": "Synthetic incident: name-calling during break reported by two classmates."}
    assert t.post(D, json={**body, "occurred_on": "2099-01-01"}).json()["error"]["code"] == "invalid_date"
    r = t.post(D, json=body)
    assert r.status_code == 201 and "description" not in r.json(), r.text
    iid = r.json()["id"]
    mine = t.get(f"{D}/mine").json()["items"]
    assert mine[0]["id"] == iid and "description" not in mine[0] and "action_taken" not in mine[0]
    # the reporting teacher, other staff, the owner (wildcard read) and families cannot read the register
    for who in ("teacher@school-a.example", "teacher2@school-a.example", "owner@school-a.example",
                "accounts@school-a.example"):
        s = login(who)
        assert s.get(D).status_code == 403, who
    assert login("parent@school-a.example", mfa=False).get(D).status_code == 403
    assert all(x["id"] != iid for x in login("teacher2@school-a.example").get(f"{D}/mine").json()["items"])
    p = login("principal@school-a.example")
    rows = p.get(D, params={"status": "open"}).json()
    row = next(x for x in rows if x["id"] == iid)
    assert row["description"].startswith("Synthetic incident") and row["category"] == "bullying"
    assert t.post(f"{D}/{iid}/close", json={"action_taken": "Parents met", "family_informed": True}).status_code == 403
    c = p.post(f"{D}/{iid}/close", json={"action_taken": "Met both families; apology given.", "family_informed": True})
    assert c.status_code == 200 and c.json()["status"] == "closed", c.text
    assert p.post(f"{D}/{iid}/close", json={"action_taken": "again", "family_informed": True}).status_code == 409
    assert t.get(f"{D}/mine").json()["items"][0]["status"] == "closed"
    assert login("principal@school-a.example").get(f"{D}/mine").json()["can_review"] is True
    # not exposed to the AI assistant's tools or the report builder
    tools = login("owner@school-a.example").get("/api/v1/ai/kokila/tools")
    assert "discipline" not in tools.text.lower()
    n = owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action IN ('discipline.reported','discipline.viewed',"
                              "'discipline.closed') AND tenant_id = (SELECT tenant_id FROM discipline_incident WHERE id=:i)"),
                         {"i": iid}).scalar()
    assert n >= 3
