"""W2 academic operations (V4-07, V4-08): attendance scope, corrections, device dedupe, offline sync, leave,
timetable solver/publish, year lock, rollover idempotency."""
import uuid
from datetime import date, timedelta

from sqlalchemy import text

from aakshara.core.clock import institution_today

A = "/api/v1/academics"


def _tid(db, slug):
    return db.execute(text("SELECT id FROM tenant WHERE slug=:s"), {"s": slug}).scalar()


def _sec(db, slug, name):
    return str(db.execute(text("SELECT id FROM section WHERE tenant_id=:t AND name=:n"), {"t": _tid(db, slug), "n": name}).scalar())


def _year(db, slug, code):
    return str(db.execute(text("SELECT id FROM academic_year WHERE tenant_id=:t AND code=:c"),
                          {"t": _tid(db, slug), "c": code}).scalar())


def _roster(db, section_id):
    return [str(x) for x in db.execute(text("SELECT student_id FROM enrollment WHERE section_id=:s AND status='active' "
                                            "ORDER BY roll_no::int"), {"s": section_id}).scalars()]


def _children(db, email):
    return [str(x) for x in db.execute(text("""SELECT gs.student_id FROM guardian_student gs JOIN guardian g ON g.id=gs.guardian_id
        JOIN app_user u ON u.id=g.user_id WHERE u.email=:e ORDER BY gs.is_primary DESC"""), {"e": email}).scalars()]


def test_teacher_takes_attendance_only_for_assigned_section(login, owner_db):
    sec = _sec(owner_db, "school-a", "Class 8-A")
    roster = _roster(owner_db, sec)
    t2 = login("teacher2@school-a.example", mfa=False)
    body = {"section_id": sec, "on_date": institution_today().isoformat(),
            "records": [{"student_id": s, "status": "present"} for s in roster]}
    r = t2.post(f"{A}/attendance/sessions", json=body)
    assert r.status_code == 403 and r.json()["error"]["code"] == "not_assigned"
    t = login("teacher@school-a.example")
    body["records"][0]["status"] = "absent"
    r = t.post(f"{A}/attendance/sessions", json=body)
    assert r.status_code == 201, r.text
    assert len(r.json()["records"]) == len(roster)
    r = t.post(f"{A}/attendance/sessions", json=body)
    assert r.status_code == 409 and r.json()["error"]["code"] == "attendance_already_taken"
    fut = t.post(f"{A}/attendance/sessions", json={**body, "on_date": (institution_today() + timedelta(days=2)).isoformat()})
    assert fut.status_code == 422


def test_guardian_sees_own_child_absences_only(login, owner_db):
    mine = _children(owner_db, "parent@school-a.example")
    other = _children(owner_db, "parent2@school-a.example")[0]
    g = login("parent@school-a.example", mfa=False)
    r = g.get(f"{A}/attendance/students/{mine[0]}")
    assert r.status_code == 200 and r.json()["days"] >= 10 and r.json()["percentage"] is not None
    assert g.get(f"{A}/attendance/students/{other}").status_code == 404
    # day-level absence list is scoped to the guardian's own children
    absent_days = owner_db.execute(text("""SELECT DISTINCT s.on_date FROM attendance_record r JOIN attendance_session s
        ON s.id=r.session_id WHERE r.status='absent' AND s.period=0 AND s.tenant_id=:t"""),
                                   {"t": _tid(owner_db, "school-a")}).scalars().all()
    for d in absent_days:
        rows = g.get(f"{A}/attendance/absences", params={"on_date": d.isoformat()}).json()
        assert {x["student_id"] for x in rows} <= set(mine)
    p2 = login("parent2@school-a.example", mfa=False)
    assert p2.get(f"{A}/attendance/students/{mine[0]}").status_code == 404


