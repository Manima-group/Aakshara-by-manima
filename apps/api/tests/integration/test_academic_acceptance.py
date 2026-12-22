"""Admissions and attendance acceptance checks that prove single spec sentences (V4-06 / V4-08)."""
from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.integration.test_w2_admissions import _pool

A = "/api/v1/academics"


def _absent_record(owner_db):
    return owner_db.execute(text("""SELECT r.id, r.version FROM attendance_record r JOIN attendance_session s ON s.id=r.session_id
        JOIN section sec ON sec.id=s.section_id JOIN tenant t ON t.id=s.tenant_id
        WHERE t.slug='school-a' AND sec.name='Class 8-A' AND r.status='absent' AND s.on_date < CURRENT_DATE
        ORDER BY s.on_date DESC LIMIT 1""")).one()


def test_attendance_correction_needs_reason_and_valid_clean_evidence(login, owner_db):
    """V4-08.03.02: a correction carries a reason and, when given, evidence that is a clean file of this school;
    nothing changes on the published record until another person approves (see test_correction_requires_other_approver)."""
    from aakshara.core.uploads import EICAR, accept_upload

    rec = _absent_record(owner_db)
    t = login("teacher@school-a.example")
    url = f"{A}/attendance/records/{rec.id}/corrections"
    body = {"requested_status": "present", "reason": "Was at the sports meet", "base_version": rec.version}
    assert t.post(url, json={**body, "reason": "x"}).status_code == 422  # reason required
    r = t.post(url, json={**body, "evidence_file_id": str(uuid.uuid4())})
    assert r.status_code == 422 and r.json()["error"]["code"] == "evidence_invalid"

    tid = owner_db.execute(text("SELECT id FROM tenant WHERE slug='school-a'")).scalar()
    other = owner_db.execute(text("SELECT id FROM tenant WHERE slug='college-c'")).scalar()
    bad = accept_upload(owner_db, tid, purpose="import", filename="note.csv", content_type="text/csv", data=b"a,b\n" + EICAR)
    foreign = accept_upload(owner_db, other, purpose="import", filename="note.csv", content_type="text/csv", data=b"a,b\n1,2\n")
    good = accept_upload(owner_db, tid, purpose="import", filename="note.csv", content_type="text/csv", data=b"a,b\n1,2\n")
    owner_db.commit()
    assert bad.scan_status == "infected" and good.scan_status == "clean"
    r = t.post(url, json={**body, "evidence_file_id": str(bad.id)})
    assert r.status_code == 422 and r.json()["error"]["code"] == "upload_infected"
    r = t.post(url, json={**body, "evidence_file_id": str(foreign.id)})  # another tenant's file is invisible (RLS)
    assert r.status_code == 422 and r.json()["error"]["code"] == "evidence_invalid"
    r = t.post(url, json={**body, "evidence_file_id": str(good.id)})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert owner_db.execute(text("SELECT status FROM attendance_record WHERE id=:i"), {"i": rec.id}).scalar() == "absent"
    p = login("principal@school-a.example")
    assert p.post(f"{A}/attendance/corrections/{cid}/decide", json={"approve": False, "reason": "Test cleanup"}).status_code == 200


def test_public_applicant_sees_only_their_own_application(login, app, owner_db):
    """V4-06.05.03 / V4-06.02.05: each private token shows only its own application and only status fields;
    an application id or another applicant's guess is not a token."""
    pool = _pool(login("principal@school-a.example"), owner_db, capacity=5)
    c = TestClient(app)
    base = {"tenant_slug": "school-a", "seat_pool_id": pool, "student_last_name": "Iso", "student_dob": "2014-02-03",
            "guardian_name": "G Iso", "consent": True, "captcha_token": "sandbox-pass"}
    a = c.post("/api/v1/public/applications", json={**base, "student_first_name": "Anika",
                                                    "contact_email": "anika.parent@example.org"}).json()
    b = c.post("/api/v1/public/applications", json={**base, "student_first_name": "Bhavya",
                                                    "contact_email": "bhavya.parent@example.org"}).json()
    sa = c.get(f"/api/v1/public/applications/{a['token']}").json()
    sb = c.get(f"/api/v1/public/applications/{b['token']}").json()
    assert sa["student_first_name"] == "Anika" and sb["student_first_name"] == "Bhavya"
    assert set(sa) == {"application_no", "status", "student_first_name", "submitted_at", "updated_version"}
    app_id = owner_db.execute(text("SELECT id FROM adm_application WHERE student_first_name='Anika' AND student_last_name='Iso' "
                                   "ORDER BY created_at DESC LIMIT 1")).scalar()
    for guess in (str(app_id), sa["application_no"], a["token"][:-1] + ("A" if a["token"][-1] != "A" else "B")):
        assert c.get(f"/api/v1/public/applications/{guess}").status_code == 404
    # a token cannot be used to overwrite someone else's draft: editing with A's token changes only A
    r = c.post("/api/v1/public/applications", json={**base, "token": a["token"], "student_first_name": "Anika2",
                                                    "contact_email": "anika.parent@example.org"})
    assert r.status_code == 201
    assert c.get(f"/api/v1/public/applications/{b['token']}").json()["student_first_name"] == "Bhavya"


