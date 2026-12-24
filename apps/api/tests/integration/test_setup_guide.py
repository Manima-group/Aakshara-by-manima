"""Setup guide (/app/setup): every create and list call the screen makes works for an institution owner,
so a new school or college can set itself up without Manima's help."""
from __future__ import annotations

import uuid

from sqlalchemy import text


def _u(n=5):
    return uuid.uuid4().hex[:n].upper()


def test_school_owner_sets_up_year_classes_subjects_rooms_and_fees(login, owner_db):
    o = login("owner@school-a.example")
    campus = o.get("/api/v1/institution/campuses").json()[0]["id"]
    tag = _u()
    # Year and term (a far-future year so the demo calendar is untouched)
    yr = 2040 + int(uuid.uuid4().int % 50)
    code = f"{yr}-{str(yr + 1)[2:]}"
    y = o.post("/api/v1/academics/years", json={"code": code, "start_date": f"{yr}-06-01", "end_date": f"{yr + 1}-03-31"})
    assert y.status_code == 201, y.text
    yid = y.json()["id"]
    t = o.post("/api/v1/academics/terms", json={"academic_year_id": yid, "name": "Term 1", "start_date": f"{yr}-06-01", "end_date": f"{yr}-09-30"})
    assert t.status_code == 201, t.text
    assert any(x["name"] == "Term 1" for x in o.get("/api/v1/academics/terms", params={"academic_year_id": yid}).json())
    # Class and subject
    g = o.post("/api/v1/academics/grades", json={"code": f"G{tag}", "name": f"Class {tag}", "ordinal": 13, "board": "CBSE"})
    assert g.status_code == 201, g.text
    s = o.post("/api/v1/academics/subjects", json={"code": f"S{tag}", "name": "Robotics", "grade_id": g.json()["id"], "kind": "practical"})
    assert s.status_code == 201, s.text
    st = o.get("/api/v1/academics/structure").json()
    assert any(x["code"] == f"G{tag}" for x in st["grades"]) and any(x["code"] == f"S{tag}" for x in st["subjects"])
    # Room
    r = o.post("/api/v1/academics/rooms", json={"campus_id": campus, "code": f"LAB-{tag}", "kind": "lab", "capacity": 30})
    assert r.status_code == 201, r.text
    assert any(x["code"] == f"LAB-{tag}" for x in o.get("/api/v1/academics/rooms").json())
    # Fee head, then a fee plan with two instalments, then publish
    acc = login("accounts@school-a.example")
    h = acc.post("/api/v1/finance/fee-heads", json={"code": f"ROB_{tag}", "name": "Robotics lab", "income_account": "4000", "priority": 70})
    assert h.status_code == 201, h.text
    plan = acc.post("/api/v1/finance/fee-templates", json={
        "code": f"P-{tag}", "name": "Robotics plan", "academic_year_id": yid, "grade_id": g.json()["id"],
        "lines": [{"fee_head": f"ROB_{tag}", "amount_minor": 150000, "due_date": f"{yr}-07-10", "description": "Instalment 1"},
                  {"fee_head": f"ROB_{tag}", "amount_minor": 150000, "due_date": f"{yr}-11-10", "description": "Instalment 2"}]})
    assert plan.status_code == 201, plan.text
    v = plan.json()["version"]
    assert v["status"] == "draft" and v["total_minor"] == 300000
    pub = acc.post(f"/api/v1/finance/fee-template-versions/{v['id']}/publish")
    assert pub.status_code == 200 and pub.json()["status"] == "published", pub.text
    listed = next(x for x in acc.get("/api/v1/finance/fee-templates").json() if x["code"] == f"P-{tag}")
    assert listed["versions"][-1]["status"] == "published"
    assert owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action = 'finance.fee_version_published' AND target_id = :v"),
                            {"v": v["id"]}).scalar() == 1


