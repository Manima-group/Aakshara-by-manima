"""Teams (V4-17.02.01, D-TEAM-01): the coach schedules training and fixtures; an away fixture needs each guardian's
travel consent before a child can be marked as travelling; attendance is only for team members; the result turns
awards into portfolio achievements that a second person verifies; families see only their own child.
Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from .w4_support import children_of, set_features

CP = "/api/v1/campus"


def _me(s):
    return s.get("/api/v1/me").json()["user"]["id"]


def test_coach_fixtures_travel_consent_attendance_and_awards(login, owner_db):
    set_features(login, "school-a", {"campus.sports": "on", "campus.events": "on", "student.portfolio": "on"})
    o, coach, parent = login("owner@school-a.example"), login("teacher@school-a.example"), login("parent@school-a.example")
    kid = children_of(owner_db, "school-a", "parent@school-a.example")[0]
    owner_db.rollback()
    other = owner_db.execute(text("SELECT id::text FROM student WHERE tenant_id=(SELECT tenant_id FROM student WHERE id=:k) "
                                  "AND id<>:k ORDER BY admission_no LIMIT 1"), {"k": kid}).scalar()
    owner_db.rollback()
    team = o.post(f"{CP}/clubs", json={"kind": "team", "name": f"U-14 Football {uuid.uuid4().hex[:4]}",
                                       "coach_user_id": _me(coach)}).json()["id"]
    for sid in (kid, other):
        assert o.post(f"{CP}/clubs/{team}/members", json={"student_id": sid}).status_code == 201

    when = (datetime.now(UTC) + timedelta(days=5)).isoformat()
    tr = coach.post(f"{CP}/clubs/{team}/sessions", json={"kind": "training", "title": "Passing drills", "starts_at": when,
                                                        "venue": "School ground"})
    assert tr.status_code == 201, tr.text
    assert coach.post(f"{CP}/clubs/{team}/sessions", json={"kind": "training", "title": "Away training", "starts_at": when,
                                                          "venue": "Elsewhere", "away": True}).status_code == 422
    fx = coach.post(f"{CP}/clubs/{team}/sessions", json={"kind": "fixture", "title": "Inter-school league round 2",
                                                        "starts_at": when, "venue": "City Stadium", "opponent": "Model School",
                                                        "competition": "District inter-school league", "away": True}).json()
    fid = fx["id"]
    assert {m["travel_consent"] for m in fx["members"]} == {"pending"}
    # a different teacher (not this team's coach) cannot run it
    assert login("hod@school-a.example").post(f"{CP}/sessions/{fid}/attendance", json={
        "marks": [{"student_id": kid, "status": "present"}]}).status_code == 403

    # nobody travels without consent
    nc = coach.post(f"{CP}/sessions/{fid}/attendance", json={"marks": [{"student_id": kid, "status": "present"}]})
    assert nc.status_code == 422 and nc.json()["error"]["code"] == "travel_consent_missing"
    assert parent.post(f"{CP}/sessions/{fid}/travel-consent", json={"student_id": other, "decision": "give"}).status_code in (403, 404)
    ok = parent.post(f"{CP}/sessions/{fid}/travel-consent", json={"student_id": kid, "decision": "give"})
    assert ok.status_code == 200 and ok.json()["travel_consent"] == "given", ok.text
    fam = parent.get(f"{CP}/sessions/{fid}").json()
    assert [m["student_id"] for m in fam["members"]] == [kid]  # only their own child
    stranger = str(uuid.uuid4())
    bad = coach.post(f"{CP}/sessions/{fid}/attendance", json={"marks": [{"student_id": stranger, "status": "present"}]})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "not_team_member"
    att = coach.post(f"{CP}/sessions/{fid}/attendance", json={"marks": [{"student_id": kid, "status": "present"},
                                                                         {"student_id": other, "status": "absent"}]})
    assert att.status_code == 200, att.text

    # result: awards only to those who played, and they wait for a second person in the portfolio
    no = coach.post(f"{CP}/sessions/{fid}/result", json={"result": "Won 2-1", "achievements": [
        {"student_id": other, "title": "Player of the match", "level": "district"}]})
    assert no.status_code == 422 and no.json()["error"]["code"] == "not_present"
    res = coach.post(f"{CP}/sessions/{fid}/result", json={"result": "Won 2-1", "achievements": [
        {"student_id": kid, "title": "Player of the match", "level": "district"}]})
    assert res.status_code == 200 and res.json()["status"] == "completed", res.text
    aid = res.json()["achievements"][0]
    assert all(x["id"] != aid for x in parent.get(f"/api/v1/students/{kid}/portfolio").json()["items"])
    assert coach.post(f"/api/v1/portfolio/achievements/{aid}/decision", json={"decision": "verify"}).status_code == 403
    assert o.post(f"/api/v1/portfolio/achievements/{aid}/decision", json={"decision": "verify"}).json()["status"] == "verified"
    assert any(x["id"] == aid for x in parent.get(f"/api/v1/students/{kid}/portfolio").json()["items"])
    assert coach.post(f"{CP}/sessions/{fid}/result", json={"result": "Again"}).status_code == 409
    assert [s["kind"] for s in coach.get(f"{CP}/clubs/{team}/sessions").json()] == ["training", "fixture"]
