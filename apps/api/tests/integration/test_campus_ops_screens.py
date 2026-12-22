"""Inventory & procurement, Facilities & maintenance, Events & sports screens: list endpoints and the flows they drive."""
from datetime import UTC, datetime, timedelta

from aakshara.core.clock import institution_today

from .w4_support import add_member, set_features, students

CP = "/api/v1/campus"


def test_store_procurement_lists_and_second_person(login, owner_db):
    set_features(login, "school-a", {"campus.inventory": "on", "campus.procurement": "on"})
    add_member(owner_db, "school-a", "store@school-a.example", "store_manager")
    o, sm = login("owner@school-a.example"), login("store@school-a.example")
    code = f"PEN-{datetime.now(UTC).strftime('%H%M%S%f')}"
    item = o.post(f"{CP}/inventory/items", json={"code": code, "name": "Blue pens (box)", "category": "stationery",
                                                 "price_minor": 5000, "reorder_level": 5}).json()
    assert sm.post(f"{CP}/inventory/items/{item['id']}/movements", json={"qty": 3, "kind": "receipt", "reason": "Opening"}).status_code == 201
    mv = sm.get(f"{CP}/inventory/items/{item['id']}/movements").json()
    assert mv[0]["qty"] == 3 and mv[0]["kind"] == "receipt"

    pr = sm.post(f"{CP}/procurement/requests", json={"title": "Pens for term 2", "lines": [
        {"item_id": item["id"], "qty": 10, "est_unit_minor": 4500}]}).json()
    row = next(p for p in sm.get(f"{CP}/procurement/requests").json() if p["id"] == pr["id"])
    assert row["requested_by_me"] and not row["can_approve"] and row["lines"][0]["name"] == "Blue pens (box)"
    assert next(p for p in o.get(f"{CP}/procurement/requests").json() if p["id"] == pr["id"])["can_approve"]
    assert o.post(f"{CP}/procurement/requests/{pr['id']}/approve").json()["status"] == "approved"
    v = o.post(f"{CP}/procurement/vendors", json={"name": "Sri Stationers (synthetic)"}).json()
    assert any(x["id"] == v["id"] for x in sm.get(f"{CP}/procurement/vendors").json())
    q = sm.post(f"{CP}/procurement/requests/{pr['id']}/quotations", json={"vendor_id": v["id"], "lines": [
        {"item_id": item["id"], "qty": 10, "unit_minor": 4400}]}).json()
    row = next(p for p in o.get(f"{CP}/procurement/requests").json() if p["id"] == pr["id"])
    assert row["quotations"][0]["vendor"] == "Sri Stationers (synthetic)"
    po = o.post(f"{CP}/procurement/requests/{pr['id']}/order", json={"quotation_id": q["id"]}).json()
    sm.post(f"{CP}/procurement/orders/{po['id']}/receipts", json={"lines": [{"item_id": item["id"], "qty": 10}]})
    order = next(x for x in sm.get(f"{CP}/procurement/orders").json() if x["id"] == po["id"])
    assert order["vendor"] == "Sri Stationers (synthetic)" and order["lines"][0]["received"] == 10

    pr2 = sm.post(f"{CP}/procurement/requests", json={"title": "Too many pens", "lines": [
        {"item_id": item["id"], "qty": 999, "est_unit_minor": 4500}]}).json()
    assert sm.post(f"{CP}/procurement/requests/{pr2['id']}/reject", json={"reason": "Not needed"}).status_code == 403
    assert o.post(f"{CP}/procurement/requests/{pr2['id']}/reject", json={"reason": "Not needed"}).json()["status"] == "rejected"


def test_facility_day_and_maintenance_assignee(login):
    set_features(login, "school-a", {"campus.facilities": "on", "campus.maintenance": "on"})
    o, t = login("owner@school-a.example"), login("teacher@school-a.example")
    rid = o.post(f"{CP}/facilities/resources", json={"name": f"Hall {datetime.now(UTC).microsecond}", "kind": "auditorium",
                                                    "capacity": 200}).json()["id"]
    day = institution_today() + timedelta(days=3)
    start = datetime.combine(day, datetime.min.time(), tzinfo=UTC) + timedelta(hours=5)
    b = t.post(f"{CP}/facilities/bookings", json={"resource_id": rid, "starts_at": start.isoformat(),
                                                  "ends_at": (start + timedelta(hours=1)).isoformat(), "purpose": "Debate practice"}).json()
    seen = next(x for x in o.get(f"{CP}/facilities/bookings", params={"on_date": day.isoformat()}).json() if x["id"] == b["id"])
    assert seen["booked_by"] and seen["can_cancel"] and not seen["mine"] and seen["purpose"] == "Debate practice"
    assert next(x for x in t.get(f"{CP}/facilities/bookings", params={"on_date": day.isoformat()}).json() if x["id"] == b["id"])["mine"]

    tk = t.post(f"{CP}/maintenance/tickets", json={"title": "Fan not working", "location": "Room 6A"}).json()
    people = o.get(f"{CP}/maintenance/assignees").json()
    assert t.get(f"{CP}/maintenance/assignees").status_code == 403
    t2 = next(p for p in people if "Faculty" in p["name"])
    o.post(f"{CP}/maintenance/tickets/{tk['id']}", json={"status": "assigned", "assigned_to": t2["user_id"]})
    row = next(x for x in o.get(f"{CP}/maintenance/tickets").json() if x["id"] == tk["id"])
    assert row["raised_by"] and row["assignee"] == t2["name"] and row["location"] == "Room 6A"
    assert t.post(f"{CP}/maintenance/tickets/{tk['id']}", json={"status": "closed"}).status_code in (403, 404)


def test_event_registrations_and_club_members(login, owner_db):
    set_features(login, "school-a", {"campus.events": "on", "campus.sports": "on"})
    o = login("owner@school-a.example")
    ev = o.post(f"{CP}/events", json={"title": "Science fair", "starts_at": (datetime.now(UTC) + timedelta(days=9)).isoformat(),
                                      "capacity": 30}).json()
    kid = students(owner_db, "school-a", 1)[0]
    assert o.post(f"{CP}/events/{ev['id']}/registrations", json={"student_id": kid}).status_code == 201
    row = next(e for e in o.get(f"{CP}/events").json() if e["id"] == ev["id"])
    assert row["registered"] == 1 and row["capacity"] == 30 and row["seats_left"] == 29
    regs = o.get(f"{CP}/events/{ev['id']}/registrations").json()
    assert regs[0]["student_id"] == kid and regs[0]["student"] and regs[0]["status"] == "registered"
    club = o.post(f"{CP}/clubs", json={"kind": "club", "name": f"Robotics {datetime.now(UTC).microsecond}"}).json()
    o.post(f"{CP}/clubs/{club['id']}/members", json={"student_id": kid})
    assert o.get(f"{CP}/clubs/{club['id']}/members").json()[0]["student_id"] == kid
