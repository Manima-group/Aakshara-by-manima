"""Maintenance (V4-17.01.03, V4-17.01.04, D-MAINT-01): students and faculty report problems; jobs link to assets,
record vendor and spare parts, and asset history totals them; repairs move the asset to "repair" and back;
preventive and inspection plans open jobs when due and inspections need a pass/fail result; safety incidents become
urgent at once, reach the principal and campus administrators immediately, and stay hidden from other staff.
Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import text

from aakshara.core.clock import institution_today
from aakshara.core.outbox import dispatch_tenant

from .w4_support import add_member, set_features, tenant_id

CP = "/api/v1/campus"


def test_jobs_parts_asset_history_plans_and_safety_escalation(login, owner_db):
    set_features(login, "school-a", {"campus.maintenance": "on", "campus.inventory": "on"})
    tid = tenant_id(owner_db, "school-a")
    o, t, principal = login("owner@school-a.example"), login("teacher@school-a.example"), login("principal@school-a.example")
    stu = login("student@school-a.example", mfa=False)
    tag = f"AC-{uuid.uuid4().hex[:6]}"
    asset = o.post(f"{CP}/assets", json={"tag": tag, "name": "Split AC, Room 8-A", "category": "electrical"})
    assert asset.status_code == 201, asset.text
    aid = asset.json()["id"]

    # a student reports a problem on an asset and sees only their own report
    job = stu.post(f"{CP}/maintenance/tickets", json={"title": "AC leaking water", "location": "Room 8-A", "asset_id": aid})
    assert job.status_code == 201, job.text
    jid = job.json()["id"]
    assert [x["id"] for x in stu.get(f"{CP}/maintenance/tickets").json()] == [jid]
    bad = t.post(f"{CP}/maintenance/tickets", json={"title": "Unknown asset", "asset_id": str(uuid.uuid4())})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "asset_invalid"

    # repair with a vendor and parts: the asset goes to repair and comes back
    me = next(p for p in o.get(f"{CP}/maintenance/assignees").json() if "Faculty" in p["name"])
    o.post(f"{CP}/maintenance/tickets/{jid}", json={"status": "assigned", "assigned_to": me["user_id"]})
    o.post(f"{CP}/maintenance/tickets/{jid}", json={"status": "in_progress", "vendor_name": "Cool Air Services"})
    owner_db.rollback()
    assert owner_db.execute(text("SELECT status FROM fixed_asset WHERE id=:i"), {"i": aid}).scalar() == "repair"
    done = o.post(f"{CP}/maintenance/tickets/{jid}", json={
        "status": "resolved", "resolution_note": "Drain pipe replaced",
        "parts": [{"item": "Drain pipe 2 m", "qty": 1, "cost_minor": 35000}, {"item": "Clamp", "qty": 2, "cost_minor": 4000}]})
    assert done.status_code == 200 and done.json()["parts_cost_minor"] == 39000, done.text
    owner_db.rollback()
    assert owner_db.execute(text("SELECT status FROM fixed_asset WHERE id=:i"), {"i": aid}).scalar() == "in_use"
    hist = o.get(f"{CP}/maintenance/assets/{aid}/history").json()
    assert hist["total_parts_cost_minor"] == 39000 and hist["jobs"][0]["vendor_name"] == "Cool Air Services"
    assert t.get(f"{CP}/maintenance/assets/{aid}/history").status_code == 403

    # an inspection plan opens a job when due; resolving needs a result
    plan = o.post(f"{CP}/maintenance/plans", json={"title": "Fire extinguisher check", "kind": "inspection",
                                                    "location": "Block B", "every_days": 90,
                                                    "first_due_on": institution_today().isoformat()})
    assert plan.status_code == 201, plan.text
    assert o.post(f"{CP}/maintenance/plans/open-due").json()["opened"] >= 1
    assert o.post(f"{CP}/maintenance/plans/open-due").json()["opened"] == 0  # moved to the next date
    nxt = next(p for p in o.get(f"{CP}/maintenance/plans").json() if p["id"] == plan.json()["id"])
    assert nxt["next_due_on"] == (institution_today() + timedelta(days=90)).isoformat()
    insp = next(x for x in o.get(f"{CP}/maintenance/tickets").json() if x["title"] == "Fire extinguisher check"
                and x["status"] == "open")
    assert insp["kind"] == "inspection"
    no = o.post(f"{CP}/maintenance/tickets/{insp['id']}", json={"status": "resolved"})
    assert no.status_code == 422 and no.json()["error"]["code"] == "inspection_result_required"
    assert o.post(f"{CP}/maintenance/tickets/{insp['id']}", json={"status": "resolved", "inspection_result": "pass"}).json()[
        "inspection_result"] == "pass"

    # a safety incident: urgent at once, in the principal's and campus admins' inbox, hidden from other staff
    s = t.post(f"{CP}/maintenance/tickets", json={"title": "Exposed live wire", "location": "Stairwell 2",
                                                   "safety_incident": True, "priority": "p4"})
    sid = s.json()["id"]
    assert s.json()["priority"] == "p1"
    dispatch_tenant(tid)
    owner_db.rollback()
    roles = {r for (r,) in owner_db.execute(text("SELECT assignee_role FROM work_item WHERE payload::text LIKE :k"), {"k": f"%{sid}%"})}
    assert {"principal", "campus_admin"} <= roles
    assert any(x["id"] == sid for x in principal.get(f"{CP}/maintenance/tickets").json())
    add_member(owner_db, "school-a", "faculty9@school-a.example", "faculty")
    other = login("faculty9@school-a.example", mfa=False)
    assert all(x["id"] != sid for x in other.get(f"{CP}/maintenance/tickets").json())
    assert all(x["id"] != sid for x in stu.get(f"{CP}/maintenance/tickets").json())
