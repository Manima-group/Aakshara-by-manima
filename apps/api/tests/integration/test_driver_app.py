"""Driver app (gap build 2026-12-24): a driver login sees only the routes it drives, records boarding for its own
riders (idempotent by event reference) and cannot act on another route or read rider contact details."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from aakshara.core.clock import institution_today

T = "/api/v1/campus/transport"


def test_driver_sees_only_own_route_and_records_boarding(login, owner_db):
    d = login("driver@school-a.example")
    mine = d.get(f"{T}/my-trips")
    assert mine.status_code == 200, mine.text
    routes = mine.json()["routes"]
    assert [r["code"] for r in routes] == ["R1"]
    r1 = routes[0]
    assert r1["riders"] and all(set(x) == {"student_id", "name", "stop", "sequence", "last"} for x in r1["riders"])

    trip = d.post(f"{T}/trips", json={"route_id": r1["route_id"], "day": institution_today().isoformat(), "direction": "pickup"})
    if trip.status_code == 409:  # already started today in an earlier test
        trip_id = next(t["id"] for t in d.get(f"{T}/trips", params={"day": institution_today().isoformat()}).json()
                       if t["route_id"] == r1["route_id"] and t["direction"] == "pickup")
    else:
        assert trip.status_code == 201, trip.text
        trip_id = trip.json()["id"]
    rider = r1["riders"][0]["student_id"]
    ref = f"drv-{uuid.uuid4().hex[:10]}"
    ev = {"student_id": rider, "kind": "board", "event_ref": ref, "occurred_at": datetime.now(UTC).isoformat()}
    assert d.post(f"{T}/trips/{trip_id}/boarding", json=ev).json()["duplicate"] is False
    assert d.post(f"{T}/trips/{trip_id}/boarding", json=ev).json()["duplicate"] is True  # offline retry is safe
    after = d.get(f"{T}/my-trips").json()["routes"][0]
    assert after["trips"]["pickup"]["status"] == "running"
    assert next(x for x in after["riders"] if x["student_id"] == rider)["last"]["pickup"] == "board"

    # another route in the same school is invisible to the driver
    o = login("owner@school-a.example")
    campus = next(c["id"] for c in o.get("/api/v1/institution/campuses").json())
    other = o.post(f"{T}/routes", json={"campus_id": campus, "code": f"R{uuid.uuid4().hex[:3]}", "name": "Other route",
                                        "stops": [{"name": "Gate", "sequence": 1}]})
    assert other.status_code == 201, other.text
    oid = other.json()["id"]
    assert d.post(f"{T}/trips", json={"route_id": oid, "day": institution_today().isoformat(), "direction": "drop"}).status_code == 404
    assert d.get(f"{T}/routes/{oid}/riders").status_code == 404
    assert {r["id"] for r in d.get(f"{T}/routes").json()} == {r1["route_id"]}
    # drivers are not staff-wide: no student records outside their riders, no fee data
    assert d.get("/api/v1/finance/dues").status_code == 403
    # a non-driver cannot use the driver view
    assert o.get(f"{T}/my-trips").status_code == 404


def test_driver_link_requires_driver_role(login, owner_db):
    o = login("owner@school-a.example")
    teacher = owner_db.execute(__import__("sqlalchemy").text(
        "SELECT id FROM app_user WHERE email='teacher@school-a.example'")).scalar()
    r = o.post(f"{T}/drivers", json={"full_name": "Wrong link", "user_id": str(teacher)})
    assert r.status_code == 422 and r.json()["error"]["code"] == "driver_role_required"
