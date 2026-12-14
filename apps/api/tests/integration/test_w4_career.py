"""V4-18 Career: consent-based, revocable profile sharing; no duplicate application/offer; research restriction."""


def test_consent_apply_revoke_and_single_offer(login):
    po = login("placements@college-c.example")
    drive = next(d for d in po.get("/api/v1/career/drives").json() if d["role_title"] == "Graduate Engineer Trainee")
    st = login("student@college-c.example", mfa=False)
    r = st.post(f"/api/v1/career/drives/{drive['id']}/apply")
    assert r.status_code == 422 and r.json()["error"]["code"] == "consent_required"
    assert st.post("/api/v1/career/profile-consent", json={"headline": "CS student (synthetic)"}).status_code == 201
    app = st.post(f"/api/v1/career/drives/{drive['id']}/apply")
    assert app.status_code == 201
    assert st.post(f"/api/v1/career/drives/{drive['id']}/apply").status_code == 409
    rows = po.get(f"/api/v1/career/drives/{drive['id']}/applicants").json()
    assert rows[0]["headline"] == "CS student (synthetic)"
    assert st.post("/api/v1/career/profile-consent/revoke").json()["revoked"] is True
    rows = po.get(f"/api/v1/career/drives/{drive['id']}/applicants").json()
    assert rows[0]["profile"] == "withdrawn_consent" and "name" not in rows[0]
    o1 = po.post(f"/api/v1/career/applications/{app.json()['id']}/offer", json={"ctc_minor": 45_000_000}).json()
    o2 = po.post(f"/api/v1/career/applications/{app.json()['id']}/offer", json={"ctc_minor": 45_000_000}).json()
    assert o1["duplicate"] is False and o2["duplicate"] is True and o1["id"] == o2["id"]
    assert st.post(f"/api/v1/career/offers/{o1['id']}/decision", json={"accept": True}).json()["status"] == "accepted"
    assert st.post(f"/api/v1/career/offers/{o1['id']}/decision", json={"accept": True}).status_code == 409
    rep = po.get("/api/v1/career/reports/placements").json()
    assert rep["students_placed"] == 1
    # school edition has no placements
    s = login("principal@school-a.example")
    assert s.get("/api/v1/career/drives").status_code == 403


def test_research_restricted_and_no_self_ethics_approval(login, owner_db):
    from .w4_support import add_member

    add_member(owner_db, "college-c", "research@college-c.example", "research_coordinator")
    o = login("owner@college-c.example")
    rid = o.post("/api/v1/career/research", json={"title": "Synthetic soil study", "ethics_required": True}).json()["id"]
    r = o.post(f"/api/v1/career/research/{rid}/ethics", json={"approve": True, "reason": "self"})
    assert r.status_code == 403
    rc = login("research@college-c.example", mfa=False)
    assert rc.post(f"/api/v1/career/research/{rid}/ethics", json={"approve": True, "reason": "Committee minute 4"}).json()[
        "ethics_status"] == "approved"
    hod = login("hod@college-c.example")
    assert all(x["id"] != rid for x in hod.get("/api/v1/career/research").json())
    assert hod.get(f"/api/v1/career/research/{rid}").status_code == 404
    ev = rc.get("/api/v1/career/accreditation/evidence")
    assert ev.status_code == 200 and "does not compute" in ev.json()["notice"]
