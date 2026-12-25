"""LMS grades into official marks (V4-10.01.06): synced percentages reach marks only when the exam controller maps
a course to an exam component; existing marks are never replaced; a second run adds nothing. Synthetic data only."""
from __future__ import annotations

import uuid

from sqlalchemy import text

from .test_w2_exams import E, _one, _roster, _tid


def test_exam_controller_maps_lms_grades_once_without_overwriting(login, owner_db):
    ex = login("exams@school-a.example")
    tid = _tid(owner_db, "school-a")
    year = str(_one(owner_db, "SELECT id FROM academic_year WHERE tenant_id=:t AND code='2026-27'", t=tid))
    sec, roster = _roster(owner_db, "school-a", "Class 8-A")
    cid, subj = owner_db.execute(text("SELECT id, subject_id FROM lms_course WHERE tenant_id=:t AND code='C8A-MATH-LEARN'"),
                                 {"t": tid}).one()
    owner_db.rollback()
    scheme = ex.post(f"{E}/schemes", json={"code": f"LMSMAP-{uuid.uuid4().hex[:4]}"}).json()["id"]
    sid = ex.post(f"{E}/sessions", json={"academic_year_id": year, "name": "LMS mapping term", "scheme_version_id": scheme,
                                         "section_ids": [sec], "min_attendance_pct": 0}).json()["id"]
    assert ex.post(f"{E}/sessions/{sid}/papers", json={"subject_id": str(subj), "on_date": "2026-12-10"}).status_code == 201
    ex.post(f"{E}/sessions/{sid}/advance")
    ex.post(f"{E}/sessions/{sid}/register")
    ex.post(f"{E}/sessions/{sid}/advance")
    assert _one(owner_db, "SELECT status FROM exam_session WHERE id=:s", s=sid) == "marks_entry"
    # synced LMS percentages as the grade-sync worker leaves them (older + newer for one student)
    a, b, c = roster[:3]
    for st, pct, mins in ((a, 5000, 2), (a, 8250, 1), (b, 6000, 1), (c, 9000, 1)):
        owner_db.execute(text("""INSERT INTO lms_grade_sync (id, tenant_id, created_at, course_id, student_id, sync_key,
            percentage_x100, status) VALUES (gen_random_uuid(), :t, now() + make_interval(mins => 10 - :m), :c, :s, :k, :p,
            'awaiting_mapping')"""), {"t": tid, "m": mins, "c": cid, "s": st, "k": f"t:{uuid.uuid4()}", "p": pct})
    owner_db.commit()
    # c already has an internal mark entered by staff: it must not be replaced
    assert ex.post(f"{E}/sessions/{sid}/marks", json={"subject_id": str(subj), "entries": [
        {"student_id": c, "component": "internal", "marks": 11}]}).status_code == 200
    body = {"course_id": str(cid), "component": "internal"}
    assert login("teacher@school-a.example").post(f"{E}/sessions/{sid}/lms-mapping/apply", json=body).status_code == 403
    assert ex.post(f"{E}/sessions/{sid}/lms-mapping/apply", json={**body, "component": "nope"}).status_code == 422
    pv = ex.post(f"{E}/sessions/{sid}/lms-mapping/preview", json=body).json()
    by = {r["student_id"]: r for r in pv["rows"]}
    assert pv["component_max"] == 40
    assert by[a]["proposed_marks"] == 33 and by[a]["percentage_x100"] == 8250  # latest sync, 82.5% of 40 = 33
    assert by[b]["proposed_marks"] == 24 and by[c]["action"] == "skip_existing"
    assert _one(owner_db, "SELECT count(*) FROM exam_mark_entry WHERE session_id=:s AND component='internal'", s=sid) == 1
    out = ex.post(f"{E}/sessions/{sid}/lms-mapping/apply", json=body)
    assert out.status_code == 200, out.text
    assert out.json()["entered"] == 2 and out.json()["skipped_existing"] == 1
    marks = dict(owner_db.execute(text("SELECT student_id::text, marks FROM exam_mark_entry WHERE session_id=:s AND "
                                       "component='internal'"), {"s": sid}).all())
    assert marks == {a: 33, b: 24, c: 11}
    assert ex.post(f"{E}/sessions/{sid}/lms-mapping/apply", json=body).json()["entered"] == 0  # idempotent
    assert _one(owner_db, "SELECT count(*) FROM lms_grade_sync WHERE course_id=:c AND status='mapped' AND "
                "student_id IN (:a, :b, :x)", c=cid, a=a, b=b, x=c) >= 4
    assert _one(owner_db, "SELECT count(*) FROM lms_grade_sync WHERE course_id=:c AND status IN ('queued', "
                "'awaiting_mapping')", c=cid) == 0
    assert _one(owner_db, "SELECT count(*) FROM audit_event WHERE action='exam.lms_grades_mapped' AND target_id=:s",
                s=sid) == 2
    listed = ex.get(f"{E}/sessions/{sid}/lms-courses", params={"subject_id": str(subj)}).json()["items"]
    assert [x["code"] for x in listed] == ["C8A-MATH-LEARN"] and listed[0]["pending_students"] == 0
    # remove the hand-made sync rows so later tests that count this course's sync records are unaffected
    owner_db.execute(text("DELETE FROM lms_grade_sync WHERE course_id = :c AND sync_key LIKE 't:%'"), {"c": cid})
    owner_db.commit()
