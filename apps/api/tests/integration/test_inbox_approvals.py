"""Inbox: 'waiting for my decision' across modules (never counting my own requests) and links to the source record."""
from datetime import timedelta

from aakshara.core.clock import institution_today
from aakshara.modules.inbox.routes import source_link

A = "/api/v1/academics"


def test_approvals_count_others_requests_and_link_to_screen(login, owner_db):
    o = login("owner@school-a.example")
    sec = next(s for s in o.get(f"{A}/sections").json() if s["name"] == "Class 7-B")
    day = None
    for back in range(70, 120):
        d = (institution_today() - timedelta(days=back)).isoformat()
        reg = o.get(f"{A}/attendance/register", params={"section_id": sec["id"], "on_date": d}).json()
        if reg["session"] is None and reg["students"]:
            day = d
            break
    assert day
    recs = [{"student_id": s["student_id"], "status": "absent"} for s in reg["students"][:1]] + \
           [{"student_id": s["student_id"], "status": "present"} for s in reg["students"][1:]]
    assert o.post(f"{A}/attendance/sessions", json={"section_id": sec["id"], "on_date": day, "records": recs}).status_code == 201
    row = next(s for s in o.get(f"{A}/attendance/register", params={"section_id": sec["id"], "on_date": day}).json()["students"]
               if s["status"] == "absent")
    before = o.get("/api/v1/inbox/approvals").json()
    mine_before = next((i["count"] for i in before["items"] if i["key"] == "academics.attendance.approve"), 0)
    assert o.post(f"{A}/attendance/records/{row['record_id']}/corrections",
                  json={"requested_status": "present", "reason": "Was in the library", "base_version": row["version"]}).status_code == 201
    mine_after = next((i["count"] for i in o.get("/api/v1/inbox/approvals").json()["items"]
                       if i["key"] == "academics.attendance.approve"), 0)
    assert mine_after == mine_before  # my own request is not waiting on me
    p = login("principal@school-a.example")
    item = next(i for i in p.get("/api/v1/inbox/approvals").json()["items"] if i["key"] == "academics.attendance.approve")
    assert item["count"] >= 1 and item["href"] == "/app/attendance?tab=corrections"
    assert login("parent@school-a.example", mfa=False).get("/api/v1/inbox/approvals").status_code == 403


def test_source_links():
    assert source_link("admissions.refund_requested", {"application_id": "x"})["href"] == "/app/admissions/x"
    assert source_link("finance.refund_requested", {"student_id": "s"})["href"] == "/app/students/s?tab=fees"
    assert source_link("unknown.topic", {}) is None