def test_results_and_receipts_stay_readable_when_online_payments_are_off(login, owner_db):
    """V4-09.05.04: switching off a payment feature never locks a student or guardian out of academic records."""
    def change(mode):
        o = login("owner@manima.example", portal="platform")
        t = next(t for t in o.get("/api/v1/platform/tenants").json() if t["slug"] == "school-a")
        pv = o.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes/preview",
                    json={"changes": [{"feature_key": "finance.pay", "mode": mode}], "expected_version": t["config_version"]}).json()
        r = o.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes", json={"preview_id": pv["preview_id"],
                                                                                     "reason": "V4-09.05.04 records test"})
        assert r.status_code == 200, (pv, r.text)
        if r.json()["status"] == "pending_approval":
            login("approver@manima.example", portal="platform").post(f"/api/v1/platform/entitlement-changes/{pv['preview_id']}/approve")

    stu = login("student@school-a.example", mfa=False)
    g = login("parent@school-a.example", mfa=False)
    sid = str(owner_db.execute(text("SELECT s.id FROM student s JOIN app_user u ON u.id=s.user_id "
                                    "WHERE u.email='student@school-a.example'")).scalar())
    before = stu.get(f"/api/v1/exams/students/{sid}/results")
    assert before.status_code == 200
    change("off")
    try:
        assert stu.get(f"/api/v1/exams/students/{sid}/results").json() == before.json()
        assert stu.get(f"{A}/attendance/students/{sid}").status_code == 200
        assert g.get("/api/v1/receipts").status_code == 200
        r = g.post("/api/v1/finance/orders", json={"student_id": sid}, headers={"Idempotency-Key": uuid.uuid4().hex})
        assert r.status_code == 403 and r.json()["error"]["code"] == "feature_not_enabled"
    finally:
        change("inherit")


def test_adult_student_controls_guardian_visibility(login, owner_db):
    """V4-07.01.03: an adult student can hide their records from linked guardians; a minor cannot change it."""
    stu = login("student@college-c.example", mfa=False)
    g = login("parent@college-c.example", mfa=False)
    sid = str(owner_db.execute(text("SELECT s.id FROM student s JOIN app_user u ON u.id=s.user_id "
                                    "WHERE u.email='student@college-c.example'")).scalar())
    assert g.get(f"/api/v1/students/{sid}").status_code == 200
    try:
        assert stu.put("/api/v1/students/me/guardian-visibility", json={"policy": "none"}).json() == {"guardian_visibility": "none"}
        for url in (f"/api/v1/students/{sid}", f"{A}/attendance/students/{sid}", f"/api/v1/exams/students/{sid}/results"):
            assert g.get(url).status_code in (403, 404), url
        assert login("principal@college-c.example").get(f"/api/v1/students/{sid}").status_code == 200  # staff unaffected
        assert stu.get(f"/api/v1/students/{sid}").status_code == 200
    finally:
        stu.put("/api/v1/students/me/guardian-visibility", json={"policy": "summary"})
    assert g.get(f"/api/v1/students/{sid}").status_code == 200
    minor = login("student@school-a.example", mfa=False).put("/api/v1/students/me/guardian-visibility", json={"policy": "none"})
    assert minor.status_code == 422 and minor.json()["error"]["code"] == "not_adult"


def test_no_name_only_identity_matching(login):
    """V4-07.01.04 / A-03.01.02: same child name with different verified contacts stays two leads."""
    c = login("admissions@school-a.example")
    base = {"source": "walk_in", "contact_name": "Same Name Parent", "student_name": "Aarav Kumar",
            "consent_contact": True, "contact_verified": True}
    a = c.post("/api/v1/admissions/leads", json={**base, "contact_phone": "+91 90000 11111"}).json()
    b = c.post("/api/v1/admissions/leads", json={**base, "contact_phone": "+91 90000 22222"}).json()
    assert a["duplicate"] is False and b["duplicate"] is False and a["id"] != b["id"]


def test_exam_controller_is_distinct_from_teacher_and_cashier(login, owner_db):
    """V4-09.04.03: cashiers and teachers cannot approve or publish results; the exam controller cannot collect fees."""
    sess = str(owner_db.execute(text("SELECT e.id FROM exam_session e JOIN tenant t ON t.id=e.tenant_id "
                                     "WHERE t.slug='school-a' LIMIT 1")).scalar())
    for s in (login("cashier@school-a.example"), login("teacher@school-a.example", mfa=False)):
        assert s.post(f"/api/v1/exams/sessions/{sess}/approve").status_code == 403
        assert s.post(f"/api/v1/exams/sessions/{sess}/publish", json={}).status_code == 403
    assert login("cashier@school-a.example").post(f"/api/v1/exams/sessions/{sess}/marks", json={
        "subject_id": str(uuid.uuid4()), "entries": []}).status_code in (403, 422)
    ex = login("exams@school-a.example")
    r = ex.post("/api/v1/finance/collections", json={"student_id": str(uuid.uuid4()), "tenders": [
        {"mode": "cash", "amount_minor": 100}]}, headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 403


def test_offline_sync_cannot_confirm_payments_or_grades(login, app):
    """V4-08.03.07 / V4-25.03.04: offline replay exists only for attendance (and LMS progress); it accepts only
    attendance statuses, and no offline path exists for payments, receipts or final grades."""
    from aakshara.main import iter_routes

    paths = {getattr(r, "path", "") for r in iter_routes(app.routes)}
    offline = sorted(p for p in paths if any(w in p for w in ("/sync", "/offline")) and "grade-sync" not in p)
    assert offline and all(p.startswith(("/api/v1/academics/attendance", "/api/v1/lms")) for p in offline), offline
    t = login("teacher@school-a.example", mfa=False)
    op = {"op_id": uuid.uuid4().hex, "section_id": str(uuid.uuid4()), "on_date": "2026-07-01", "student_id": str(uuid.uuid4()),
          "status": "paid", "base_version": 0}
    assert t.post(f"{A}/attendance/sync", json={"ops": [op]}).status_code == 422
