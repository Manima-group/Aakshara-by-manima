"""W2 admissions (V4-06): feature gating, public application, T-03 last-seat concurrency, offers, conversion."""
import threading
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import text


def _ids(owner_db, slug):
    row = owner_db.execute(text("""
        SELECT t.id, y.id, c.id FROM tenant t
        JOIN academic_year y ON y.tenant_id = t.id AND y.code = '2026-27'
        JOIN campus c ON c.tenant_id = t.id AND c.code = 'MAIN' WHERE t.slug = :s"""), {"s": slug}).one()
    return row


def _grade(owner_db, tid, code):
    return owner_db.execute(text("SELECT id FROM grade WHERE tenant_id=:t AND code=:c"), {"t": tid, "c": code}).scalar()


def _section(owner_db, tid, name):
    return owner_db.execute(text("SELECT id FROM section WHERE tenant_id=:t AND name=:n"), {"t": tid, "n": name}).scalar()


def _pool(s, owner_db, capacity=1, fee=0):
    tid, yid, cid = _ids(owner_db, "school-a")
    r = s.post("/api/v1/admissions/seat-pools", json={"academic_year_id": str(yid), "campus_id": str(cid),
                                                      "grade_id": str(_grade(owner_db, tid, "C7")), "capacity": capacity,
                                                      "application_fee_minor": fee, "category": "general"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _staff_app(s, pool, name):
    r = s.post("/api/v1/admissions/applications", json={"seat_pool_id": pool, "student_first_name": name,
                                                        "student_last_name": "Synthetic", "contact_email": f"{name.lower()}@example.org",
                                                        "guardian_name": "Synthetic Guardian", "submit": True})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_school_b_admissions_feature_not_enabled(login, app):
    s = login("principal@school-b.example")
    for url in ("/api/v1/admissions/leads", "/api/v1/admissions/applications", "/api/v1/admissions/seat-pools"):
        r = s.get(url)
        assert r.status_code == 403 and r.json()["error"]["code"] == "feature_not_enabled", (url, r.text)
    c = TestClient(app)
    r = c.post("/api/v1/public/applications", json={"tenant_slug": "school-b", "seat_pool_id": str(uuid.uuid4()),
                                                    "student_first_name": "Asha", "contact_email": "a@example.org",
                                                    "consent": True, "captcha_token": "sandbox-pass"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "feature_not_enabled"


def test_public_application_draft_resume_submit_and_fee_event(login, app, owner_db):
    s = login("principal@school-a.example")
    pool = _pool(s, owner_db, capacity=5, fee=75000)
    c = TestClient(app)
    base = {"tenant_slug": "school-a", "seat_pool_id": pool, "student_first_name": "Meera", "student_last_name": "Test",
            "student_dob": "2014-02-03", "contact_email": "meera.parent@example.org", "guardian_name": "R Test",
            "consent": True, "captcha_token": "sandbox-pass"}
    bad = c.post("/api/v1/public/applications", json={**base, "captcha_token": "wrong"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "captcha_failed"
    nocon = c.post("/api/v1/public/applications", json={**base, "consent": False})
    assert nocon.status_code == 422
    r = c.post("/api/v1/public/applications", json=base)
    assert r.status_code == 201, r.text
    token = r.json()["token"]
    assert r.json()["status"] == "draft"
    st = c.get(f"/api/v1/public/applications/{token}")
    assert st.status_code == 200 and st.json()["status"] == "draft"
    r = c.post("/api/v1/public/applications", json={**base, "token": token, "student_first_name": "Meeraa", "submit": True})
    assert r.status_code == 201 and r.json()["status"] == "submitted" and "token" not in r.json()
    st = c.get(f"/api/v1/public/applications/{token}").json()
    assert st["status"] == "submitted" and st["student_first_name"] == "Meeraa" and st["updated_version"] == 2
    # submitted applications cannot be edited online
    r = c.post("/api/v1/public/applications", json={**base, "token": token})
    assert r.status_code == 409
    assert c.get("/api/v1/public/applications/not-a-real-token").status_code == 404
    app_id = owner_db.execute(text("SELECT id FROM adm_application WHERE student_first_name='Meeraa'")).scalar()
    ev = owner_db.execute(text("SELECT payload FROM outbox_event WHERE topic='admissions.fee_due' AND dedupe_key=:k"),
                          {"k": f"appfee:{app_id}"}).scalar()
    assert ev["amount_minor"] == 75000 and ev["fee_head_code"] == "APPLICATION" and ev["currency"] == "INR"
    versions = owner_db.execute(text("SELECT count(*) FROM adm_application_version WHERE application_id=:a"), {"a": app_id}).scalar()
    assert versions == 2


def test_t03_concurrent_last_seat_exactly_one_succeeds(login, owner_db):
    p = login("principal@school-a.example")
    pool = _pool(p, owner_db, capacity=1)
    a1, a2 = _staff_app(p, pool, "Ravi"), _staff_app(p, pool, "Sita")
    s1, s2 = login("principal@school-a.example"), login("owner@school-a.example")
    barrier = threading.Barrier(2)
    results = {}

    def go(sess, aid):
        barrier.wait()
        results[aid] = sess.post(f"/api/v1/admissions/applications/{aid}/reserve")

    ts = [threading.Thread(target=go, args=(s1, a1)), threading.Thread(target=go, args=(s2, a2))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    codes = sorted(r.status_code for r in results.values())
    assert codes == [200, 409], {k: v.text for k, v in results.items()}
    loser = next(r for r in results.values() if r.status_code == 409)
    assert loser.json()["error"]["code"] == "seats_exhausted"
    row = owner_db.execute(text("SELECT capacity, reserved, filled FROM adm_seat_pool WHERE id=:p"), {"p": pool}).one()
    assert tuple(row) == (1, 1, 0)


def test_offer_approval_decline_release_and_idempotent_conversion(login, owner_db):
    p = login("principal@school-a.example")
    o = login("owner@school-a.example")
    pool = _pool(p, owner_db, capacity=1)
    a1, a2 = _staff_app(p, pool, "Kiran"), _staff_app(p, pool, "Lata")
    assert p.post(f"/api/v1/admissions/applications/{a1}/reserve").status_code == 200
    assert p.post(f"/api/v1/admissions/applications/{a2}/reserve").json()["error"]["code"] == "seats_exhausted"
    off = p.post(f"/api/v1/admissions/applications/{a1}/offers").json()["id"]
    r = p.post(f"/api/v1/admissions/offers/{off}/approve")
    assert r.status_code == 403 and r.json()["error"]["code"] == "self_approval_forbidden"
    assert o.post(f"/api/v1/admissions/offers/{off}/approve").json()["status"] == "issued"
    # applicant declines -> seat released back to the pool
    assert p.post(f"/api/v1/admissions/offers/{off}/respond", json={"accept": False, "reason": "chose another school"}).json()["status"] == "declined"
    row = owner_db.execute(text("SELECT reserved, filled FROM adm_seat_pool WHERE id=:p"), {"p": pool}).one()
    assert tuple(row) == (0, 0)
    # second applicant now gets the seat, accepts, converts (twice -> same student)
    assert p.post(f"/api/v1/admissions/applications/{a2}/reserve").status_code == 200
    off2 = p.post(f"/api/v1/admissions/applications/{a2}/offers").json()["id"]
    assert o.post(f"/api/v1/admissions/offers/{off2}/approve").status_code == 200
    assert p.post(f"/api/v1/admissions/offers/{off2}/respond", json={"accept": True}).json()["status"] == "accepted"
    tid, _, _ = _ids(owner_db, "school-a")
    sec = str(_section(owner_db, tid, "Class 7-B"))
    wrong = str(_section(owner_db, tid, "Class 8-B"))
    r = p.post(f"/api/v1/admissions/applications/{a2}/convert", json={"section_id": wrong, "admission_no": "SVA-2026-9001"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "section_mismatch"
    r1 = p.post(f"/api/v1/admissions/applications/{a2}/convert", json={"section_id": sec, "admission_no": "SVA-2026-9001"})
    r2 = p.post(f"/api/v1/admissions/applications/{a2}/convert", json={"section_id": sec, "admission_no": "SVA-2026-9002"})
    assert r1.status_code == 200 and r1.json()["created"] is True, r1.text
    assert r2.json() == {"student_id": r1.json()["student_id"], "created": False}
    n = owner_db.execute(text("SELECT count(*) FROM student WHERE source_application_id=:a"), {"a": a2}).scalar()
    assert n == 1
    row = owner_db.execute(text("SELECT reserved, filled FROM adm_seat_pool WHERE id=:p"), {"p": pool}).one()
    assert tuple(row) == (0, 1)
    # V4-06.02.07: the original application and its versions are preserved and linked, not replaced
    kept = owner_db.execute(text("SELECT status, student_id, student_first_name FROM adm_application WHERE id=:a"), {"a": a2}).one()
    assert kept.status == "enrolled" and str(kept.student_id) == r1.json()["student_id"] and kept.student_first_name
    assert owner_db.execute(text("SELECT count(*) FROM adm_application_version WHERE application_id=:a"), {"a": a2}).scalar() >= 1
    ev = owner_db.execute(text("SELECT detail FROM student_event WHERE student_id=:s AND kind='admitted'"),
                          {"s": r1.json()["student_id"]}).scalar()
    assert ev["application_id"] == str(a2)
    # unconverted application without accepted offer cannot convert
    r = p.post(f"/api/v1/admissions/applications/{a1}/convert", json={"section_id": sec, "admission_no": "SVA-2026-9003"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "offer_not_accepted"


def test_counsellor_cannot_approve_offers_and_leads_dedupe(login):
    c = login("admissions@school-a.example")
    body = {"source": "walk_in", "contact_name": "Dup Parent", "contact_phone": "+91 98765 43210",
            "student_name": "Dup Child", "consent_contact": True, "contact_verified": True}
    r1 = c.post("/api/v1/admissions/leads", json=body)
    r2 = c.post("/api/v1/admissions/leads", json=body)
    assert r1.status_code == 201 and r1.json()["duplicate"] is False, r1.text
    assert r2.json() == {"id": r1.json()["id"], "duplicate": True}
    # unverified contacts are never merged automatically
    r3 = c.post("/api/v1/admissions/leads", json={**body, "contact_verified": False})
    assert r3.json()["duplicate"] is False and r3.json()["id"] != r1.json()["id"]
    assert c.post(f"/api/v1/admissions/offers/{uuid.uuid4()}/approve").status_code == 403
