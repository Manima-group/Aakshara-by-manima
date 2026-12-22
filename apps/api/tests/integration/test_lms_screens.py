"""Aakshara Learn screens: course list, submissions and gradebook carry the names the teacher screens show.
Synthetic data only."""
from __future__ import annotations

API = "/api/v1/lms"
COURSE = "C8A-MATH-LEARN"


def test_course_list_and_named_rows(login):
    t = login("teacher@school-a.example")
    rows = t.get(f"{API}/courses").json()
    c = next(r for r in rows if r["code"] == COURSE)
    assert c["role"] == "teacher" and c["section"] and c["learners"] >= 1 and "mine" in c
    cid = c["id"]
    detail = t.get(f"{API}/courses/{cid}").json()
    assert detail["role"] == "teacher" and detail["versions"]

    for a in t.get(f"{API}/courses/{cid}/assignments").json():
        subs = t.get(f"{API}/assignments/{a['id']}/submissions")
        assert subs.status_code == 200
        for s in subs.json():
            assert s["student"] and s["admission_no"] and "feedback" in s

    gb = t.get(f"{API}/courses/{cid}/gradebook").json()
    assert gb == sorted(gb, key=lambda r: r["admission_no"] or "")
    for r in gb:
        assert r["name"] and r["admission_no"]
        assert all(i["title"] for i in r["items"])

    roster = t.get(f"{API}/courses/{cid}/roster").json()
    assert roster and all(x["name"] for x in roster)


def test_student_sees_only_learner_rows(login):
    s = login("student@school-a.example")
    rows = s.get(f"{API}/courses").json()
    assert rows and all(r["role"] == "learner" and "learners" not in r for r in rows)
    cid = rows[0]["id"]
    assert s.get(f"{API}/courses/{cid}/roster").status_code in (403, 404)
    assert s.get(f"{API}/courses/{cid}/gradebook").status_code in (403, 404)


def test_lesson_resource_must_be_this_courses_clean_file(login, owner_db):
    """A lesson may only reference a scanned-clean resource uploaded to the same course."""
    import uuid

    from sqlalchemy import text

    t = login("teacher@school-a.example")
    base = next(r for r in t.get(f"{API}/courses").json() if r["code"] == COURSE)
    r = t.post(f"{API}/courses", json={"code": f"RES-{uuid.uuid4().hex[:6]}", "title": "Resource check",
                                      "section_id": base["section_id"]})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    draft = next(v for v in t.get(f"{API}/courses/{cid}").json()["versions"] if v["status"] == "draft")
    unit = t.post(f"{API}/courses/{cid}/versions/{draft['id']}/units", json={"title": "Resources"}).json()["id"]
    other = owner_db.execute(text("select id from stored_file where purpose <> 'lms_resource' limit 1")).scalar()
    for fid in [str(uuid.uuid4())] + ([str(other)] if other else []):
        r = t.post(f"{API}/courses/{cid}/versions/{draft['id']}/lessons",
                   json={"unit_id": unit, "lesson_key": f"res-{uuid.uuid4().hex[:6]}", "title": "Worksheet", "kind": "pdf",
                         "resource_file_id": fid})
        assert r.status_code == 422 and r.json()["error"]["code"] == "resource_invalid", r.text
