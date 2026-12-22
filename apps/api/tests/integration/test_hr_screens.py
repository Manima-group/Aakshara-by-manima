"""HR screens as the web uses them: staff list with names, staff register, leave with names, my leave, payroll lines."""
from .w4_support import set_features

P = "/api/v1/people"


def test_staff_register_and_leave_lists(login):
    set_features(login, "college-c", {"people.attendance": "on"})
    hr = login("hr@college-c.example")
    staff = hr.get(f"{P}/employees").json()
    assert staff and "designation" in staff[0] and "department" in staff[0]
    reg = hr.get(f"{P}/attendance", params={"day": "2026-11-03"}).json()
    assert reg["staff"] and reg["staff"][0]["full_name"]
    row = reg["staff"][0]
    assert hr.post(f"{P}/attendance", json={"rows": [{"employee_id": row["employee_id"], "day": "2026-11-03", "status": "present"}]}).status_code == 200
    reg = hr.get(f"{P}/attendance", params={"day": "2026-11-03"}).json()
    assert reg["taken"] and next(x for x in reg["staff"] if x["employee_id"] == row["employee_id"])["status"] == "present"

    t = login("teacher@college-c.example")
    lr = t.post(f"{P}/leave-requests", json={"leave_type": "casual", "start_date": "2026-12-28", "end_date": "2026-12-29", "reason": "Family function"})
    assert lr.status_code == 201
    mine = t.get(f"{P}/me/leave-requests").json()
    assert any(x["id"] == lr.json()["id"] and x["is_mine"] and x["days"] == 2 for x in mine)
    pending = hr.get(f"{P}/leave-requests", params={"status": "pending"}).json()
    item = next(x for x in pending if x["id"] == lr.json()["id"])
    assert item["employee"] and item["employee_no"] and item["reason"] == "Family function" and not item["is_mine"]
    assert hr.post(f"{P}/leave-requests/{item['id']}/decide", json={"approve": True}).json()["status"] == "approved"
    assert t.get(f"{P}/attendance", params={"day": "2026-11-03"}).status_code == 403


def test_payroll_run_lines_carry_names(login):
    p = login("payroll@college-c.example")
    r = p.post(f"{P}/payroll-runs", json={"period": "2026-08"})
    assert r.status_code == 201, r.text
    d = p.get(f"{P}/payroll-runs/{r.json()['id']}").json()
    assert d["lines"] and all(x["employee"] and x["employee_no"] for x in d["lines"])
    assert d["can_approve"] is False
    assert login("owner@college-c.example").get(f"{P}/payroll-runs/{d['id']}").json()["can_approve"] is True


def test_leave_in_new_year_opens_balance(login):
    t = login("teacher2@college-c.example", mfa=False)
    lr = t.post(f"{P}/leave-requests", json={"leave_type": "sick", "start_date": "2027-02-01", "end_date": "2027-02-01"}).json()
    hr = login("hr@college-c.example")
    assert hr.post(f"{P}/leave-requests/{lr['id']}/decide", json={"approve": True}).json()["status"] == "approved"
