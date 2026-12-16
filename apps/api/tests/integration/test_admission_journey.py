"""Admission enquiry -> application -> review -> seat -> offer (second approver) -> acceptance -> enrolment with fee
assessment -> guardian activation -> guardian sees the child and the fees. One journey, real roles, no shortcuts."""
from fastapi.testclient import TestClient

from tests.conftest import Session


def test_admission_to_enrolled_student_with_guardian_activation(login, app):
    owner = login("owner@school-a.example")
    principal = login("principal@school-a.example")
    pool = next(p for p in owner.get("/api/v1/admissions/seat-pools").json() if p["available"] > 0)

    lead = owner.post("/api/v1/admissions/leads", json={"source": "walk_in", "contact_name": "Lakshmi Rao",
                                                         "contact_email": "lakshmi.rao@journey.example", "student_name": "Arjun Rao",
                                                         "consent_contact": True}).json()
    a = owner.post("/api/v1/admissions/applications", json={
        "seat_pool_id": pool["id"], "lead_id": lead["id"], "student_first_name": "Arjun", "student_last_name": "Rao",
        "student_dob": "2014-05-02", "contact_email": "lakshmi.rao@journey.example", "guardian_name": "Lakshmi Rao"})
    assert a.status_code == 201, a.text
    app_id = a.json()["id"]
    d = owner.get(f"/api/v1/admissions/applications/{app_id}").json()
    assert d["student_dob"] == "2014-05-02" and d["status"] == "submitted" and d["seat_pool"]["id"] == pool["id"] and d["reservation"] is None

    r = owner.post(f"/api/v1/admissions/applications/{app_id}/review",
                   json={"decision": "shortlisted", "reason": "Documents verified", "version": d["version"]})
    assert r.status_code == 200, r.text
    assert owner.post(f"/api/v1/admissions/applications/{app_id}/reserve").status_code == 200
    offer = owner.post(f"/api/v1/admissions/applications/{app_id}/offers").json()
    # maker-checker: the person who made the offer cannot approve it
    assert owner.post(f"/api/v1/admissions/offers/{offer['id']}/approve").status_code == 403
    assert principal.post(f"/api/v1/admissions/offers/{offer['id']}/approve").json()["status"] == "issued"
    assert owner.post(f"/api/v1/admissions/offers/{offer['id']}/respond", json={"accept": True}).json()["status"] == "accepted"

    d = owner.get(f"/api/v1/admissions/applications/{app_id}").json()
    sp = d["seat_pool"]
    section = next(s for s in owner.get(f"/api/v1/academics/sections?academic_year_id={sp['academic_year_id']}").json()
                   if s["campus_id"] == sp["campus_id"] and s["grade_id"] == sp["grade_id"])
    fee_version = next(v for t in owner.get("/api/v1/finance/fee-templates").json() for v in t["versions"] if v["status"] == "published")
    conv = owner.post(f"/api/v1/admissions/applications/{app_id}/convert",
                      json={"section_id": section["id"], "admission_no": "SVA-J-0001", "fee_template_version_id": fee_version["id"]})
    assert conv.status_code == 200, conv.text
    sid = conv.json()["student_id"]
    assert conv.json()["fees"]["created"] == 1
    assert owner.get(f"/api/v1/admissions/applications/{app_id}").json()["status"] == "enrolled"
    assert owner.get(f"/api/v1/finance/students/{sid}/balance").json()["due_minor"] > 0
    assert owner.get(f"/api/v1/students/{sid}").json()["date_of_birth"] == "2014-05-02"

    gl = owner.get(f"/api/v1/students/{sid}/guardians").json()
    assert len(gl) == 1 and gl[0]["verified"] is False and gl[0]["account"] == "none"
    inv = owner.post(f"/api/v1/students/{sid}/guardians/{gl[0]['id']}/invite")
    assert inv.status_code == 200, inv.text
    url = inv.json()["activation_url"]
    assert owner.get(f"/api/v1/students/{sid}/guardians").json()[0]["account"] == "invited"

    token = url.split("token=")[1]
    c = TestClient(app)
    bad = c.post("/api/v1/auth/activate", json={"tenant_slug": "school-a", "token": "nope", "new_password": "Guardian@2026x"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "activation_invalid"
    ok = c.post("/api/v1/auth/activate", json={"tenant_slug": "school-a", "token": token, "new_password": "Guardian@2026x"})
    assert ok.status_code == 200 and ok.json()["links_verified"] == 1, ok.text
    again = c.post("/api/v1/auth/activate", json={"tenant_slug": "school-a", "token": token, "new_password": "Guardian@2026x"})
    assert again.status_code == 422  # one-time link

    gl = owner.get(f"/api/v1/students/{sid}/guardians").json()
    assert gl[0]["verified"] is True and gl[0]["account"] == "active"
    g = TestClient(app)
    lr = g.post("/api/v1/auth/login", json={"email": "lakshmi.rao@journey.example", "password": "Guardian@2026x",
                                             "portal": "institution", "tenant_slug": "school-a"})
    assert lr.status_code == 200, lr.text
    gs = Session(g, lr.json()["csrf_token"])
    mine = gs.get("/api/v1/students/mine").json()
    assert any(x["id"] == sid for x in (mine["items"] if isinstance(mine, dict) else mine))
    assert gs.get("/api/v1/finance/guardian/fee-summary").status_code == 200
