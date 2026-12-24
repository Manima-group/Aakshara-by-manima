"""Office and teaching tools (gap build 2026-12-24): lesson planner with second-person review, QR self check-in,
fixed asset register, post register, health checkups and knowledge base. Synthetic data only."""
from __future__ import annotations

import uuid

from sqlalchemy import text

from aakshara.core.clock import institution_today
from tests.integration.test_w3_lms import guardian_children, student_id
from tests.integration.w4_support import set_features

A = "/api/v1/academics"
C = "/api/v1/campus"


def _section_of(db, sid: str) -> str:
    return str(db.execute(text("select section_id from enrollment where student_id = :s and status = 'active'"),
                          {"s": sid}).scalar_one())


def _teacher_subject(t, section_id: str, path: str = "lesson-plans/sections") -> str:
    """The lesson planner and QR check-in have their own class lists (they must work without the homework feature)."""
    sec = next(s for s in t.get(f"{A}/{path}").json() if s["id"] == section_id)
    assert sec["year_status"] == "active"
    return sec["subjects"][0]["id"]


def test_lesson_plan_needs_a_different_reviewer(login, owner_db):
    t = login("teacher@school-a.example")
    child = student_id(owner_db, "student@school-a.example")
    sec = _section_of(owner_db, child)
    sub = _teacher_subject(t, sec)
    body = {"section_id": sec, "subject_id": sub, "plan_date": institution_today().isoformat(), "period": 2,
            "topic": "Photosynthesis", "objectives": "Name the inputs and outputs", "activities": "Leaf experiment, worksheet"}
    r = t.post(f"{A}/lesson-plans", json=body)
    assert r.status_code == 201, r.text
    plan = r.json()
    assert plan["status"] == "draft" and plan["mine"] is True

    # edit needs the current version; a stale version is refused
    upd = t.put(f"{A}/lesson-plans/{plan['id']}", json=body | {"topic": "Photosynthesis basics", "version": plan["version"]})
    assert upd.status_code == 200 and upd.json()["topic"] == "Photosynthesis basics"
    assert t.put(f"{A}/lesson-plans/{plan['id']}", json=body | {"version": plan["version"]}).json()["error"]["code"] == "version_conflict"

    assert t.post(f"{A}/lesson-plans/{plan['id']}/submit").json()["status"] == "submitted"
    # the teacher cannot approve (no permission); a principal can return it with a note, then approve on resubmit
    assert t.post(f"{A}/lesson-plans/{plan['id']}/review", json={"decision": "approve"}).status_code == 403
    pr = login("principal@school-a.example")
    assert any(p["id"] == plan["id"] for p in pr.get(f"{A}/lesson-plans", params={"status": "submitted"}).json())
    no_note = pr.post(f"{A}/lesson-plans/{plan['id']}/review", json={"decision": "return"})
    assert no_note.status_code == 422 and no_note.json()["error"]["code"] == "note_required"
    back = pr.post(f"{A}/lesson-plans/{plan['id']}/review", json={"decision": "return", "note": "Add an exit question"})
    assert back.json()["status"] == "returned" and back.json()["review_note"] == "Add an exit question"
    assert t.post(f"{A}/lesson-plans/{plan['id']}/submit").json()["status"] == "submitted"
    assert pr.post(f"{A}/lesson-plans/{plan['id']}/review", json={"decision": "approve"}).json()["status"] == "approved"
    # an approved plan is locked for editing; the teacher marks it taught
    v = t.get(f"{A}/lesson-plans", params={"mine": True}).json()
    cur = next(p for p in v if p["id"] == plan["id"])
    assert t.put(f"{A}/lesson-plans/{plan['id']}", json=body | {"version": cur["version"]}).json()["error"]["code"] == "plan_locked"
    assert t.post(f"{A}/lesson-plans/{plan['id']}/delivered", json={"note": "Done"}).json()["status"] == "delivered"
    cov = t.get(f"{A}/lesson-plans/coverage", params={"section_id": sec}).json()
    row = next(c for c in cov if c["subject_id"] == sub)
    assert row["delivered"] >= 1 and row["planned"] >= row["approved"] >= row["delivered"]

    # a principal who writes a plan still cannot approve their own
    own = pr.post(f"{A}/lesson-plans", json=body | {"topic": "Assembly talk"})
    assert own.status_code == 201, own.text
    pr.post(f"{A}/lesson-plans/{own.json()['id']}/submit")
    selfrev = pr.post(f"{A}/lesson-plans/{own.json()['id']}/review", json={"decision": "approve"})
    assert selfrev.status_code == 403 and selfrev.json()["error"]["code"] == "second_person_required"
    # families have no access
    assert login("parent@school-a.example").get(f"{A}/lesson-plans").status_code == 403


