"""Labs, on-screen evaluation of scanned answer scripts, birthday wishes (gap build 2026-12-24). Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import text

from aakshara.core.clock import institution_today
from tests.integration.test_w3_lms import EICAR, PDF
from tests.integration.w4_support import set_features

from .test_w2_exams import E, _one, _roster, _subject, _tid

C = "/api/v1/campus"
CONNECT = "/api/v1/connect"


def _upload(s, url: str, data: dict, body: bytes, name: str = "script.pdf", ctype: str = "application/pdf"):
    return s.c.post(url, data=data, files={"file": (name, body, ctype)}, headers={"X-CSRF-Token": s.csrf})


# ------------------------------------------------------------------------------------------------- labs
def test_lab_stock_bookings_and_breakage(login, owner_db):
    set_features(login, "school-a", {"campus.labs": "on"})
    store = login("store@school-a.example")
    t = login("teacher@school-a.example")
    t2 = login("teacher2@school-a.example", mfa=False)
    tag = uuid.uuid4().hex[:5]
    lab = store.post(f"{C}/labs", json={"name": f"Chemistry Lab {tag}", "kind": "chemistry", "room": "B-12",
                                       "capacity": 32, "in_charge": "Lab assistant",
                                       "safety_note": "Goggles on at all times."})
    assert lab.status_code == 201, lab.text
    lid = lab.json()["id"]
    assert t.post(f"{C}/labs", json={"name": "Teacher lab", "kind": "physics"}).status_code == 403
    assert store.post(f"{C}/labs", json={"name": f"Chemistry Lab {tag}", "kind": "chemistry"}).json()["error"]["code"] == "lab_exists"

    tube = store.post(f"{C}/labs/{lid}/items", json={"name": "Test tube", "kind": "equipment", "quantity": 40,
                                                     "min_level": 20}).json()
    acid = store.post(f"{C}/labs/{lid}/items", json={"name": "Dilute HCl", "kind": "chemical", "unit": "ml",
                                                     "quantity": 500, "min_level": 100, "hazard": "corrosive"}).json()
    assert tube["quantity"] == 40 and acid["hazard"] == "corrosive"

    # bookings: no double booking, no past dates, only the booker or lab staff can cancel
    day = (institution_today() + timedelta(days=2)).isoformat()
    sec = _roster(owner_db, "school-a", "Class 8-A")[0]
    b = t.post(f"{C}/labs/{lid}/bookings", json={"section_id": sec, "on_date": day, "start_period": 3, "end_period": 4,
                                                 "purpose": "Acids and bases practical"})
    assert b.status_code == 201, b.text
    clash = t2.post(f"{C}/labs/{lid}/bookings", json={"on_date": day, "start_period": 4, "end_period": 5,
                                                      "purpose": "Overlapping slot"})
    assert clash.status_code == 409 and clash.json()["error"]["code"] == "lab_booked"
    assert t2.post(f"{C}/labs/{lid}/bookings", json={"on_date": day, "start_period": 5, "end_period": 5,
                                                     "purpose": "Next period is free"}).status_code == 201
    past = (institution_today() - timedelta(days=1)).isoformat()
    assert t.post(f"{C}/labs/{lid}/bookings", json={"on_date": past, "start_period": 1, "end_period": 1,
                                                    "purpose": "Yesterday"}).json()["error"]["code"] == "date_in_past"
    bid = b.json()["id"]
    assert t2.post(f"{C}/lab-bookings/{bid}/cancel", json={"reason": "not mine"}).status_code == 403
    listed = t.get(f"{C}/labs/{lid}/bookings").json()["items"]
    assert any(x["id"] == bid and x["mine"] and x["section"] == "Class 8-A" for x in listed)

    # stock: teachers use and report breakage, cannot restock; shelf never goes negative
    st = _roster(owner_db, "school-a", "Class 8-A")[1][0]
    used = t.post(f"{C}/labs/items/{acid['id']}/movements", json={"kind": "used", "quantity": 450, "booking_id": bid})
    assert used.status_code == 201 and used.json()["item"]["quantity"] == 50 and used.json()["item"]["low"] is True
    over = t.post(f"{C}/labs/items/{acid['id']}/movements", json={"kind": "used", "quantity": 60})
    assert over.status_code == 409 and over.json()["error"]["code"] == "insufficient_stock"
    broke = t.post(f"{C}/labs/items/{tube['id']}/movements", json={"kind": "broken", "quantity": 2, "student_id": st,
                                                                    "note": "Dropped during heating"})
    assert broke.status_code == 201 and broke.json()["item"]["quantity"] == 38
    assert t.post(f"{C}/labs/items/{tube['id']}/movements", json={"kind": "restocked", "quantity": 5}
                  ).json()["error"]["code"] == "lab_staff_only"
    assert t.post(f"{C}/labs/items/{tube['id']}/movements", json={"kind": "used", "quantity": 1, "student_id": st}
                  ).status_code == 422  # a student is only named for a breakage
    cnt = store.post(f"{C}/labs/items/{tube['id']}/movements", json={"kind": "counted", "quantity": 36})
    assert cnt.status_code == 422 and cnt.json()["error"]["code"] == "count_reason_required"
    cnt = store.post(f"{C}/labs/items/{tube['id']}/movements", json={"kind": "counted", "quantity": 36,
                                                                      "note": "Two found cracked at stock count"})
    assert cnt.json()["item"]["quantity"] == 36
    hist = t.get(f"{C}/labs/{lid}/movements").json()["items"]
    assert [h["kind"] for h in hist][:3] == ["counted", "broken", "used"]
    assert next(h for h in hist if h["kind"] == "broken")["admission_no"]
    # the movement log is append-only in the database
    import pytest
    from sqlalchemy.exc import DBAPIError
    with pytest.raises(DBAPIError):
        owner_db.execute(text("update lab_movement set delta = 0 where item_id = :i"), {"i": tube["id"]})
    owner_db.rollback()
    labs = t.get(f"{C}/labs").json()
    assert next(x for x in labs["items"] if x["id"] == lid)["low_stock"] == 1 and labs["can_administer"] is False
    assert login("parent@school-a.example").get(f"{C}/labs").status_code == 403


# ---------------------------------------------------------------------------------------- digital evaluation
def test_on_screen_evaluation_blind_marking_and_release(login, owner_db):
    set_features(login, "school-a", {"exams.digital_evaluation": "on"})
    ex = login("exams@school-a.example")
    year = str(_one(owner_db, "SELECT id FROM academic_year WHERE tenant_id=:t AND code='2026-27'", t=_tid(owner_db, "school-a")))
    sec, roster = _roster(owner_db, "school-a", "Class 8-A")
    math = _subject(owner_db, "school-a", "MATH8")
    scheme = ex.post(f"{E}/schemes", json={"code": f"OSE-{uuid.uuid4().hex[:4]}"}).json()["id"]
    sid = ex.post(f"{E}/sessions", json={"academic_year_id": year, "name": "On-screen Term", "scheme_version_id": scheme,
                                         "section_ids": [sec], "min_attendance_pct": 0}).json()["id"]
    ex.post(f"{E}/sessions/{sid}/papers", json={"subject_id": math, "on_date": "2026-12-12"})
    ex.post(f"{E}/sessions/{sid}/advance")
    ex.post(f"{E}/sessions/{sid}/register")

    qs = [{"no": "1", "max": 20}, {"no": "2a", "max": 15}, {"no": "2b", "max": 25}]
    bad = ex.post(f"{E}/sessions/{sid}/evaluation-batches", json={"subject_id": math, "component": "external",
                                                                  "questions": qs[:2]})
    assert bad.json()["error"]["code"] == "questions_total_mismatch"
    bt = ex.post(f"{E}/sessions/{sid}/evaluation-batches", json={"subject_id": math, "component": "external", "questions": qs})
    assert bt.status_code == 201, bt.text
    bid = bt.json()["id"]
    t = login("teacher@school-a.example")
    assert t.post(f"{E}/sessions/{sid}/evaluation-batches", json={"subject_id": math, "component": "internal",
                                                                  "questions": [{"no": "1", "max": 40}]}).status_code == 403

    # uploads: malware and wrong types refused; one script per registered student
    two = roster[:2]
    url = f"{E}/evaluation-batches/{bid}/scripts"
    assert _upload(ex, url, {"student_id": two[0]}, PDF + EICAR).json()["error"]["code"] == "upload_infected"
    assert _upload(ex, url, {"student_id": two[0]}, b"MZ\x90", "x.exe", "application/x-msdownload").status_code == 422
    assert _upload(ex, url, {"student_id": str(uuid.uuid4())}, PDF).json()["error"]["code"] == "not_registered"
    codes = {}
    for s_id in two:
        r = _upload(ex, url, {"student_id": s_id, "pages": "8"}, PDF)
        assert r.status_code == 201, r.text
        codes[s_id] = r.json()["code"]
    assert len(set(codes.values())) == 2 and all(len(c) == 8 for c in codes.values())
    detail = ex.get(f"{E}/evaluation-batches/{bid}").json()
    assert detail["batch"]["uploaded"] == 2 and len(detail["missing"]) == len(roster) - 2
    teacher_id = str(_one(owner_db, "SELECT id FROM app_user WHERE email='teacher@school-a.example'"))
    parent_id = str(_one(owner_db, "SELECT id FROM app_user WHERE email='parent@school-a.example'"))
    assert any(e["id"] == teacher_id for e in detail["evaluators"])
    assert ex.post(f"{E}/evaluation-batches/{bid}/assign", json={"evaluator_id": parent_id}
                   ).json()["error"]["code"] == "not_an_evaluator"
    assert ex.post(f"{E}/evaluation-batches/{bid}/assign", json={"evaluator_id": teacher_id}).json()["assigned"] == 2

    # blind: the evaluator sees codes and questions, never names
    mine = t.get(f"{E}/my-scripts").json()["items"]
    batch = next(b for b in mine if b["id"] == bid)
    scripts = batch["my_scripts"]
    assert {s["code"] for s in scripts} == set(codes.values())
    assert all("student" not in s and "student_id" not in s and "admission_no" not in s for s in scripts)
    assert t.get(f"{E}/my-scripts/{scripts[0]['id']}/file").json()["url"]
    t2 = login("teacher2@school-a.example", mfa=False)
    assert t2.get(f"{E}/my-scripts/{scripts[0]['id']}/file").status_code == 404
    assert t2.put(f"{E}/my-scripts/{scripts[0]['id']}", json={"marks": {"1": 1}, "version": 1}).status_code == 404

    s0, s1 = scripts
    over = t.put(f"{E}/my-scripts/{s0['id']}", json={"marks": {"1": 21, "2a": 10, "2b": 10}, "version": s0["version"]})
    assert over.json()["error"]["code"] == "marks_exceed_max"
    part = t.put(f"{E}/my-scripts/{s0['id']}", json={"marks": {"1": 18}, "version": s0["version"]})
    assert part.json()["error"]["code"] == "questions_missing"
    draft = t.put(f"{E}/my-scripts/{s0['id']}", json={"marks": {"1": 18}, "version": s0["version"], "final": False}).json()
    assert draft["status"] == "assigned" and draft["total"] == 18
    stale = t.put(f"{E}/my-scripts/{s0['id']}", json={"marks": {"1": 18, "2a": 12, "2b": 20}, "version": s0["version"]})
    assert stale.json()["error"]["code"] == "version_conflict"
    done0 = t.put(f"{E}/my-scripts/{s0['id']}", json={"marks": {"1": 18, "2a": 12, "2b": 20}, "version": draft["version"],
                                                     "remarks": "Clear working"}).json()
    assert done0["status"] == "evaluated" and done0["total"] == 50

    # release waits for every script, open marks entry and a second person
    assert ex.post(f"{E}/evaluation-batches/{bid}/release").json()["error"]["code"] == "marks_entry_closed"
    ex.post(f"{E}/sessions/{sid}/advance")  # registration -> marks_entry
    assert ex.post(f"{E}/evaluation-batches/{bid}/release").json()["error"]["code"] == "scripts_pending"
    t.put(f"{E}/my-scripts/{s1['id']}", json={"marks": {"1": 5, "2a": None, "2b": 9}, "version": s1["version"]})
    out = ex.post(f"{E}/evaluation-batches/{bid}/release")
    assert out.status_code == 200, out.text
    assert out.json()["marks_written"] == 2
    code_to_student = {v: k for k, v in codes.items()}
    got = {m["student_id"]: m["marks"] for m in ex.get(f"{E}/sessions/{sid}/marks", params={"subject_id": math}).json()
           if m["component"] == "external"}
    assert got[code_to_student[s0["code"]]] == 50 and got[code_to_student[s1["code"]]] == 14
    assert t.put(f"{E}/my-scripts/{s0['id']}", json={"marks": {"1": 1, "2a": 1, "2b": 1}, "version": done0["version"]}
                 ).json()["error"]["code"] == "batch_released"
    assert _upload(ex, url, {"student_id": roster[2]}, PDF).json()["error"]["code"] == "batch_released"
    assert bid not in {b["id"] for b in t.get(f"{E}/my-scripts").json()["items"]}


def test_evaluator_cannot_release_own_batch(login, owner_db):
    set_features(login, "school-a", {"exams.digital_evaluation": "on"})
    ex = login("exams@school-a.example")
    year = str(_one(owner_db, "SELECT id FROM academic_year WHERE tenant_id=:t AND code='2026-27'", t=_tid(owner_db, "school-a")))
    sec, roster = _roster(owner_db, "school-a", "Class 8-A")
    math = _subject(owner_db, "school-a", "MATH8")
    scheme = ex.post(f"{E}/schemes", json={"code": f"OSF-{uuid.uuid4().hex[:4]}"}).json()["id"]
    sid = ex.post(f"{E}/sessions", json={"academic_year_id": year, "name": "Self release", "scheme_version_id": scheme,
                                         "section_ids": [sec], "min_attendance_pct": 0}).json()["id"]
    ex.post(f"{E}/sessions/{sid}/papers", json={"subject_id": math, "on_date": "2026-12-13"})
    ex.post(f"{E}/sessions/{sid}/advance")
    ex.post(f"{E}/sessions/{sid}/register")
    ex.post(f"{E}/sessions/{sid}/advance")
    bid = ex.post(f"{E}/sessions/{sid}/evaluation-batches", json={"subject_id": math, "component": "internal",
                                                                  "questions": [{"no": "1", "max": 40}]}).json()["id"]
    _upload(ex, f"{E}/evaluation-batches/{bid}/scripts", {"student_id": roster[0]}, PDF)
    me = str(_one(owner_db, "SELECT id FROM app_user WHERE email='exams@school-a.example'"))
    assert ex.post(f"{E}/evaluation-batches/{bid}/assign", json={"evaluator_id": me}).json()["assigned"] == 1
    sc = ex.get(f"{E}/my-scripts").json()["items"][0]["my_scripts"][0]
    ex.put(f"{E}/my-scripts/{sc['id']}", json={"marks": {"1": 30}, "version": sc["version"]})
    r = ex.post(f"{E}/evaluation-batches/{bid}/release")
    assert r.status_code == 403 and r.json()["error"]["code"] == "second_person_required"


# -------------------------------------------------------------------------------------------- birthdays
def test_birthday_list_and_in_app_wish(login, owner_db):
    set_features(login, "school-a", {"connect.birthdays": "on"})
    set_features(login, "college-c", {"connect.birthdays": "on"})
    ctid = _tid(owner_db, "college-c")
    today = institution_today()
    _sec, roster = _roster(owner_db, "school-a", "Class 8-A")
    sid = roster[0]
    soon_id = roster[1]
    old = {r[0]: r[1] for r in owner_db.execute(text("SELECT id::text, date_of_birth FROM student WHERE id IN (:a, :b)"),
                                                {"a": sid, "b": soon_id})}
    emp = owner_db.execute(text("SELECT e.id::text, e.date_of_birth FROM employee e JOIN app_user u ON u.id = e.user_id "
                                "WHERE e.tenant_id = :t AND u.email = 'teacher2@college-c.example'"), {"t": ctid}).first()
    try:
        owner_db.execute(text("UPDATE student SET date_of_birth = :d WHERE id = :i"),
                         {"d": today.replace(year=2013) if not (today.month == 2 and today.day == 29) else today.replace(year=2012),
                          "i": sid})
        owner_db.execute(text("UPDATE student SET date_of_birth = :d WHERE id = :i"),
                         {"d": (today + timedelta(days=3)).replace(year=2013), "i": soon_id})
        if emp:
            owner_db.execute(text("UPDATE employee SET date_of_birth = :d WHERE id = :i"),
                             {"d": today.replace(year=1990) if not (today.month == 2 and today.day == 29) else today.replace(year=1988),
                              "i": emp[0]})
        owner_db.commit()

        t = login("teacher@school-a.example")
        out = t.get(f"{CONNECT}/birthdays", params={"days": 7}).json()
        mine = {x["id"]: x for x in out["items"]}
        assert mine[sid]["days_away"] == 0 and mine[soon_id]["days_away"] == 3
        assert "2013" not in mine[sid]["on"] and "date_of_birth" not in mine[sid]
        assert out["sees_staff"] is False and not any(x["kind"] == "staff" for x in out["items"])
        early = t.post(f"{CONNECT}/birthdays/wish", json={"kind": "student", "id": soon_id})
        assert early.json()["error"]["code"] == "not_birthday_today"
        w = t.post(f"{CONNECT}/birthdays/wish", json={"kind": "student", "id": sid, "message": "Have a lovely day!"})
        assert w.status_code == 201, w.text
        assert w.json()["recipients"] >= 2  # the student and at least one guardian
        again = t.post(f"{CONNECT}/birthdays/wish", json={"kind": "student", "id": sid})
        assert again.json()["error"]["code"] == "already_wished"
        assert t.get(f"{CONNECT}/birthdays").json()["items"][0]["wished_by_me"] is True
        assert t.post(f"{CONNECT}/birthdays/wish", json={"kind": "staff", "id": emp[0] if emp else str(uuid.uuid4())}
                      ).json()["error"]["code"] == "staff_birthdays_hidden"

        p = login("parent@school-a.example")
        kids = {str(k) for k in owner_db.execute(text(
            "SELECT gs.student_id FROM guardian_student gs JOIN guardian g ON g.id = gs.guardian_id "
            "JOIN app_user u ON u.id = g.user_id WHERE u.email = 'parent@school-a.example'")).scalars()}
        if sid in kids:
            texts = [m["text"] for m in p.get(f"{CONNECT}/my-messages").json()["items"] if m["event"] == "birthday_wish"]
            assert texts and "Happy birthday" in texts[0] and "Have a lovely day!" in texts[0]
        assert p.get(f"{CONNECT}/birthdays").status_code == 403

        assert emp, "college-c seeds staff linked to logins"
        if emp:
            hr = login("hr@college-c.example")
            staff = [x for x in hr.get(f"{CONNECT}/birthdays").json()["items"] if x["kind"] == "staff"]
            assert any(x["id"] == emp[0] and x["days_away"] == 0 for x in staff)
            assert hr.post(f"{CONNECT}/birthdays/wish", json={"kind": "staff", "id": emp[0]}).status_code == 201
            t2 = login("teacher2@college-c.example", mfa=False)
            assert any(m["event"] == "birthday_wish" for m in t2.get(f"{CONNECT}/my-messages").json()["items"])
    finally:
        owner_db.rollback()
        for i, d in old.items():
            owner_db.execute(text("UPDATE student SET date_of_birth = :d WHERE id = :i"), {"d": d, "i": i})
        if emp:
            owner_db.execute(text("UPDATE employee SET date_of_birth = :d WHERE id = :i"), {"d": emp[1], "i": emp[0]})
        owner_db.commit()