def test_staff_salary_and_transport_setup(login, owner_db):
    tag = _u()
    hr = login("hr@college-c.example")
    d = hr.post("/api/v1/people/designations", json={"code": f"D{tag}", "name": "Lab assistant"})
    assert d.status_code == 201, d.text
    e = hr.post("/api/v1/people/employees", json={"employee_no": f"E-{tag}", "full_name": "Synthetic Lab Assistant",
                                                   "designation_id": d.json()["id"], "join_date": "2026-06-01"})
    assert e.status_code == 201, e.text
    pay = login("payroll@college-c.example")
    no_basic = pay.post(f"/api/v1/people/employees/{e.json()['id']}/salary-structures", json={
        "effective_from": "2026-06-01", "components": [{"code": "HRA", "name": "HRA", "kind": "earning", "amount_minor": 500000}]})
    assert no_basic.status_code == 422 and no_basic.json()["error"]["code"] == "basic_required"
    ok = pay.post(f"/api/v1/people/employees/{e.json()['id']}/salary-structures", json={
        "effective_from": "2026-06-01", "components": [{"code": "BASIC", "name": "Basic pay", "kind": "earning", "amount_minor": 2500000},
                                                       {"code": "PF", "name": "Provident fund", "kind": "deduction", "amount_minor": 180000}]})
    assert ok.status_code == 201 and ok.json()["version_no"] == 1, ok.text
    assert pay.get(f"/api/v1/people/employees/{e.json()['id']}/salary").json()[0]["components"][0]["code"] == "BASIC"

    tr = login("transport@school-a.example")
    campus = login("owner@school-a.example").get("/api/v1/institution/campuses").json()[0]["id"]
    veh = tr.post("/api/v1/campus/transport/vehicles", json={"registration_no": f"ts09{tag.lower()}", "capacity": 32,
                                                             "fitness_valid_until": "2030-01-01", "insurance_valid_until": "2030-01-01"})
    assert veh.status_code == 201 and veh.json()["registration_no"] == f"TS09{tag}", veh.text
    drv = tr.post("/api/v1/campus/transport/drivers", json={"full_name": "Synthetic Driver", "licence_last4": "4321",
                                                           "licence_valid_until": "2026-12-31"})
    assert drv.status_code == 201, drv.text
    listed = next(x for x in tr.get("/api/v1/campus/transport/drivers").json() if x["id"] == drv.json()["id"])
    assert listed["licence_alert"] is True and "phone" not in listed
    bad = tr.post("/api/v1/campus/transport/routes", json={"campus_id": campus, "code": f"R{tag}", "name": "Loop",
                                                          "stops": [{"name": "A", "sequence": 1}, {"name": "B", "sequence": 1}]})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "stop_sequence_duplicate"
    rt = tr.post("/api/v1/campus/transport/routes", json={
        "campus_id": campus, "code": f"R{tag}", "name": "Synthetic loop", "vehicle_id": veh.json()["id"], "driver_id": drv.json()["id"],
        "stops": [{"name": "Main gate", "sequence": 1, "pickup_time": "07:10"}, {"name": "Market", "sequence": 2, "pickup_time": "07:25"}]})
    assert rt.status_code == 201, rt.text
    r = next(x for x in tr.get("/api/v1/campus/transport/routes").json() if x["code"] == f"R{tag}")
    assert [s["name"] for s in r["stops"]] == ["Main gate", "Market"] and r["vehicle"] == f"TS09{tag}"


def test_college_hostel_rooms_and_mess_plans(login):
    tag = _u()
    w = login("hostel@college-c.example", mfa=False)
    r = w.post("/api/v1/campus/hostel/rooms", json={"building": "Block S", "code": f"S-{tag}", "beds": [f"S-{tag}-1", f"S-{tag}-2"],
                                                    "gender_policy": "any", "accessible": True})
    if r.status_code == 403:  # warden may lack administer; the owner always has it
        w = login("owner@college-c.example")
        r = w.post("/api/v1/campus/hostel/rooms", json={"building": "Block S", "code": f"S-{tag}", "beds": [f"S-{tag}-1", f"S-{tag}-2"],
                                                        "gender_policy": "any", "accessible": True})
    assert r.status_code == 201 and r.json()["beds"] == 2, r.text
    beds = [b for b in w.get("/api/v1/campus/hostel/occupancy").json() if b["room"] == f"S-{tag}"]
    assert len(beds) == 2 and all(b["student"] is None for b in beds)
    dup = w.post("/api/v1/campus/hostel/rooms", json={"building": "Block S", "code": f"S-{tag}", "beds": ["x"], "gender_policy": "any"})
    assert dup.status_code == 409
    o = login("owner@college-c.example")
    p = o.post("/api/v1/campus/hostel/mess/plans", json={"name": f"Plan {tag}", "monthly_fee_minor": 450000, "meals": ["breakfast", "dinner"]})
    if p.status_code == 403 and p.json()["error"]["code"] == "feature_not_enabled":
        return  # mess not in this tenant's plan: the screen hides the section
    assert p.status_code == 201, p.text
    plan = next(x for x in o.get("/api/v1/campus/hostel/mess/plans").json() if x["name"] == f"Plan {tag}")
    assert plan["monthly_fee_minor"] == 450000 and plan["subscribers"] == 0


def test_college_owner_sets_up_department_programme_and_subject(login):
    tag = _u()
    o = login("owner@college-c.example")
    d = o.post("/api/v1/academics/departments", json={"code": f"D{tag}", "name": "Design"})
    assert d.status_code == 201, d.text
    p = o.post("/api/v1/academics/programs", json={"code": f"P{tag}", "name": "B.Des", "degree": "B.Des", "department_id": d.json()["id"],
                                                   "semesters": 8, "credits_required": 160})
    assert p.status_code == 201, p.text
    s = o.post("/api/v1/academics/subjects", json={"code": f"S{tag}", "name": "Typography", "program_id": p.json()["id"], "semester": 1,
                                                   "credits": 4, "kind": "theory"})
    assert s.status_code == 201, s.text
    st = o.get("/api/v1/academics/structure").json()
    assert st["edition"] == "college" and any(x["code"] == f"P{tag}" for x in st["programs"])