def test_qr_check_in_marks_present_without_overwriting_teacher(login, owner_db):
    t = login("teacher@school-a.example")
    s = login("student@school-a.example")
    me = student_id(owner_db, "student@school-a.example")
    sec = _section_of(owner_db, me)
    sub = _teacher_subject(t, sec, "attendance/qr-sections")
    period = 7
    owner_db.execute(text("delete from attendance_event where session_id in (select id from attendance_session where "
                          "section_id = :s and on_date = :d and period = :p)"), {"s": sec, "d": institution_today(), "p": period})
    owner_db.execute(text("delete from attendance_record where session_id in (select id from attendance_session where "
                          "section_id = :s and on_date = :d and period = :p)"), {"s": sec, "d": institution_today(), "p": period})
    owner_db.execute(text("delete from attendance_session where section_id = :s and on_date = :d and period = :p"),
                     {"s": sec, "d": institution_today(), "p": period})
    owner_db.commit()

    w = t.post(f"{A}/attendance/qr", json={"section_id": sec, "period": period, "subject_id": sub, "minutes": 5})
    assert w.status_code == 201, w.text
    w = w.json()
    assert w["status"] == "open" and w["code"] and "secret" not in w
    # a forged or tampered code is refused
    wid, step, mac = w["code"].split(".")
    bad = s.post(f"{A}/attendance/qr/check-in", json={"code": f"{wid}.{step}.{'0' * len(mac)}"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "qr_invalid"
    old = s.post(f"{A}/attendance/qr/check-in", json={"code": f"{wid}.{int(step) - 5}.{mac}"})
    assert old.json()["error"]["code"] == "qr_invalid"  # signature covers the time step

    ok = s.post(f"{A}/attendance/qr/check-in", json={"code": w["code"]})
    assert ok.status_code == 200 and ok.json()["result"] == "checked_in", ok.text
    assert s.post(f"{A}/attendance/qr/check-in", json={"code": w["code"]}).json()["result"] == "already_marked"
    assert t.get(f"{A}/attendance/qr/{wid}").json()["checked_in"] == 1
    # teachers and parents cannot check in
    assert login("parent@school-a.example").post(f"{A}/attendance/qr/check-in", json={"code": w["code"]}).status_code == 403

    closed = t.post(f"{A}/attendance/qr/{wid}/close").json()
    assert closed["status"] == "closed" and me not in {x["student_id"] for x in closed["not_checked_in"]}
    late = s.post(f"{A}/attendance/qr/check-in", json={"code": w["code"]})
    assert late.status_code == 409 and late.json()["error"]["code"] == "qr_closed"

    # the teacher's register is final: submitting over the QR rows updates them (no duplicate-row failure)
    roster = [str(r) for r in owner_db.execute(text("select student_id from enrollment where section_id = :s and status = 'active'"),
                                                {"s": sec}).scalars()]
    marks = [{"student_id": x, "status": "late" if x == me else "present"} for x in roster]
    sub_r = t.post(f"{A}/attendance/sessions", json={"section_id": sec, "on_date": institution_today().isoformat(),
                                                     "period": period, "subject_id": sub, "records": marks})
    assert sub_r.status_code == 201, sub_r.text
    mine = next(r for r in sub_r.json()["records"] if r["student_id"] == me)
    assert mine["status"] == "late" and mine["source"] == "teacher"
    # once submitted, a new QR window for that register is refused
    again = t.post(f"{A}/attendance/qr", json={"section_id": sec, "period": period, "subject_id": sub})
    assert again.status_code == 409 and again.json()["error"]["code"] == "attendance_already_taken"


def test_asset_register_depreciation_movements_and_disposal(login, owner_db):
    set_features(login, "school-a", {"campus.inventory": "on"})
    o = login("owner@school-a.example")
    tag = f"LAB-{uuid.uuid4().hex[:6]}"
    r = o.post(f"{C}/assets", json={"tag": tag, "name": "Microscope", "category": "Lab equipment", "location": "Bio lab",
                                    "custodian": "Science HOD", "purchase_date": "2024-01-15", "cost_minor": 6000000,
                                    "salvage_minor": 0, "useful_life_months": 60})
    assert r.status_code == 201, r.text
    a = r.json()
    today = institution_today()
    months = (today.year - 2024) * 12 + (today.month - 1)
    assert a["months_used"] == min(months, 60)
    assert a["accumulated_minor"] == 6000000 * min(months, 60) // 60
    assert a["book_value_minor"] == 6000000 - a["accumulated_minor"]
    dup = o.post(f"{C}/assets", json={"tag": tag.lower(), "name": "Other", "category": "Lab equipment"})
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "asset_tag_exists"
    assert o.post(f"{C}/assets", json={"tag": f"X-{tag}", "name": "Bad", "category": "Lab", "cost_minor": 10,
                                       "salvage_minor": 20}).json()["error"]["code"] == "salvage_above_cost"

    mv = o.post(f"{C}/assets/{a['id']}/movements", json={"kind": "moved", "to_location": "Physics lab", "custodian": "Lab assistant"})
    assert mv.status_code == 201 and mv.json()["location"] == "Physics lab"
    assert o.post(f"{C}/assets/{a['id']}/movements", json={"kind": "moved"}).json()["error"]["code"] == "destination_required"
    hist = o.get(f"{C}/assets/{a['id']}").json()["history"]
    assert [h["kind"] for h in hist][:2] == ["moved", "registered"] and hist[0]["from"] == "Bio lab"
    # history is append-only in the database
    import pytest
    from sqlalchemy.exc import DBAPIError
    with pytest.raises(DBAPIError):
        owner_db.execute(text("update asset_movement set note = 'x' where asset_id = :a"), {"a": a["id"]})
    owner_db.rollback()

    # disposal is maker-checker: one person asks with a reason, a different person confirms
    store = login("store@school-a.example")
    assert o.post(f"{C}/assets/{a['id']}/dispose", json={}).json()["error"]["code"] == "no_disposal_request"
    assert store.post(f"{C}/assets/{a['id']}/dispose-request", json={"reason": "no"}).status_code == 422
    req = store.post(f"{C}/assets/{a['id']}/dispose-request", json={"reason": "Broken lens beyond repair"})
    assert req.status_code == 200 and req.json()["disposal_pending"] is True
    own = store.post(f"{C}/assets/{a['id']}/dispose", json={})
    assert own.status_code == 403 and own.json()["error"]["code"] == "second_person_required"
    d = o.post(f"{C}/assets/{a['id']}/dispose", json={})
    assert d.status_code == 200 and d.json()["status"] == "disposed"
    assert o.post(f"{C}/assets/{a['id']}/movements", json={"kind": "verified"}).json()["error"]["code"] == "asset_disposed"
    listed = o.get(f"{C}/assets", params={"q": tag}).json()
    assert listed["items"][0]["status"] == "disposed" and listed["totals"]["count"] == 0
    # teachers and families have no access to the register
    assert login("parent@school-a.example").get(f"{C}/assets").status_code == 403


def test_post_register_numbers_and_hand_over(login):
    o = login("owner@school-a.example")
    r1 = o.post(f"{C}/postal", json={"direction": "inward", "kind": "courier", "party": "CBSE Regional Office",
                                     "addressee": "Principal", "carrier": "India Post", "tracking_no": "EE123456789IN"})
    r2 = o.post(f"{C}/postal", json={"direction": "inward", "kind": "letter", "party": "Parent of 8A student"})
    assert r1.status_code == 201 and r2.status_code == 201, r1.text
    n1, n2 = int(r1.json()["ref_no"].rsplit("-", 1)[1]), int(r2.json()["ref_no"].rsplit("-", 1)[1])
    assert r1.json()["ref_no"].startswith("IN-") and n2 == n1 + 1
    out = o.post(f"{C}/postal", json={"direction": "outward", "kind": "letter", "party": "District Education Officer"})
    assert out.json()["ref_no"].startswith("OUT-") and out.json()["status"] == "dispatched"
    h = o.post(f"{C}/postal/{r1.json()['id']}/hand-over", json={"handed_to": "Principal's office"})
    assert h.json()["status"] == "handed_over" and h.json()["handed_at"]
    assert o.post(f"{C}/postal/{r1.json()['id']}/hand-over", json={"handed_to": "Again"}).status_code == 409
    assert o.post(f"{C}/postal/{out.json()['id']}/hand-over", json={"handed_to": "Front desk"}).json()["error"]["code"] == "not_inward"
    found = o.get(f"{C}/postal", params={"q": "EE123456789IN"}).json()
    assert [x["id"] for x in found] == [r1.json()["id"]]
    assert login("teacher@school-a.example").get(f"{C}/postal").status_code == 403


def test_health_checkup_privacy(login, owner_db):
    set_features(login, "school-a", {"student.health": "on"})
    nurse = login("clinic@school-a.example")
    parent = login("parent@school-a.example")
    child = guardian_children(owner_db, "parent@school-a.example")[0]
    other = str(owner_db.execute(text("select s.id from student s join tenant t on t.id = s.tenant_id where t.slug='school-a' "
                                      "and s.id <> all(:c) limit 1"),
                                 {"c": [uuid.UUID(x) for x in guardian_children(owner_db, "parent@school-a.example")]}).scalar())
    c = nurse.post(f"{C}/clinic/checkups", json={"name": "Annual medical 2026", "kind": "general",
                                                 "held_on": institution_today().isoformat(), "conducted_by": "Dr. Demo (synthetic)"})
    assert c.status_code == 201, c.text
    cid = c.json()["id"]
    r = nurse.put(f"{C}/clinic/checkups/{cid}/results", json={"student_id": child, "height_mm": 1400, "weight_g": 35000,
                                                               "vision_left": "6/6", "vision_right": "6/9",
                                                               "referral": "Eye test advised"})
    assert r.status_code == 200 and r.json()["bmi"] == 17.9, r.text
    nurse.put(f"{C}/clinic/checkups/{cid}/results", json={"student_id": other, "height_mm": 1300, "weight_g": 30000})
    bad = nurse.put(f"{C}/clinic/checkups/{cid}/results", json={"student_id": child, "vision_left": "good"})
    assert bad.status_code == 422

    # before publishing, families see nothing; principal sees counts only, never the named results
    assert not [x for x in parent.get(f"{C}/clinic/checkups-mine").json() if x["checkup"]["id"] == cid]
    pr = login("principal@school-a.example")
    assert pr.get(f"{C}/clinic/checkups/{cid}/results").status_code == 403
    summ = pr.get(f"{C}/clinic/checkups/{cid}/summary").json()
    assert summ["recorded"] == 2 and summ["referrals"] == 1 and summ["vision_follow_up"] == 1 and "results" not in summ

    assert nurse.post(f"{C}/clinic/checkups/{cid}/publish").json()["status"] == "published"
    mine = [x for x in parent.get(f"{C}/clinic/checkups-mine").json() if x["checkup"]["id"] == cid]
    assert [x["student_id"] for x in mine] == [child] and mine[0]["referral"] == "Eye test advised"
    # published results are final
    assert nurse.put(f"{C}/clinic/checkups/{cid}/results", json={"student_id": child}).json()["error"]["code"] == "checkup_published"


def test_knowledge_base_audience_and_drafts(login):
    o = login("owner@school-a.example")
    tag = uuid.uuid4().hex[:6]
    staff = o.post("/api/v1/connect/kb", json={"title": f"How to take attendance {tag}", "category": "Teaching",
                                               "body": "Open Attendance, pick the class and mark each student.",
                                               "audience": "staff", "status": "published", "tags": ["Attendance"]})
    fam = o.post("/api/v1/connect/kb", json={"title": f"How to pay fees {tag}", "category": "Fees",
                                             "body": "Open Fees in the parent portal and choose Pay now.",
                                             "audience": "guardians", "status": "published"})
    draft = o.post("/api/v1/connect/kb", json={"title": f"Draft note {tag}", "body": "Not ready for anyone yet.",
                                               "audience": "all"})
    assert staff.status_code == fam.status_code == draft.status_code == 201, staff.text
    assert staff.json()["tags"] == ["attendance"]

    p = login("parent@school-a.example")
    t = login("teacher@school-a.example")
    ptitles = {x["title"] for x in p.get("/api/v1/connect/kb", params={"q": tag}).json()["items"]}
    ttitles = {x["title"] for x in t.get("/api/v1/connect/kb", params={"q": tag}).json()["items"]}
    assert ptitles == {f"How to pay fees {tag}"}
    assert ttitles == {f"How to take attendance {tag}"}
    assert p.get(f"/api/v1/connect/kb/{staff.json()['id']}").status_code == 404
    assert p.get(f"/api/v1/connect/kb/{draft.json()['id']}").status_code == 404
    assert p.post("/api/v1/connect/kb", json={"title": "x" * 5, "body": "y" * 20}).status_code == 403
    assert p.post(f"/api/v1/connect/kb/{fam.json()['id']}/feedback", json={"helpful": True}).status_code == 200
    assert o.get(f"/api/v1/connect/kb/{fam.json()['id']}").json()["helpful"] == 1
    # editors keep versions straight
    a = draft.json()
    up = o.put(f"/api/v1/connect/kb/{a['id']}", json={"title": a["title"], "body": "Now ready for everyone.", "audience": "all",
                                                      "status": "published", "version": a["version"]})
    assert up.status_code == 200 and up.json()["status"] == "published"
    assert o.put(f"/api/v1/connect/kb/{a['id']}", json={"title": a["title"], "body": "Stale edit here.", "version": a["version"]}
                 ).json()["error"]["code"] == "version_conflict"
    assert f"Draft note {tag}" in {x["title"] for x in p.get("/api/v1/connect/kb", params={"q": tag}).json()["items"]}