def test_correction_requires_other_approver_and_version(login, owner_db):
    sec = _sec(owner_db, "school-a", "Class 8-A")
    rec = owner_db.execute(text("""SELECT r.id, r.version, r.status FROM attendance_record r JOIN attendance_session s
        ON s.id=r.session_id WHERE s.section_id=:s AND r.status='absent' AND s.on_date < CURRENT_DATE ORDER BY s.on_date LIMIT 1"""),
                           {"s": sec}).one()
    t = login("teacher@school-a.example")
    stale = t.post(f"{A}/attendance/records/{rec.id}/corrections",
                   json={"requested_status": "present", "reason": "Arrived late, marked wrongly", "base_version": rec.version + 5})
    assert stale.status_code == 409
    r = t.post(f"{A}/attendance/records/{rec.id}/corrections",
               json={"requested_status": "present", "reason": "Arrived late, marked wrongly", "base_version": rec.version})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert t.post(f"{A}/attendance/corrections/{cid}/decide", json={"approve": True, "reason": "self"}).status_code == 403
    p = login("principal@school-a.example")
    r = p.post(f"{A}/attendance/corrections/{cid}/decide", json={"approve": True, "reason": "Verified with gate log"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    row = owner_db.execute(text("SELECT status, version, source FROM attendance_record WHERE id=:i"), {"i": rec.id}).one()
    assert tuple(row) == ("present", rec.version + 1, "correction")
    ev = owner_db.execute(text("SELECT from_status, to_status FROM attendance_event WHERE session_id=(SELECT session_id FROM "
                               "attendance_record WHERE id=:i) AND source='correction'"), {"i": rec.id}).one()
    assert tuple(ev) == ("absent", "present")
    assert p.post(f"{A}/attendance/corrections/{cid}/decide", json={"approve": True, "reason": "again"}).status_code == 409


def test_device_events_deduped_and_never_overwrite_manual(login, owner_db):
    sec = _sec(owner_db, "school-a", "Class 8-B")
    roster = _roster(owner_db, sec)
    p = login("principal@school-a.example")
    for i, s in enumerate(roster[:2]):
        assert p.post(f"{A}/attendance/device-map", json={"subject_ref": f"RFID-W2-{i}", "student_id": s}).status_code == 201
    day = institution_today() - timedelta(days=45)
    ev = {"device_id": "gate-1", "events": [{"external_event_id": "E-1", "subject_ref": "RFID-W2-0", "occurred_at": f"{day}T08:01:00+05:30"},
                                            {"external_event_id": "E-2", "subject_ref": "UNKNOWN", "occurred_at": f"{day}T08:02:00+05:30"}]}
    r = p.post(f"{A}/attendance/device-events", json=ev)
    assert r.json() == {"accepted": 2, "duplicates": 0, "unmapped": 1, "conflicts": 0, "applied": 1}, r.text
    r = p.post(f"{A}/attendance/device-events", json=ev)
    assert r.json()["duplicates"] == 2 and r.json()["accepted"] == 0
    # a teacher-marked absence is surfaced as a conflict, not overwritten
    absent = owner_db.execute(text("""SELECT s.on_date, r.id FROM attendance_record r JOIN attendance_session s ON s.id=r.session_id
        WHERE s.section_id=:s AND r.student_id=:st AND r.status='absent' LIMIT 1"""), {"s": sec, "st": roster[1]}).first()
    if absent is None:
        sess = owner_db.execute(text("SELECT id FROM attendance_session WHERE section_id=:s AND period=0 ORDER BY on_date LIMIT 1"),
                                {"s": sec}).scalar()
        owner_db.execute(text("UPDATE attendance_record SET status='absent' WHERE session_id=:x AND student_id=:st"),
                         {"x": sess, "st": roster[1]})
        owner_db.commit()
        absent = owner_db.execute(text("SELECT on_date, (SELECT id FROM attendance_record WHERE session_id=:x AND student_id=:st) "
                                       "FROM attendance_session WHERE id=:x"), {"x": sess, "st": roster[1]}).one()
    r = p.post(f"{A}/attendance/device-events", json={"device_id": "gate-1", "events": [
        {"external_event_id": "E-3", "subject_ref": "RFID-W2-1", "occurred_at": f"{absent[0]}T08:05:00+05:30"}]})
    assert r.json()["conflicts"] == 1
    assert owner_db.execute(text("SELECT status FROM attendance_record WHERE id=:i"), {"i": absent[1]}).scalar() == "absent"


def test_offline_sync_idempotent_and_version_conflict(login, owner_db):
    sec = _sec(owner_db, "school-a", "Class 8-A")
    st = _roster(owner_db, sec)[3]
    t = login("teacher@school-a.example")
    day = (institution_today() - timedelta(days=60)).isoformat()
    op = {"op_id": f"op-{uuid.uuid4()}", "section_id": sec, "on_date": day, "student_id": st, "status": "present", "base_version": 0}
    r = t.post(f"{A}/attendance/sync", json={"ops": [op]}).json()["results"][0]
    assert r["result"] == "applied" and r["version"] == 1
    assert t.post(f"{A}/attendance/sync", json={"ops": [op]}).json()["results"][0]["result"] == "duplicate"
    stale = {**op, "op_id": f"op-{uuid.uuid4()}", "status": "absent", "base_version": 0}
    r = t.post(f"{A}/attendance/sync", json={"ops": [stale]}).json()["results"][0]
    assert r == {"op_id": stale["op_id"], "result": "conflict", "server_version": 1, "server_status": "present"}
    ok = {**stale, "op_id": f"op-{uuid.uuid4()}", "base_version": 1}
    assert t.post(f"{A}/attendance/sync", json={"ops": [ok]}).json()["results"][0]["version"] == 2
    n = owner_db.execute(text("SELECT count(*) FROM attendance_event WHERE op_id=:o"), {"o": op["op_id"]}).scalar()
    assert n == 1


def test_leave_approval_flags_absences_without_overwriting(login, owner_db):
    child = _children(owner_db, "parent@school-a.example")[0]
    rec = owner_db.execute(text("""SELECT s.on_date, r.id FROM attendance_record r JOIN attendance_session s ON s.id=r.session_id
        WHERE r.student_id=:c AND r.status='absent' AND s.period=0 ORDER BY s.on_date LIMIT 1"""), {"c": child}).first()
    if rec is None:  # make one absence for the child (deterministic seed may not include one)
        rid = owner_db.execute(text("""SELECT r.id FROM attendance_record r JOIN attendance_session s ON s.id=r.session_id
            WHERE r.student_id=:c AND s.period=0 AND s.on_date < CURRENT_DATE - 1 ORDER BY s.on_date LIMIT 1"""), {"c": child}).scalar()
        owner_db.execute(text("UPDATE attendance_record SET status='absent' WHERE id=:i"), {"i": rid})
        owner_db.commit()
        rec = owner_db.execute(text("SELECT s.on_date, r.id FROM attendance_record r JOIN attendance_session s ON "
                                    "s.id=r.session_id WHERE r.id=:i"), {"i": rid}).one()
    g = login("parent@school-a.example", mfa=False)
    other = _children(owner_db, "parent2@school-a.example")[0]
    assert g.post(f"{A}/leave", json={"student_id": other, "from_date": str(rec[0]), "to_date": str(rec[0]),
                                      "reason": "fever"}).status_code == 404
    r = g.post(f"{A}/leave", json={"student_id": child, "from_date": str(rec[0]), "to_date": str(rec[0]), "reason": "Fever"})
    assert r.status_code == 201, r.text
    lv = r.json()
    assert lv["requires_principal"] is False
    t = login("teacher@school-a.example")
    r = t.post(f"{A}/leave/{lv['id']}/decide", json={"approve": True, "reason": "Doctor note seen", "version": lv["version"]})
    assert r.status_code == 200 and r.json()["status"] == "approved" and r.json()["corrections_created"] >= 1
    assert owner_db.execute(text("SELECT status FROM attendance_record WHERE id=:i"), {"i": rec[1]}).scalar() == "absent"
    pend = owner_db.execute(text("SELECT count(*) FROM attendance_correction WHERE record_id=:i AND requested_status='leave' "
                                 "AND status='pending'"), {"i": rec[1]}).scalar()
    assert pend == 1
    # long leave needs a second (principal) approval by a different person
    r = g.post(f"{A}/leave", json={"student_id": child, "from_date": "2026-12-21", "to_date": "2026-12-26", "reason": "Family travel"})
    lv = r.json()
    assert lv["requires_principal"] is True
    r = t.post(f"{A}/leave/{lv['id']}/decide", json={"approve": True, "reason": "ok from teacher", "version": 1}).json()
    assert r["status"] == "teacher_approved"
    p = login("principal@school-a.example")
    assert p.post(f"{A}/leave/{lv['id']}/decide", json={"approve": True, "reason": "approved", "version": 2}).json()["status"] == "approved"


def test_timetable_solver_publish_versions_and_infeasibility(login, owner_db):
    p = login("principal@school-a.example")
    year = _year(owner_db, "school-a", "2026-27")
    secs = [_sec(owner_db, "school-a", "Class 8-A"), _sec(owner_db, "school-a", "Class 7-A")]
    r = p.post(f"{A}/timetable/versions", json={"academic_year_id": year, "mode": "solver", "section_ids": secs})
    assert r.status_code == 201, r.text
    v = r.json()
    assert v["infeasibility"] == [] and len(v["slots"]) > 0
    got = p.get(f"{A}/timetable/versions/{v['id']}").json()
    assert got["conflicts"] == []
    # deterministic: same inputs -> same placement
    v2 = p.post(f"{A}/timetable/versions", json={"academic_year_id": year, "mode": "solver", "section_ids": secs}).json()
    strip = lambda x: sorted((s["section_id"], s["subject_id"], s["day"], s["period"]) for s in x["slots"])  # noqa: E731
    assert strip(v) == strip(v2)
    assert p.post(f"{A}/timetable/versions/{v['id']}/publish").json()["status"] == "published"
    old = owner_db.execute(text("SELECT count(*) FROM timetable_version WHERE tenant_id=:t AND status='superseded'"),
                           {"t": _tid(owner_db, "school-a")}).scalar()
    assert old >= 1  # earlier published version preserved for history
    r = p.post(f"{A}/timetable/versions/{v['id']}/slots", json={"section_id": secs[0], "subject_id": v["slots"][0]["subject_id"],
                                                                 "user_id": v["slots"][0]["user_id"], "day": 0, "period": 0})
    assert r.status_code == 409 and r.json()["error"]["code"] == "version_not_draft"
    t = login("teacher@school-a.example")
    mine = t.get(f"{A}/timetable/mine").json()
    assert mine["version"] == v["version_no"] and mine["slots"]
    # infeasible grid -> explained reasons, cannot publish
    bad = p.post(f"{A}/timetable/versions", json={"academic_year_id": year, "mode": "solver", "section_ids": secs,
                                                   "days": 1, "periods_per_day": 2}).json()
    assert bad["infeasibility"] and {x["code"] for x in bad["infeasibility"]} & {"section_overloaded", "faculty_overloaded"}
    r = p.post(f"{A}/timetable/versions/{bad['id']}/publish")
    assert r.status_code == 422
    # manual clash is detected
    m = p.post(f"{A}/timetable/versions", json={"academic_year_id": year, "mode": "manual"}).json()
    s0 = v["slots"][0]
    slot = {"section_id": secs[0], "subject_id": s0["subject_id"], "user_id": s0["user_id"], "day": 1, "period": 1}
    assert p.post(f"{A}/timetable/versions/{m['id']}/slots", json=slot).status_code == 201
    # section and faculty double-booking are rejected outright by unique constraints
    assert p.post(f"{A}/timetable/versions/{m['id']}/slots", json=slot).status_code == 409
    assert p.post(f"{A}/timetable/versions/{m['id']}/slots", json={**slot, "section_id": secs[1]}).status_code == 409
    # a slot outside the grid is refused with explained conflicts (nothing silently stored)
    r = p.post(f"{A}/timetable/versions/{m['id']}/slots", json={**slot, "day": 2, "period": 9})
    assert r.status_code == 409 and r.json()["error"]["code"] == "timetable_conflict"
    assert any(c["kind"] == "out_of_grid" for c in r.json()["error"]["details"])
    assert len(p.get(f"{A}/timetable/versions/{m['id']}").json()["slots"]) == 1


def test_locked_year_rejects_edits(login, owner_db):
    p = login("principal@school-a.example")
    locked = _year(owner_db, "school-a", "2025-26")
    r = p.post(f"{A}/timetable/versions", json={"academic_year_id": locked, "mode": "manual"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "year_locked"


def test_rollover_preview_exception_approve_execute_rerun(login, owner_db):
    from aakshara.modules.academics.models import AcademicYear, Enrollment, Section
    from aakshara.modules.students.models import Student

    tid = _tid(owner_db, "school-a")
    campus = owner_db.execute(text("SELECT id FROM campus WHERE tenant_id=:t AND code='MAIN'"), {"t": tid}).scalar()
    c7 = owner_db.execute(text("SELECT id FROM grade WHERE tenant_id=:t AND code='C7'"), {"t": tid}).scalar()
    fy = AcademicYear(tenant_id=tid, code="2030-31", start_date=date(2030, 6, 1), end_date=date(2031, 3, 31), status="closing")
    ty = AcademicYear(tenant_id=tid, code="2031-32", start_date=date(2031, 6, 1), end_date=date(2032, 3, 31), status="draft")
    owner_db.add_all([fy, ty])
    owner_db.flush()
    sec = Section(tenant_id=tid, academic_year_id=fy.id, campus_id=campus, grade_id=c7, name="Class 7-Z", capacity=40)
    owner_db.add(sec)
    owner_db.flush()
    studs = []
    for i in range(3):
        st = Student(tenant_id=tid, campus_id=campus, admission_no=f"SVA-ROLL-{i}", first_name=f"Roll{i}", last_name="Test")
        owner_db.add(st)
        owner_db.flush()
        owner_db.add(Enrollment(tenant_id=tid, student_id=st.id, academic_year_id=fy.id, section_id=sec.id, roll_no=str(i + 1)))
        studs.append(str(st.id))
    owner_db.commit()
    p = login("principal@school-a.example")
    o = login("owner@school-a.example")
    r = p.post(f"{A}/rollover/preview", json={"from_year_id": str(fy.id), "to_year_id": str(ty.id)})
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["counts"]["promoted"] == 3
    r = p.post(f"{A}/rollover/{run['id']}/exceptions", json={"student_id": studs[2], "outcome": "retained",
                                                              "reason": "Parent requested repeat year"})
    assert r.status_code == 200
    rv = r.json()  # review screen: effective counts, names, section names, preparer flag
    assert rv["counts"]["promoted"] == 2 and rv["counts"]["retained"] == 1 and rv["created_by_me"] is True
    row = next(x for x in rv["rows"] if x["student_id"] == studs[2])
    assert row["full_name"] == "Roll2 Test" and row["from_section"] == "Class 7-Z" and row["target_section"] == "Class 7-Z"
    assert any(x["id"] == run["id"] and x["from_year"] == "2030-31" for x in p.get(f"{A}/rollover").json())
    assert o.get(f"{A}/rollover/{run['id']}").json()["created_by_me"] is False
    assert p.post(f"{A}/rollover/{run['id']}/execute").json()["error"]["code"] == "rollover_not_approved"
    assert p.post(f"{A}/rollover/{run['id']}/approve").status_code == 403  # preparer cannot approve
    assert o.post(f"{A}/rollover/{run['id']}/approve").json()["status"] == "approved"
    r1 = p.post(f"{A}/rollover/{run['id']}/execute").json()
    r2 = p.post(f"{A}/rollover/{run['id']}/execute").json()
    assert r1["created_now"] == 3 and r2["created_now"] == 0
    rows = owner_db.execute(text("""SELECT e.student_id, s.name FROM enrollment e JOIN section s ON s.id=e.section_id
        WHERE e.academic_year_id=:y"""), {"y": ty.id}).all()
    assert len(rows) == 3
    names = {str(a): b for a, b in rows}
    assert names[studs[0]] == "Class 8-Z" and names[studs[2]] == "Class 7-Z"
    # a second preview returns the executed run rather than creating another
    again = p.post(f"{A}/rollover/preview", json={"from_year_id": str(fy.id), "to_year_id": str(ty.id)}).json()
    assert again["id"] == run["id"] and again["status"] == "executed"
