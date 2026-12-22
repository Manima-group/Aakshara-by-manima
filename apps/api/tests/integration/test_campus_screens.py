"""Library desk and hostel screens as the web uses them: lists with names, copies, returns."""
from aakshara.core.clock import institution_today

from .w4_support import students

L = "/api/v1/campus/library"


def test_library_desk_lists_loans_with_names_and_returns(login, owner_db):
    lib = login("library@college-c.example")
    s = students(owner_db, "college-c", 8)[-1]
    book = next(b for b in lib.get(f"{L}/books").json() if b["available"] > 0)
    copies = lib.get(f"{L}/books/{book['id']}/copies").json()["copies"]
    code = next(c["barcode"] for c in copies if c["status"] == "available")
    r = lib.post(f"{L}/loans", json={"barcode": code, "borrower_type": "student", "borrower_id": s})
    assert r.status_code == 201, r.text
    mine = lib.get(f"{L}/loans", params={"borrower_id": s}).json()
    row = next(x for x in mine if x["barcode"] == code)
    assert row["borrower"] and row["borrower_ref"] and row["title"] == book["title"] and row["late_days"] == 0
    assert lib.post(f"{L}/loans/{row['id']}/return", json={}).status_code == 200
    assert code not in {x["barcode"] for x in lib.get(f"{L}/loans", params={"borrower_id": s}).json()}
    assert code in {x["barcode"] for x in lib.get(f"{L}/loans", params={"status": "returned"}).json()}
    assert login("student@college-c.example", mfa=False).get(f"{L}/loans").status_code == 403


H = "/api/v1/campus/hostel"


def test_hostel_rooms_night_roll_and_leave(login, owner_db):
    w = login("hostel@college-c.example")
    beds = w.get(f"{H}/occupancy").json()
    free = next(b for b in beds if b["status"] == "available" and b["gender_policy"] == "any")
    s = students(owner_db, "college-c", 12)[-3]
    r = w.post(f"{H}/allocations", json={"bed_id": free["bed_id"], "student_id": s, "start_date": "2026-12-01"})
    assert r.status_code == 201, r.text
    bed = next(b for b in w.get(f"{H}/occupancy").json() if b["bed_id"] == free["bed_id"])
    assert bed["student_id"] == s and bed["student"] and bed["allocation_id"]
    roll = w.get(f"{H}/night-attendance", params={"day": "2026-12-02"}).json()
    me = next(x for x in roll["residents"] if x["student_id"] == s)
    assert me["status"] is None and me["room"].startswith(free["building"])
    assert w.post(f"{H}/night-attendance", json={"day": "2026-12-02", "entries": [{"student_id": s, "status": "present"}]}).status_code == 200
    roll = w.get(f"{H}/night-attendance", params={"day": "2026-12-02"}).json()
    assert roll["taken"] and next(x for x in roll["residents"] if x["student_id"] == s)["status"] == "present"
    lv = w.post(f"{H}/leaves", json={"student_id": s, "from_date": "2026-12-20", "to_date": "2026-12-22", "reason": "Home visit"}).json()
    row = next(x for x in w.get(f"{H}/leaves").json() if x["id"] == lv["id"])
    assert row["requested_by_me"] and row["student"]
    assert w.post(f"{H}/allocations/{bed['allocation_id']}/checkout", json={}).status_code == 200


T = "/api/v1/campus/transport"


def test_transport_riders_and_trip_board(login, owner_db):
    tm = login("transport@school-a.example")
    camp = owner_db.execute(__import__("sqlalchemy").text(
        "SELECT c.id FROM campus c JOIN tenant t ON t.id=c.tenant_id WHERE t.slug='school-a' ORDER BY c.code LIMIT 1")).scalar()
    v = tm.post(f"{T}/vehicles", json={"registration_no": "AP39SCRN01", "capacity": 10}).json()
    route = tm.post(f"{T}/routes", json={"campus_id": str(camp), "code": "SCR", "name": "Screen route", "vehicle_id": v["id"],
                                         "stops": [{"name": "Gate", "sequence": 2}, {"name": "Market", "sequence": 1, "pickup_time": "07:05"}]}).json()
    assert route["vehicle"] == "AP39SCRN01"
    market = next(s["id"] for s in route["stops"] if s["name"] == "Market")
    busy = {str(x) for x in owner_db.execute(__import__("sqlalchemy").text(
        "SELECT student_id FROM transport_allocation WHERE active")).scalars()}
    s = next(x for x in students(owner_db, "school-a", 40) if x not in busy)
    assert tm.post(f"{T}/allocations", json={"student_id": s, "route_id": route["id"], "stop_id": market}).status_code == 201
    riders = tm.get(f"{T}/routes/{route['id']}/riders").json()
    assert riders[0]["student_id"] == s and riders[0]["stop"] == "Market" and riders[0]["last_event"] is None
    trip = tm.post(f"{T}/trips", json={"route_id": route["id"], "day": institution_today().isoformat(), "direction": "pickup"}).json()
    ev = {"student_id": s, "kind": "board", "event_ref": "scr-evt-0001", "occurred_at": "2026-12-22T07:06:00Z"}
    assert tm.post(f"{T}/trips/{trip['id']}/boarding", json=ev).status_code == 200
    assert tm.get(f"{T}/routes/{route['id']}/riders", params={"trip_id": trip["id"]}).json()[0]["last_event"] == "board"
    trips = tm.get(f"{T}/trips", params={"day": institution_today().isoformat()}).json()
    row = next(x for x in trips if x["id"] == trip["id"])
    assert row["boarded"] == 1 and row["status"] == "running"
    assert login("parent@school-a.example").get(f"{T}/routes/{route['id']}/riders").status_code == 403
