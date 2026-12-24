"""Screens over finished server work (gap build 2026-12-24): parent-teacher meetings, certificate requests and class ID
cards, hall tickets and seating, canteen counter, internships and alumni, Kalashala credits, surveys and government
returns. Synthetic data only; nothing is sent outside the platform."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from tests.integration.test_daily_learning import _section_of
from tests.integration.test_w2_exams import E, _one, _roster, _subject, _tid
from tests.integration.test_w3_lms import guardian_children
from tests.integration.w4_support import add_member, set_features

A = "/api/v1/academics"


def test_ptm_slots_booking_and_private_notes(login, owner_db):
    t = login("teacher@school-a.example")
    p = login("parent@school-a.example")
    child = guardian_children(owner_db, "parent@school-a.example")[0]
    sec = _section_of(owner_db, child)
    assert sec in {s["id"] for s in t.get(f"{A}/ptm/sections").json()}
    start = (datetime.now(UTC) + timedelta(days=3)).replace(microsecond=0)
    r = t.post(f"{A}/ptm/slots", json={"section_id": sec, "starts_at": start.isoformat(), "slot_minutes": 10, "count": 3})
    assert r.status_code == 201, r.text
    ids = r.json()["ids"]

    mine = next(c for c in p.get(f"{A}/ptm/mine").json() if c["student_id"] == child)
    assert {s["id"] for s in mine["open"]} >= set(ids) and mine["open"][0]["teacher"]
    if mine["booked"] is None:
        assert p.post(f"{A}/ptm/slots/{ids[0]}/book", json={"student_id": child}).status_code == 200
    mine = next(c for c in p.get(f"{A}/ptm/mine").json() if c["student_id"] == child)
    assert mine["booked"] is not None and all(s["id"] != mine["booked"]["id"] for s in mine["open"])

    rows = {s["id"]: s for s in t.get(f"{A}/ptm/slots", params={"section_id": sec}).json()}
    booked = rows[mine["booked"]["id"]]
    assert booked["student"] and booked["mine"] is True
    assert t.post(f"{A}/ptm/slots/{booked['id']}/notes", json={"notes": "Discussed reading", "version": booked["version"]}).status_code == 200
    # the parent's own view never carries the teacher's notes
    prow = next(s for s in p.get(f"{A}/ptm/slots", params={"section_id": sec}).json() if s["id"] == booked["id"])
    assert "confidential_notes" not in prow
    assert t.get(f"{A}/ptm/mine").status_code == 403


def test_certificate_request_and_class_id_cards(login, owner_db):
    pr = login("principal@school-a.example")
    o = login("owner@school-a.example")
    child = guardian_children(owner_db, "parent@school-a.example")[0]
    r = pr.post("/api/v1/documents/issues", json={"doc_type": "character_certificate", "subject_type": "student",
                                                   "subject_id": child, "data": {"purpose": "Scholarship", "period": "2020 to 2026"}})
    assert r.status_code == 201 and r.json()["status"] == "pending", r.text
    assert pr.post(f"/api/v1/documents/issues/{r.json()['id']}/approve").status_code == 409  # self-approval
    ok = o.post(f"/api/v1/documents/issues/{r.json()['id']}/approve")
    assert ok.status_code == 200 and ok.json()["number"].startswith("CHC/")

    sec = _section_of(owner_db, child)
    ids = [x["id"] for x in o.get("/api/v1/students", params={"section_id": sec, "limit": 200}).json()["items"]]
    job = o.post("/api/v1/documents/jobs", json={"doc_type": "id_card", "subject_ids": ids})
    assert job.status_code == 202 and job.json()["total"] == len(ids), job.text

    # SEC-03: a campus-limited accountant cannot raise cards for a student of another campus
    tid = _tid(owner_db, "school-a")
    c1, c2 = owner_db.execute(text("SELECT id FROM campus WHERE tenant_id = :t ORDER BY code LIMIT 2"), {"t": tid}).scalars().all()
    here, away = ids[0], ids[-1]
    orig = dict(owner_db.execute(text("SELECT id::text, campus_id FROM student WHERE id IN (:a, :b)"), {"a": here, "b": away}).all())
    owner_db.execute(text("UPDATE student SET campus_id=:c WHERE id=:s"), {"c": c1, "s": here})
    owner_db.execute(text("UPDATE student SET campus_id=:c WHERE id=:s"), {"c": c2, "s": away})
    owner_db.commit()
    email = f"acc-{uuid.uuid4().hex[:6]}@school-a.example"
    uid = add_member(owner_db, "school-a", email, "accountant", mfa=True)
    owner_db.execute(text("UPDATE membership SET campus_ids = CAST(:c AS json) WHERE user_id = :u"), {"c": f'["{c1}"]', "u": uid})
    owner_db.commit()
    acc = login(email)
    try:
        assert acc.post("/api/v1/documents/jobs", json={"doc_type": "id_card", "subject_ids": [here, away]}).status_code == 404
        assert acc.post("/api/v1/documents/jobs", json={"doc_type": "id_card", "subject_ids": [here]}).status_code == 202
    finally:
        for sid, cid in orig.items():
            owner_db.execute(text("UPDATE student SET campus_id=:c WHERE id=:s"), {"c": cid, "s": sid})
        owner_db.commit()


def test_hall_tickets_registrations_and_seat_plan(login, owner_db):
    ex = login("exams@school-a.example")
    year = str(_one(owner_db, "SELECT id FROM academic_year WHERE tenant_id=:t AND code='2026-27'", t=_tid(owner_db, "school-a")))
    sec, roster = _roster(owner_db, "school-a", "Class 8-A")
    math = _subject(owner_db, "school-a", "MATH8")
    scheme = ex.post(f"{E}/schemes", json={"code": f"HALL-{uuid.uuid4().hex[:6]}"}).json()["id"]
    sid = ex.post(f"{E}/sessions", json={"academic_year_id": year, "name": "Hall ticket term", "scheme_version_id": scheme,
                                         "section_ids": [sec], "min_attendance_pct": 0}).json()["id"]
    pid = ex.post(f"{E}/sessions/{sid}/papers", json={"subject_id": math, "on_date": "2027-02-11"}).json()["id"]
    ex.post(f"{E}/sessions/{sid}/advance")
    ex.post(f"{E}/sessions/{sid}/register")
    regs = ex.get(f"{E}/sessions/{sid}/registrations").json()
    assert len(regs) == len(roster) and all(r["full_name"] and r["admission_no"] for r in regs)
    assert ex.post(f"{E}/sessions/{sid}/hall-tickets").json()["requested"] == len(roster)
    assert all(r["hall_ticket_requested"] for r in ex.get(f"{E}/sessions/{sid}/registrations").json())

    plan = ex.get(f"{E}/papers/{pid}/seating").json()
    assert plan["seats"] == []
    o = login("owner@school-a.example")
    campus = str(_one(owner_db, "SELECT id FROM campus WHERE tenant_id=:t LIMIT 1", t=_tid(owner_db, "school-a")))
    room = o.post(f"{A}/rooms", json={"campus_id": campus, "code": f"EXH-{uuid.uuid4().hex[:4]}", "capacity": len(roster) + 5,
                                      "kind": "hall"}).json()["id"]
    assert any(r["id"] == room and r["busy"] is False for r in ex.get(f"{E}/papers/{pid}/seating").json()["rooms"])
    assert ex.post(f"{E}/papers/{pid}/seating", json={"room_ids": [room]}).json()["seated"] == len(roster)
    plan = ex.get(f"{E}/papers/{pid}/seating").json()
    assert len(plan["seats"]) == len(roster) and plan["seats"][0]["full_name"] and plan["seats"][0]["seat_no"] == 1


def test_canteen_menu_sale_day_totals_and_cancel(login, owner_db):
    set_features(login, "school-a", {"campus.inventory": "on", "campus.canteen": "on"})
    add_member(owner_db, "school-a", "store@school-a.example", "store_manager")
    sm = login("store@school-a.example")
    code = f"IDLI-{uuid.uuid4().hex[:6]}"
    item = sm.post("/api/v1/campus/inventory/items", json={"code": code, "name": "Idli plate", "category": "canteen",
                                                           "price_minor": 3000, "allergens": ["gluten"]})
    assert item.status_code == 201, item.text
    iid = item.json()["id"]
    sm.post(f"/api/v1/campus/inventory/items/{iid}/movements", json={"qty": 10, "kind": "receipt", "reason": "Morning batch"})
    menu = {m["id"]: m for m in sm.get("/api/v1/campus/canteen/menu").json()}
    assert menu[iid]["stock_qty"] == 10 and menu[iid]["allergens"] == ["gluten"]
    before = sm.get("/api/v1/campus/canteen/orders").json()["totals_minor"].get("cash", 0)
    sale = sm.post("/api/v1/campus/canteen/orders", headers={"Idempotency-Key": str(uuid.uuid4())},
                   json={"lines": [{"item_id": iid, "qty": 2}], "payment_mode": "cash"})
    assert sale.status_code == 201 and sale.json()["total_minor"] == 6000
    day = sm.get("/api/v1/campus/canteen/orders").json()
    assert day["totals_minor"]["cash"] == before + 6000 and day["orders"][0]["id"] == sale.json()["id"]
    assert day["orders"][0]["items"] == 2
    assert sm.post(f"/api/v1/campus/canteen/orders/{sale.json()['id']}/cancel").json()["status"] == "cancelled"
    assert sm.get("/api/v1/campus/canteen/orders").json()["totals_minor"].get("cash", 0) == before
    assert next(m for m in sm.get("/api/v1/campus/canteen/menu").json() if m["id"] == iid)["stock_qty"] == 10


def test_internships_and_alumni_self_service(login, owner_db):
    o = login("owner@college-c.example")
    s = login("student@college-c.example", mfa=False)
    sid = str(_one(owner_db, "SELECT s.id FROM student s JOIN app_user u ON u.id=s.user_id WHERE u.email='student@college-c.example'"))
    r = o.post("/api/v1/career/internships", json={"student_id": sid, "organisation": "Synthetic Labs", "mentor_name": "R. Rao",
                                                    "start_date": "2026-06-01", "end_date": "2026-07-31"})
    assert r.status_code == 201
    row = next(i for i in o.get("/api/v1/career/internships").json() if i["id"] == r.json()["id"])
    assert row["full_name"] and row["admission_no"] and row["mentor_name"] == "R. Rao"

    assert s.get("/api/v1/career/alumni/me").json()["opt_in_directory"] in (False, True)
    assert s.put("/api/v1/career/alumni/me", json={"opt_in_directory": True, "headline": "Backend developer",
                                                   "mentor_available": True}).status_code == 200
    me = s.get("/api/v1/career/alumni/me").json()
    assert me == {"opt_in_directory": True, "headline": "Backend developer", "mentor_available": True, "graduation_year": None}
    assert any(a["headline"] == "Backend developer" for a in o.get("/api/v1/career/alumni/directory").json())
    s.put("/api/v1/career/alumni/me", json={"opt_in_directory": False})
    assert not any(a["headline"] == "Backend developer" for a in o.get("/api/v1/career/alumni/directory").json())


def test_kalashala_credit_lists_and_revaluation_by_code(login, owner_db):
    o = login("owner@college-c.example")
    sid = str(_one(owner_db, "SELECT s.id FROM student s JOIN app_user u ON u.id=s.user_id WHERE u.email='student@college-c.example'"))
    regs = o.get(f"{A}/course-registrations", params={"student_id": sid})
    assert regs.status_code == 200 and isinstance(regs.json(), list)
    ct = o.post(f"{A}/credit-transfers", json={"student_id": sid, "source_institution": "Synthetic University",
                                               "source_course": "Discrete Maths", "credits": 4}).json()
    row = next(x for x in o.get(f"{A}/credit-transfers", params={"status": "requested"}).json() if x["id"] == ct["id"])
    assert row["requested_by_me"] and row["full_name"] and row["credits"] == 4
    assert o.post(f"{A}/credit-transfers/{ct['id']}/decide", json={"approve": True, "reason": "own"}).status_code == 403

    # revaluation by subject code (results list subjects by code); the student sees their own requests
    sess = str(_one(owner_db, "SELECT id FROM exam_session WHERE tenant_id=:t AND name='Semester 3 (2026)'", t=_tid(owner_db, "college-c")))
    st = login("student@college-c.example", mfa=False)
    code = _one(owner_db, "SELECT code FROM subject WHERE tenant_id=:t AND code <> 'CS201' AND program_id IS NOT NULL ORDER BY code LIMIT 1",
                t=_tid(owner_db, "college-c"))
    r = st.post(f"{E}/sessions/{sess}/students/{sid}/revaluation", json={"subject_code": code})
    assert r.status_code in (201, 409), r.text
    mine = st.get(f"{E}/revaluations", params={"student_id": sid}).json()
    assert any(x["subject_code"] == code for x in mine)
    assert st.post(f"{E}/sessions/{sess}/students/{sid}/revaluation", json={}).status_code == 422
    ex = login("exams@college-c.example")
    assert any(x["full_name"] for x in ex.get(f"{E}/revaluations", params={"status": "requested"}).json())


def test_portal_survey_answer_once_and_summary(login, owner_db):
    studio = login("owner@school-a.example")
    key = f"canteen-{uuid.uuid4().hex[:6]}"
    fid = studio.post("/api/v1/studio/forms", json={"key": key, "name": "Canteen survey", "purpose": "survey"}).json()["id"]
    schema = {"fields": [
        {"key": "rating", "type": "dropdown", "options": ["good", "okay", "poor"], "required": True, "label": {"en": "Food quality"}},
        {"key": "veg_only", "type": "checkbox", "label": {"en": "Vegetarian only?"}},
        {"key": "staff_note", "type": "text", "audience": "staff", "label": {"en": "Staff note"}}]}
    assert studio.post(f"/api/v1/studio/forms/{fid}/versions", json={"schema": schema}).status_code == 201
    assert studio.post(f"/api/v1/studio/forms/{fid}/versions/1/publish").status_code == 200

    p = login("parent@school-a.example")
    f = next(x for x in p.get("/api/v1/studio/my-forms").json() if x["key"] == key)
    assert f["answered"] is False and [x["key"] for x in f["schema"]["fields"]] == ["rating", "veg_only"]
    r = p.post(f"/api/v1/studio/forms/{key}/submissions", headers={"Idempotency-Key": str(uuid.uuid4())},
               json={"data": {"rating": "good", "veg_only": True}})
    assert r.status_code == 201, r.text
    assert next(x for x in p.get("/api/v1/studio/my-forms").json() if x["key"] == key)["answered"] is True
    s = studio.get(f"/api/v1/studio/forms/{fid}/summary").json()
    assert s["responses"] == 1
    counts = {x["key"]: x["counts"] for x in s["fields"]}
    assert counts == {"rating": {"good": 1}, "veg_only": {"yes": 1}}
    assert p.get(f"/api/v1/studio/forms/{fid}/summary").status_code == 403


def test_government_returns_lists(login, owner_db):
    from tests.integration.test_w2_exams import _set_feature

    _set_feature(login, "college-c", "integration.gov", "on")
    try:
        o = login("owner@college-c.example")
        assert "student.admission_no" in o.get("/api/v1/regulatory/sources").json()
        t = o.post("/api/v1/regulatory/templates", json={"scheme": "AISHE", "mapping": [
            {"field": "admission_no", "source": "student.admission_no", "required": True}]}).json()
        assert any(x["id"] == t["id"] and x["mapping"][0]["field"] == "admission_no" for x in o.get("/api/v1/regulatory/templates").json())
        e = o.post("/api/v1/regulatory/exports", json={"template_id": t["id"]}).json()
        row = next(x for x in o.get("/api/v1/regulatory/exports").json() if x["id"] == e["id"])
        assert row["scheme"] == "AISHE" and row["rows"] == e["rows"] and row["missing"] == 0
        assert login("teacher@college-c.example").get("/api/v1/regulatory/exports").status_code == 403
    finally:
        _set_feature(login, "college-c", "integration.gov", "off")


