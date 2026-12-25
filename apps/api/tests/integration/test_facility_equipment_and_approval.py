"""Facilities (V4-17.01.01): a room is booked with the shared equipment it needs, all together or not at all; confirmed
bookings never overlap; a resource that needs approval is held until a different administrator confirms it, and the
approval re-checks clashes. Synthetic data only."""
from __future__ import annotations

from .w4_support import add_member, set_features

F = "/api/v1/campus/facilities"


def _slot(day, h1, h2):
    return {"starts_at": f"2027-02-{day:02d}T{h1:02d}:00:00+05:30", "ends_at": f"2027-02-{day:02d}T{h2:02d}:00:00+05:30"}


def test_room_and_equipment_book_together_or_not_at_all(login):
    set_features(login, "college-c", {"campus.facilities": "on"})
    o = login("owner@college-c.example")
    t1, t2 = login("teacher@college-c.example"), login("teacher2@college-c.example", mfa=False)
    room = o.post(f"{F}/resources", json={"name": "Room E-101", "kind": "classroom", "capacity": 40}).json()["id"]
    room2 = o.post(f"{F}/resources", json={"name": "Room E-102", "kind": "classroom", "capacity": 40}).json()["id"]
    proj = o.post(f"{F}/resources", json={"name": "Projector P-7", "kind": "equipment"}).json()["id"]

    a = t1.post(f"{F}/bookings", json={"resource_id": room, "purpose": "Lecture", "with_resource_ids": [proj], **_slot(3, 10, 11)})
    assert a.status_code == 201 and a.json()["status"] == "confirmed" and len(a.json()["items"]) == 2, a.text
    # the projector is taken: another room asking for it at the same time gets nothing, not even the room
    b = t2.post(f"{F}/bookings", json={"resource_id": room2, "purpose": "Seminar", "with_resource_ids": [proj], **_slot(3, 10, 12)})
    assert b.status_code == 409 and b.json()["error"]["code"] == "booking_overlap"
    day = {x["resource_id"] for x in t2.get(f"{F}/bookings", params={"on_date": "2027-02-03"}).json()}
    assert room2 not in day and {room, proj} <= day
    # a room cannot be added as "equipment"
    bad = t2.post(f"{F}/bookings", json={"resource_id": room2, "purpose": "Seminar", "with_resource_ids": [room], **_slot(4, 9, 10)})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "not_equipment"
    # cancelling releases the room and its equipment together
    c = t1.post(f"{F}/bookings/{a.json()['id']}/cancel").json()
    assert c["released"] == 2
    again = t2.post(f"{F}/bookings", json={"resource_id": room2, "purpose": "Seminar", "with_resource_ids": [proj], **_slot(3, 10, 12)})
    assert again.status_code == 201, again.text


def test_resource_needing_approval_is_held_for_a_second_person(login, owner_db):
    set_features(login, "college-c", {"campus.facilities": "on"})
    add_member(owner_db, "college-c", "campusadmin@college-c.example", "campus_admin", mfa=True)
    o = login("owner@college-c.example")
    admin2 = login("campusadmin@college-c.example")
    t1, t2 = login("teacher@college-c.example"), login("teacher2@college-c.example", mfa=False)
    hall = o.post(f"{F}/resources", json={"name": "Main Auditorium A", "kind": "auditorium", "capacity": 300,
                                          "requires_approval": True}).json()["id"]
    assert next(r for r in t1.get(f"{F}/resources").json() if r["id"] == hall)["requires_approval"] is True
    r1 = t1.post(f"{F}/bookings", json={"resource_id": hall, "purpose": "Annual day rehearsal", **_slot(5, 14, 16)}).json()
    r2 = t2.post(f"{F}/bookings", json={"resource_id": hall, "purpose": "Quiz finals", **_slot(5, 15, 17)}).json()
    assert r1["status"] == r2["status"] == "requested"  # requests may overlap; only confirmed bookings may not
    assert t1.post(f"{F}/bookings/{r1['id']}/decision", json={"decision": "approve"}).status_code == 403  # not an admin
    reqs = {x["id"] for x in o.get(f"{F}/bookings/requests").json()}
    assert {r1["id"], r2["id"]} <= reqs
    assert o.post(f"{F}/bookings/{r1['id']}/decision", json={"decision": "approve"}).json()["status"] == "confirmed"
    clash = o.post(f"{F}/bookings/{r2['id']}/decision", json={"decision": "approve"})
    assert clash.status_code == 409 and clash.json()["error"]["code"] == "booking_overlap"
    assert o.post(f"{F}/bookings/{r2['id']}/decision", json={"decision": "reject"}).json()["status"] == "rejected"
    # an administrator's own request: confirmed straight away (they hold the approval right) but never self-approved
    mine = admin2.post(f"{F}/bookings", json={"resource_id": hall, "purpose": "Staff meeting", **_slot(6, 9, 10)}).json()
    assert mine["status"] == "confirmed"
    over = t2.post(f"{F}/bookings", json={"resource_id": hall, "purpose": "Too many", "attendees": 301, **_slot(7, 9, 10)})
    assert over.status_code == 422 and over.json()["error"]["code"] == "capacity_exceeded"
