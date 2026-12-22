"""V4-15/16/17 campus operations: transport scope + entitlements, gate pickup, clinic isolation,
concurrent library issue / bed allocation, facility double-booking, procurement maker-checker."""
from datetime import timedelta

from aakshara.core.clock import institution_today
from aakshara.modules.students.models import AuthorizedPickup

from .w4_support import add_member, children_of, race, set_features, students, tenant_id

T = "/api/v1/campus/transport"


# ---------------- Transport (V4-15) ----------------

def test_parent_sees_only_own_child_bus(login, owner_db):
    mine = children_of(owner_db, "school-a", "parent@school-a.example")
    other = children_of(owner_db, "school-a", "parent2@school-a.example")
    p = login("parent@school-a.example")
    r = p.get(f"{T}/my-children/status")
    assert r.status_code == 200
    rows = r.json()
    assert {x["student_id"] for x in rows} <= set(mine) and rows
    allocated = [x for x in rows if x["allocated"]]
    assert allocated and allocated[0]["route"]["code"] == "R1"
    assert allocated[0]["location"]["state"] == "not_enabled"  # campus.gps off
    assert p.get(f"{T}/students/{other[0]}/status").status_code == 404
    assert p.get(f"{T}/routes").status_code == 403  # self-service roles cannot list routes/fleet


