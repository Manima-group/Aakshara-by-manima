"""Achievements and portfolio (V4-07.04.02, D-PORT-01): staff record achievements with scanned evidence, a different
staff member verifies them, families and the student see only verified entries (and the student's own submissions),
and house points attached to a verified achievement are added to the student's house once. Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import text

from aakshara.core.clock import institution_today

from .w4_support import children_of, set_features

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def test_achievements_need_a_second_person_and_families_see_verified_only(login, owner_db):
    set_features(login, "school-a", {"student.portfolio": "on", "campus.sports": "on"})
    principal, owner, parent = login("principal@school-a.example"), login("owner@school-a.example"), login("parent@school-a.example")
    kids = children_of(owner_db, "school-a", "parent@school-a.example")
    owner_db.rollback()
    kid = owner_db.execute(text("SELECT s.id::text FROM student s WHERE s.id::text = ANY(:k) AND NOT EXISTS (SELECT 1 FROM "
                                "club_member m JOIN club c ON c.id = m.club_id WHERE c.kind='house' AND m.student_id = s.id) "
                                "LIMIT 1"), {"k": kids}).scalar() or kids[0]
    owner_db.rollback()
    house = owner.post("/api/v1/campus/clubs", json={"kind": "house", "name": f"Tagore House {uuid.uuid4().hex[:4]}"}).json()["id"]
    joined = owner.post(f"/api/v1/campus/clubs/{house}/members", json={"student_id": kid})
    in_house = joined.status_code == 201

    up = principal.c.post("/api/v1/portfolio/uploads", files={"file": ("certificate.pdf", PDF, "application/pdf")},
                          headers={"X-CSRF-Token": principal.csrf})
    assert up.status_code == 201, up.text
    day = institution_today() - timedelta(days=3)
    a = principal.post(f"/api/v1/students/{kid}/achievements", json={
        "title": "District chess, first place", "category": "sports", "level": "district", "awarded_on": day.isoformat(),
        "evidence_file_id": up.json()["file_id"], "house_points": 10})
    assert a.status_code == 201 and a.json()["status"] == "submitted" and a.json()["has_evidence"], a.text
    aid = a.json()["id"]
    # the same evidence file cannot be attached twice
    again = principal.post(f"/api/v1/students/{kid}/achievements", json={
        "title": "Reuse", "category": "sports", "level": "school", "awarded_on": day.isoformat(),
        "evidence_file_id": up.json()["file_id"]})
    assert again.status_code == 422 and again.json()["error"]["code"] == "file_invalid"
    future = principal.post(f"/api/v1/students/{kid}/achievements", json={
        "title": "Tomorrow", "category": "arts", "level": "school", "awarded_on": (institution_today() + timedelta(days=1)).isoformat()})
    assert future.status_code == 422 and future.json()["error"]["code"] == "date_in_future"

    # families cannot record and do not see it yet
    r = parent.post(f"/api/v1/students/{kid}/achievements", json={"title": "Mine", "category": "arts", "level": "school",
                                                                  "awarded_on": day.isoformat()})
    assert r.status_code == 403
    assert all(x["id"] != aid for x in parent.get(f"/api/v1/students/{kid}/portfolio").json()["items"])

    # the recorder cannot verify; another staff member can, and the house gets the points once
    me = principal.post(f"/api/v1/portfolio/achievements/{aid}/decision", json={"decision": "verify"})
    assert me.status_code == 403 and me.json()["error"]["code"] == "separation_of_duties"
    assert any(x["id"] == aid for x in owner.get("/api/v1/portfolio/pending").json())
    before = next(c for c in owner.get("/api/v1/campus/clubs").json() if c["id"] == house)["points"]
    ok = owner.post(f"/api/v1/portfolio/achievements/{aid}/decision", json={"decision": "verify", "note": "Certificate checked"})
    assert ok.status_code == 200 and ok.json()["status"] == "verified", ok.text
    after = next(c for c in owner.get("/api/v1/campus/clubs").json() if c["id"] == house)["points"]
    assert after == before + (10 if in_house else 0)
    assert owner.post(f"/api/v1/portfolio/achievements/{aid}/decision", json={"decision": "verify"}).status_code == 409

    fam = parent.get(f"/api/v1/students/{kid}/portfolio").json()
    item = next(x for x in fam["items"] if x["id"] == aid)
    assert item["status"] == "verified" and fam["summary"]["verified"] >= 1
    # another institution cannot see it
    assert login("principal@school-b.example").get(f"/api/v1/students/{kid}/portfolio").status_code in (403, 404)
    owner_db.rollback()
    acts = [x for (x,) in owner_db.execute(text("SELECT action FROM audit_event WHERE target_id=:i ORDER BY created_at"), {"i": aid})]
    assert acts == ["student.achievement.recorded", "student.achievement.verified"]
