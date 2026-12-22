"""Gate screen: minimal student lookup for pickup, today's passes, check-in by token, log with names."""
from datetime import UTC, datetime, timedelta

from aakshara.core.clock import institution_today

from .w4_support import set_features

G = "/api/v1/campus/gate"


def test_gate_desk_flow(login):
    set_features(login, "school-a", {"campus.gate": "on", "campus.visitors": "on"})
    o = login("owner@school-a.example")
    now = datetime.now(UTC)
    vp = o.post(f"{G}/visitor-passes", json={"visitor_name": "Ravi Vendor", "purpose": "Stationery delivery", "host_name": "Office",
                                             "valid_from": (now - timedelta(minutes=5)).isoformat(),
                                             "valid_to": (now + timedelta(hours=2)).isoformat()}).json()
    assert any(p["id"] == vp["id"] and p["status"] == "approved" for p in o.get(f"{G}/visitor-passes").json())
    g = login("gate@school-a.example")
    assert g.post(f"{G}/visitor-passes/check-in", json={"token": vp["qr_token"]}).json()["allowed"] is True
    assert any(v["id"] == vp["id"] for v in g.get(f"{G}/visitors/on-campus").json())
    found = g.get(f"{G}/students", params={"q": "a"})
    assert found.status_code == 422  # at least two characters
    found = g.get(f"{G}/students", params={"q": "SVA"}).json()
    assert found and set(found[0]) == {"id", "name", "admission_no"}
    assert g.get(f"{G}/visitor-passes").status_code == 403
    log = o.get(f"{G}/log").json()
    assert any(x["subject"] == "Ravi Vendor" and x["kind"] == "visitor_in" for x in log)


def test_clinic_day_book_is_clinic_only(login, owner_db):

    from .w4_support import children_of
    set_features(login, "school-a", {"student.health": "on"})
    child = children_of(owner_db, "school-a", "parent@school-a.example")[0]
    c = login("clinic@school-a.example")
    assert c.post("/api/v1/campus/clinic/visits", json={"student_id": child, "complaint": "Headache",
                                                        "follow_up_on": institution_today().isoformat()}).status_code == 201
    book = c.get("/api/v1/campus/clinic/visits").json()
    assert any(v["student_id"] == child and v["student"] and v["complaint"] == "Headache" for v in book["visits"])
    assert any(v["student_id"] == child for v in book["follow_ups"])
    for email in ("owner@school-a.example", "principal@school-a.example", "teacher@school-a.example"):
        assert login(email).get("/api/v1/campus/clinic/visits").status_code == 403