def test_gps_requires_its_own_entitlement(login):
    tm = login("transport@school-a.example")
    vid = tm.get(f"{T}/vehicles").json()[0]["id"]
    r = tm.post(f"{T}/gps/pings", json={"vehicle_id": vid, "lat": 16.5, "lng": 80.6, "recorded_at": "2026-12-14T07:00:00Z"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "feature_not_enabled"


def test_school_b_transport_not_enabled(login):
    s = login("transport@school-b.example")
    r = s.get(f"{T}/routes")
    assert r.status_code == 403 and r.json()["error"]["code"] == "feature_not_enabled"


def test_transport_capacity_and_boarding_dedupe(login, owner_db):
    tm = login("transport@school-a.example")
    v = tm.post(f"{T}/vehicles", json={"registration_no": "AP39TINY01", "capacity": 1}).json()
    route = tm.post(f"{T}/routes", json={"campus_id": _main_campus(owner_db, "school-a"), "code": "RT", "name": "Tiny route",
                                         "vehicle_id": v["id"], "stops": [{"name": "Stop 1", "sequence": 1}]}).json()
    stop = route["stops"][0]["id"]
    sids = students(owner_db, "school-a", 12)[-2:]
    assert tm.post(f"{T}/allocations", json={"student_id": sids[0], "route_id": route["id"], "stop_id": stop}).status_code == 201
    full = tm.post(f"{T}/allocations", json={"student_id": sids[1], "route_id": route["id"], "stop_id": stop})
    assert full.status_code == 409 and full.json()["error"]["code"] == "route_capacity_full"
    trip = tm.post(f"{T}/trips", json={"route_id": route["id"], "day": institution_today().isoformat(), "direction": "pickup"}).json()
    ev = {"student_id": sids[0], "kind": "board", "event_ref": "dev1-evt-0001", "occurred_at": "2026-12-14T07:10:00Z"}
    assert tm.post(f"{T}/trips/{trip['id']}/boarding", json=ev).json()["duplicate"] is False
    assert tm.post(f"{T}/trips/{trip['id']}/boarding", json=ev).json()["duplicate"] is True
    bad = tm.post(f"{T}/trips/{trip['id']}/boarding", json=ev | {"kind": "alight"})
    assert bad.status_code == 409


def _main_campus(db, slug):
    from sqlalchemy import select

    from aakshara.modules.tenancy.models import Campus

    return str(db.scalar(select(Campus.id).where(Campus.tenant_id == tenant_id(db, slug), Campus.code == "MAIN")))


def test_disable_and_reenable_transport_preserves_history(login):
    tm = login("transport@school-a.example")
    before = {r["code"]: r["allocated"] for r in tm.get(f"{T}/routes").json()}
    assert before["R1"] >= 1
    try:
        set_features(login, "school-a", {"campus.transport": "off"}, reason="W4 test: suspend transport")
        r = tm.get(f"{T}/routes")
        assert r.status_code == 403 and r.json()["error"]["code"] == "feature_not_enabled"
        assert login("parent@school-a.example").get(f"{T}/my-children/status").status_code == 403
    finally:
        set_features(login, "school-a", {"campus.transport": "inherit"}, reason="W4 test: restore plan baseline")
    after = {r["code"]: r["allocated"] for r in tm.get(f"{T}/routes").json()}
    assert after == before


# ---------------- Gate (V4-15) ----------------

def test_revoked_or_expired_pickup_never_accepted(login, owner_db):
    set_features(login, "school-a", {"campus.gate": "on"})
    child = children_of(owner_db, "school-a", "parent@school-a.example")[0]
    tid = tenant_id(owner_db, "school-a")
    revoked = AuthorizedPickup(tenant_id=tid, student_id=child, full_name="Revoked Uncle", relation="uncle", phone_last4="1111",
                               revoked_at=institution_today(), revoked_reason="Court order (synthetic)")
    expired = AuthorizedPickup(tenant_id=tid, student_id=child, full_name="Expired Driver", relation="driver", phone_last4="2222",
                               valid_to=institution_today() - timedelta(days=1))
    owner_db.add_all([revoked, expired])
    owner_db.commit()
    g = login("gate@school-a.example")
    listed = g.get(f"/api/v1/campus/gate/students/{child}/pickups").json()["pickups"]
    names = {p["full_name"] for p in listed}
    assert "Revoked Uncle" not in names and "Expired Driver" not in names
    valid = next(p for p in listed if p["full_name"] == "Demo Grandparent")
    ok = g.post("/api/v1/campus/gate/pickup/verify", json={"student_id": child, "pickup_id": valid["id"], "phone_last4": "4321"})
    assert ok.json()["allowed"] is True
    for pid, why, phone in ((revoked.id, "authorisation_revoked", "1111"), (expired.id, "authorisation_expired", "2222"),
                            (valid["id"], "identity_mismatch", "9999")):
        r = g.post("/api/v1/campus/gate/pickup/verify", json={"student_id": child, "pickup_id": str(pid), "phone_last4": phone})
        assert r.status_code == 200 and r.json() == {"allowed": False, "reason": why, "action": "escalate_to_office"}


# ---------------- Clinic / counselling isolation ----------------

def test_clinic_records_isolated_to_clinic_role(login, owner_db):
    set_features(login, "school-a", {"student.health": "on", "student.counselling": "on"})
    child = children_of(owner_db, "school-a", "parent@school-a.example")[0]
    c = login("clinic@school-a.example")
    assert c.post("/api/v1/campus/clinic/visits", json={"student_id": child, "complaint": "Headache",
                                                         "notify_guardian": True}).status_code == 201
    assert c.post(f"/api/v1/campus/clinic/students/{child}/allergies", json={"allergen": "Peanut", "severity": "severe"}).status_code == 201
    rec = c.get(f"/api/v1/campus/clinic/students/{child}")
    assert rec.status_code == 200 and rec.json()["visits"][0]["complaint"] == "Headache"
    pr = login("principal@school-a.example")
    r = pr.get(f"/api/v1/campus/clinic/students/{child}")
    assert r.status_code == 403 and r.json()["error"]["code"] == "restricted_record"
    for email in ("teacher@school-a.example", "parent@school-a.example", "gate@school-a.example"):
        assert login(email).get(f"/api/v1/campus/clinic/students/{child}").status_code == 403
    assert c.get(f"/api/v1/campus/clinic/counselling/students/{child}/notes").status_code == 403
    assert pr.get(f"/api/v1/campus/clinic/counselling/students/{child}/notes").status_code == 403


# ---------------- Library / hostel concurrency (V4-16) ----------------

def test_concurrent_issue_of_same_copy_one_success(login, owner_db):
    a, b = login("library@college-c.example"), login("library@college-c.example")
    s1, s2 = students(owner_db, "college-c", 2)
    res = race([lambda: a.post("/api/v1/campus/library/loans", json={"barcode": "GDC-LIB-001-1", "borrower_type": "student",
                                                                      "borrower_id": s1}),
                lambda: b.post("/api/v1/campus/library/loans", json={"barcode": "GDC-LIB-001-1", "borrower_type": "student",
                                                                      "borrower_id": s2})])
    codes = sorted(r.status_code for r in res)
    assert codes == [201, 409], [r.text for r in res]
    loser = next(r for r in res if r.status_code == 409)
    assert loser.json()["error"]["code"] == "copy_unavailable"


def test_concurrent_bed_allocation_no_double_booking(login, owner_db):
    w1, w2 = login("hostel@college-c.example"), login("hostel@college-c.example")
    beds = [b for b in w1.get("/api/v1/campus/hostel/occupancy").json() if b["gender_policy"] == "any" and b["status"] == "available"]
    bed = beds[0]["bed_id"]
    s1, s2 = students(owner_db, "college-c", 6)[-2:]
    res = race([lambda: w1.post("/api/v1/campus/hostel/allocations", json={"bed_id": bed, "student_id": s1, "start_date": "2026-12-15"}),
                lambda: w2.post("/api/v1/campus/hostel/allocations", json={"bed_id": bed, "student_id": s2, "start_date": "2026-12-15"})])
    assert sorted(r.status_code for r in res) == [201, 409], [r.text for r in res]


# ---------------- Facilities (V4-17) ----------------

def test_facility_double_booking_fails(login):
    set_features(login, "college-c", {"campus.facilities": "on", "campus.maintenance": "on"})
    o = login("owner@college-c.example")
    rid = o.post("/api/v1/campus/facilities/resources", json={"name": "Seminar Hall", "kind": "auditorium", "capacity": 120}).json()["id"]
    t1, t2 = login("teacher@college-c.example"), login("teacher2@college-c.example", mfa=False)
    first = t1.post("/api/v1/campus/facilities/bookings", json={"resource_id": rid, "starts_at": "2027-01-10T10:00:00+05:30",
                                                                 "ends_at": "2027-01-10T11:00:00+05:30", "purpose": "Guest lecture"})
    assert first.status_code == 201
    clash = t2.post("/api/v1/campus/facilities/bookings", json={"resource_id": rid, "starts_at": "2027-01-10T10:30:00+05:30",
                                                                 "ends_at": "2027-01-10T11:30:00+05:30", "purpose": "Workshop"})
    assert clash.status_code == 409 and clash.json()["error"]["code"] == "booking_overlap"
    adjacent = t2.post("/api/v1/campus/facilities/bookings", json={"resource_id": rid, "starts_at": "2027-01-10T11:00:00+05:30",
                                                                    "ends_at": "2027-01-10T12:00:00+05:30", "purpose": "Workshop"})
    assert adjacent.status_code == 201
    # concurrent requests for the same slot: the exclusion constraint lets exactly one through
    slot = {"resource_id": rid, "starts_at": "2027-01-11T09:00:00+05:30", "ends_at": "2027-01-11T10:00:00+05:30", "purpose": "Race"}
    res = race([lambda: t1.post("/api/v1/campus/facilities/bookings", json=slot),
                lambda: t2.post("/api/v1/campus/facilities/bookings", json=slot)])
    assert sorted(r.status_code for r in res) == [201, 409], [r.text for r in res]
    # cancelling someone else's booking is not possible
    assert t2.post(f"/api/v1/campus/facilities/bookings/{first.json()['id']}/cancel").status_code == 404
    tk = t1.post("/api/v1/campus/maintenance/tickets", json={"title": "Projector broken", "priority": "p2"})
    assert tk.status_code == 201 and tk.json()["sla_due_at"]


# ---------------- Procurement maker-checker (V4-16) ----------------

def test_procurement_requester_cannot_approve(login, owner_db):
    set_features(login, "college-c", {"campus.inventory": "on", "campus.procurement": "on"})
    add_member(owner_db, "college-c", "campusadmin@college-c.example", "campus_admin", mfa=True)
    o = login("owner@college-c.example")
    item = o.post("/api/v1/campus/inventory/items", json={"code": "CHALK", "name": "Chalk box", "category": "consumable"})
    assert item.status_code == 201, item.text
    pr = o.post("/api/v1/campus/procurement/requests", json={"title": "Chalk for term", "lines": [
        {"item_id": item.json()["id"], "qty": 50, "est_unit_minor": 4000}]}).json()
    r = o.post(f"/api/v1/campus/procurement/requests/{pr['id']}/approve")
    assert r.status_code == 403 and r.json()["error"]["code"] == "self_approval_forbidden"
    ca = login("campusadmin@college-c.example")
    assert ca.post(f"/api/v1/campus/procurement/requests/{pr['id']}/approve").json()["status"] == "approved"
