"""Exam operations (V4-09.01.04/05, V4-09.02.01/02/04): rooms, seats and invigilators are checked for clashes with
papers at the same time (room, student, invigilator, subject teacher); the exam desk records incidents; the question
vault keeps content encrypted, lists metadata only, needs independent review, and releases papers without answer keys
only at the release time. Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from .test_w2_exams import E, _one, _roster, _subject, _tid
from .w4_support import user_id

A = "/api/v1/academics"


def _session(ex, year, sec, scheme, name):
    return ex.post(f"{E}/sessions", json={"academic_year_id": year, "name": name, "scheme_version_id": scheme,
                                          "section_ids": [sec], "min_attendance_pct": 0}).json()["id"]


def test_seating_invigilation_clashes_and_exam_desk_incidents(login, owner_db):
    ex = login("exams@school-a.example")
    o = login("owner@school-a.example")
    tid = _tid(owner_db, "school-a")
    year = str(_one(owner_db, "SELECT id FROM academic_year WHERE tenant_id=:t AND code='2026-27'", t=tid))
    sec, roster = _roster(owner_db, "school-a", "Class 8-A")
    math, sci = _subject(owner_db, "school-a", "MATH8"), _subject(owner_db, "school-a", "SCI8")
    owner_db.rollback()
    scheme = ex.post(f"{E}/schemes", json={"code": f"OPS-{uuid.uuid4().hex[:6]}"}).json()["id"]
    day = "2027-03-0" + str(1 + uuid.uuid4().int % 8)
    s1, s2 = _session(ex, year, sec, scheme, "Ops term A"), _session(ex, year, sec, scheme, "Ops term B")
    p1 = ex.post(f"{E}/sessions/{s1}/papers", json={"subject_id": math, "on_date": day, "start_period": 9}).json()["id"]
    p2 = ex.post(f"{E}/sessions/{s2}/papers", json={"subject_id": sci, "on_date": day, "start_period": 9}).json()["id"]
    for s in (s1, s2):
        ex.post(f"{E}/sessions/{s}/advance")
        ex.post(f"{E}/sessions/{s}/register")
    campus = str(_one(owner_db, "SELECT id FROM campus WHERE tenant_id=:t AND code='MAIN'", t=tid))
    owner_db.rollback()
    mk = lambda cap: o.post(f"{A}/rooms", json={"campus_id": campus, "code": f"OPS-{uuid.uuid4().hex[:5]}",  # noqa: E731
                                                 "capacity": cap, "kind": "hall"}).json()["id"]
    small, big, big2 = mk(2), mk(len(roster) + 2), mk(len(roster) + 2)
    r = ex.post(f"{E}/papers/{p1}/seating", json={"room_ids": [small]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "capacity_insufficient"
    assert ex.post(f"{E}/papers/{p1}/seating", json={"room_ids": [big]}).json()["seated"] == len(roster)
    r = ex.post(f"{E}/papers/{p2}/seating", json={"room_ids": [big]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "room_conflict"
    r = ex.post(f"{E}/papers/{p2}/seating", json={"room_ids": [big2]})  # same class sitting two papers at once
    assert r.status_code == 409 and r.json()["error"]["code"] == "student_conflict"
    assert ex.get(f"{E}/papers/{p2}/seating").json()["seats"] == []

    teacher = str(user_id(owner_db, "teacher@school-a.example"))
    other = str(_one(owner_db, """SELECT u.id FROM app_user u JOIN membership m ON m.user_id = u.id WHERE m.tenant_id=:t
        AND m.roles::text LIKE '%faculty%' AND u.id NOT IN (SELECT user_id FROM teaching_assignment WHERE subject_id IN
        (:a, :b)) LIMIT 1""", t=tid, a=math, b=sci))
    owner_db.rollback()
    teaches_math = _one(owner_db, "SELECT count(*) FROM teaching_assignment WHERE user_id=:u AND subject_id=:s AND "
                                  "section_id=:c", u=teacher, s=math, c=sec)
    owner_db.rollback()
    if teaches_math:
        r = ex.post(f"{E}/papers/{p1}/invigilators", json={"room_id": big, "user_id": teacher})
        assert r.json()["error"]["code"] == "invigilator_conflict_of_interest"
    assert ex.post(f"{E}/papers/{p1}/invigilators", json={"room_id": big, "user_id": other}).status_code == 201
    r = ex.post(f"{E}/papers/{p2}/invigilators", json={"room_id": big2, "user_id": other})
    assert r.status_code == 409 and r.json()["error"]["code"] == "invigilator_conflict"

    # exam desk: booklet and malpractice incidents are recorded and audited; unknown kinds refused
    assert ex.post(f"{E}/papers/{p1}/incidents", json={"kind": "leak", "detail": "something"}).status_code == 422
    for kind, sid in (("booklet", None), ("malpractice", roster[0])):
        r = ex.post(f"{E}/papers/{p1}/incidents", json={"kind": kind, "student_id": sid,
                                                         "detail": f"Synthetic {kind} note from room desk"})
        assert r.status_code == 201, r.text
    n = owner_db.execute(text("SELECT count(*) FROM exam_incident WHERE paper_id = :p"), {"p": p1}).scalar()
    assert n == 2
    assert login("teacher@school-a.example").post(f"{E}/papers/{p1}/incidents", json={
        "kind": "booklet", "detail": "not allowed"}).status_code == 403


def test_vault_lists_metadata_only_and_releases_without_answer_keys(login, owner_db):
    cs201 = _subject(owner_db, "college-c", "CS201")
    owner_db.rollback()
    t = login("teacher@college-c.example")
    ex = login("exams@college-c.example")
    q = t.post(f"{E}/vault/questions", json={"subject_id": cs201, "topic": "Trees", "outcome_code": "CO2",
                                             "difficulty": "hard", "marks": 10, "qtype": "descriptive",
                                             "body": "Prove a binary tree with n nodes has n-1 edges.",
                                             "answer_key": "SECRET-KEY induction"}).json()["id"]
    raw = owner_db.execute(text("SELECT body_enc, answer_key_enc FROM vault_question WHERE id=:q"), {"q": q}).one()
    assert "binary tree" not in raw[0] and "SECRET-KEY" not in raw[1]
    owner_db.rollback()
    idx = ex.get(f"{E}/vault/questions", params={"subject_id": cs201}).json()
    row = next(x for x in idx if x["id"] == q)
    assert set(row) == {"id", "topic", "difficulty", "marks", "status"}  # no body, no key, no search
    # an unreviewed question cannot go on a paper
    paper = str(_one(owner_db, "SELECT id FROM exam_paper WHERE subject_id=:s LIMIT 1", s=cs201) or "")
    owner_db.rollback()
    if not paper:
        return
    assert t.post(f"{E}/papers/{paper}/vault-versions", json={"question_ids": [q]}).json()["error"]["code"] == \
        "questions_invalid"
    ex.post(f"{E}/vault/questions/{q}/review", json={"approve": True})
    v = t.post(f"{E}/papers/{paper}/vault-versions", json={"question_ids": [q], "blueprint": {"CO2": 10}}).json()
    assert t.post(f"{E}/vault/paper-versions/{v['id']}/approve", json={
        "release_at": datetime.now(UTC).isoformat()}).json()["error"]["code"] in ("separation_of_duties",
                                                                             "permission_denied")
    future = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    assert ex.post(f"{E}/vault/paper-versions/{v['id']}/approve", json={"release_at": future}).json()["status"] == \
        "approved"
    t2 = login("teacher2@college-c.example", mfa=False)
    r = t2.get(f"{E}/vault/paper-versions/{v['id']}")
    assert r.status_code == 403 and r.json()["error"]["code"] in ("vault_not_released", "permission_denied")
    got = ex.get(f"{E}/vault/paper-versions/{v['id']}").json()  # reviewer is an insider
    assert got["questions"][0]["body"].startswith("Prove") and "answer_key" not in got["questions"][0]
    assert "SECRET-KEY" not in str(got)
