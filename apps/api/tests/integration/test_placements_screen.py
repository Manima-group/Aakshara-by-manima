"""Placements screen: drive list with employer names and counts, student eligibility/stage, close a drive, my placements."""
from .w4_support import set_features

C = "/api/v1/career"


def test_placement_officer_and_student_views(login):
    set_features(login, "college-c", {"career.placements": "on"})
    po = login("placements@college-c.example")
    emp = po.post(f"{C}/employers", json={"name": "Pennar Analytics (synthetic)", "sector": "Analytics"}).json()
    did = po.post(f"{C}/drives", json={"employer_id": emp["id"], "role_title": "Data Analyst Trainee", "ctc_minor": 50_000_000}).json()["id"]
    row = next(d for d in po.get(f"{C}/drives").json() if d["id"] == did)
    assert row["employer"] == "Pennar Analytics (synthetic)" and row["applicants"] == 0 and "eligible" not in row

    st = login("student@college-c.example")
    me = st.get(f"{C}/me").json()
    if not me["consent"]["active"]:
        assert st.post(f"{C}/profile-consent", json={"headline": "Final-year CS"}).status_code == 201
    assert st.get(f"{C}/me").json()["consent"]["active"] is True
    mine = next(d for d in st.get(f"{C}/drives").json() if d["id"] == did)
    assert mine["eligible"] is True and mine["my_stage"] is None and "applicants" not in mine
    assert st.post(f"{C}/drives/{did}/apply").status_code == 201
    assert next(d for d in st.get(f"{C}/drives").json() if d["id"] == did)["my_stage"] == "applied"

    apps = po.get(f"{C}/drives/{did}/applicants").json()
    assert len(apps) == 1 and apps[0]["offer"] is None
    po.post(f"{C}/applications/{apps[0]['application_id']}/offer", json={"ctc_minor": 50_000_000})
    assert po.get(f"{C}/drives/{did}/applicants").json()[0]["offer"]["status"] == "offered"
    app = next(a for a in st.get(f"{C}/me").json()["applications"] if a["drive_id"] == did)
    assert app["employer"] == "Pennar Analytics (synthetic)" and app["offer"]["status"] == "offered"
    assert st.post(f"{C}/offers/{app['offer']['id']}/decision", json={"accept": True}).json()["status"] == "accepted"

    assert po.post(f"{C}/drives/{did}/status", json={"status": "closed"}).json()["status"] == "closed"
    assert st.post(f"{C}/drives/{did}/status", json={"status": "open"}).status_code == 403
    assert po.get(f"{C}/me").status_code == 403
    assert st.post(f"{C}/profile-consent/revoke").json()["revoked"] is True  # leave the shared student as other tests expect
