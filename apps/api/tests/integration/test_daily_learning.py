"""Daily-use screens (gap build 2026-12-24): teacher homework posting with family acknowledgement, the quiz builder
(question bank, quiz, marking) and the student's own course view (quiz attempts, marks titles). Synthetic data only."""
from __future__ import annotations

from sqlalchemy import text

from tests.integration.test_w3_lms import API, KEY_BY_PROMPT, course, guardian_children

A = "/api/v1/academics"


def _section_of(db, student_id: str) -> str:
    return str(db.execute(text("select section_id from enrollment where student_id = :s and status = 'active'"),
                          {"s": student_id}).scalar_one())


def test_homework_post_and_family_acknowledgement(login, owner_db):
    t = login("teacher@school-a.example")
    p = login("parent@school-a.example")
    child = guardian_children(owner_db, "parent@school-a.example")[0]
    sec_id = _section_of(owner_db, child)

    secs = t.get(f"{A}/diary/sections")
    assert secs.status_code == 200, secs.text
    mine = {s["id"]: s for s in secs.json()}
    assert sec_id in mine, "teacher should be able to post to the child's class"
    sub = (mine[sec_id]["subjects"] or [{"id": None}])[0]["id"]

    r = t.post(f"{A}/diary", json={"section_id": sec_id, "subject_id": sub, "kind": "homework", "title": "Fractions sheet",
                                   "body": "Questions 1 to 10", "due_date": "2027-01-10", "requires_ack": True})
    assert r.status_code == 201, r.text
    eid = r.json()["id"]
    listed = next(e for e in t.get(f"{A}/diary", params={"section_id": sec_id}).json() if e["id"] == eid)
    assert listed["section"] and listed["created_at"] and listed["requires_ack"] is True

    seen = next(e for e in p.get(f"{A}/diary").json() if e["id"] == eid)
    assert seen["acknowledged"] is False
    before = t.get(f"{A}/diary/{eid}/acks").json()
    assert child in before["pending"]
    assert p.post(f"{A}/diary/{eid}/ack", json={"student_id": child}).status_code == 200
    assert next(e for e in p.get(f"{A}/diary").json() if e["id"] == eid)["acknowledged"] is True
    after = t.get(f"{A}/diary/{eid}/acks").json()
    assert after["acknowledged"] == before["acknowledged"] + 1 and child not in after["pending"]

    # families cannot post, and see no postable sections
    assert p.get(f"{A}/diary/sections").status_code == 403
    assert p.post(f"{A}/diary", json={"section_id": sec_id, "kind": "notice", "title": "x y", "body": "z"}).status_code == 403


def test_quiz_builder_attempt_marking_and_titles(login, owner_db):
    t = login("teacher@college-c.example")
    s = login("student@college-c.example")
    cid = course(t, "college-c")["id"]

    # question bank: latest version per key, teacher only, includes the answer key
    r = t.post(f"{API}/courses/{cid}/questions", json={"question_key": "builder-essay", "kind": "essay",
                                                        "prompt": "Explain a stack", "marks": 3})
    assert r.status_code == 201, r.text
    bank = t.get(f"{API}/courses/{cid}/questions")
    assert bank.status_code == 200
    keys = {q["question_key"]: q for q in bank.json()}
    assert {"Q1", "Q2", "Q3", "builder-essay"} <= set(keys) and keys["Q1"]["answer"] == {"value": "b"}
    assert s.get(f"{API}/courses/{cid}/questions").status_code == 403

    z = t.post(f"{API}/courses/{cid}/quizzes", json={"title": "Builder check", "question_keys": ["Q1", "Q2", "Q3", "builder-essay"],
                                                     "attempts_allowed": 1, "time_limit_s": 600})
    assert z.status_code == 201, z.text
    qid = z.json()["id"]

    row = next(q for q in s.get(f"{API}/courses/{cid}/quizzes").json() if q["id"] == qid)
    assert row["my_attempts"] == [] and row["questions"] == 4
    at = s.post(f"{API}/quizzes/{qid}/attempts").json()
    row = next(q for q in s.get(f"{API}/courses/{cid}/quizzes").json() if q["id"] == qid)
    assert row["my_attempts"][0]["status"] == "in_progress"
    ans = {q["id"]: KEY_BY_PROMPT.get(q["prompt"], "A stack is last in, first out") for q in at["questions"]}
    v = s.put(f"{API}/attempts/{at['id']}/autosave", json={"answers": ans, "version": at["version"]}).json()["version"]
    out = s.post(f"{API}/attempts/{at['id']}/submit", json={"version": v}).json()
    assert out["status"] == "submitted" and out["needs_manual_grading"] is True

    attempts = t.get(f"{API}/quizzes/{qid}/attempts").json()
    mine = next(a for a in attempts if a["id"] == at["id"])
    assert mine["student"] and mine["admission_no"] and mine["attempt_no"] == 1 and mine["auto_score"] == 5
    assert t.post(f"{API}/attempts/{at['id']}/grade", json={"manual_score": 3}).json()["score"] == 8

    # gradebook and the student's marks name the quiz (grades key on the attempt, not the quiz)
    gb = t.get(f"{API}/courses/{cid}/gradebook").json()
    item = next(i for r in gb for i in r["items"] if i["item_id"] == at["id"])
    assert item["title"] == "Builder check"
    assert t.post(f"{API}/courses/{cid}/grades/publish").status_code == 200
    g = s.get(f"{API}/courses/{cid}/my-grades").json()
    assert next(i for i in g["items"] if i["item_id"] == at["id"])["title"] == "Builder check"
    # leave the shared demo learner's course grade as the seeded journeys expect it
    owner_db.execute(text("delete from lms_grade where item_id = :a"), {"a": at["id"]})
    owner_db.commit()
