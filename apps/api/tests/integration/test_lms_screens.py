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
