"""Daily attendance as the web screen uses it: roster register -> mark -> guardian absence alert (in-app) ->
correction maker-checker with names, and enriched absentee / leave lists."""
from datetime import date, timedelta

from sqlalchemy import text

from aakshara.core.clock import institution_today
from aakshara.core.outbox import dispatch_tenant

from .w4_support import children_of, tenant_id

A = "/api/v1/academics"


def _section_of(db, student_id):
    return str(db.execute(text("SELECT section_id FROM enrollment WHERE student_id=:s AND status='active' LIMIT 1"),
                          {"s": student_id}).scalar())


def test_register_mark_absent_alerts_guardian_and_correction(login, owner_db):
    child = children_of(owner_db, "school-a", "parent@school-a.example")[0]
    sec = _section_of(owner_db, child)
    owner = login("owner@school-a.example")
    day = None
    for back in range(5, 60):  # a past school day nobody has marked yet
        d = (institution_today() - timedelta(days=back)).isoformat()
        reg = owner.get(f"{A}/attendance/register", params={"section_id": sec, "on_date": d})
        assert reg.status_code == 200, reg.text
        if reg.json()["session"] is None:
            day = d
            break
    assert day
    roster = reg.json()["students"]
    assert roster and all(s["full_name"] and s["status"] is None for s in roster)
    assert child in {s["student_id"] for s in roster}

    recs = [{"student_id": s["student_id"], "status": "absent" if s["student_id"] == child else "present"} for s in roster]
    r = owner.post(f"{A}/attendance/sessions", json={"section_id": sec, "on_date": day, "records": recs})
    assert r.status_code == 201, r.text
    assert r.json()["alerts_queued"] == 1

    reg = owner.get(f"{A}/attendance/register", params={"section_id": sec, "on_date": day}).json()
    assert reg["session"]["status"] == "submitted" and reg["counts"]["absent"] == 1
    mine = next(s for s in reg["students"] if s["student_id"] == child)
    assert mine["status"] == "absent" and mine["record_id"]

    ab = owner.get(f"{A}/attendance/absences", params={"on_date": day}).json()
    row = next(a for a in ab if a["student_id"] == child)
    assert row["full_name"] and row["section"]

    dispatch_tenant(tenant_id(owner_db, "school-a"))
    g = login("parent@school-a.example", mfa=False)
    msgs = g.get("/api/v1/connect/my-messages")
    assert msgs.status_code == 200, msgs.text
    pretty = date.fromisoformat(day).strftime("%d %b %Y")
    assert any(m["event"] == "absence_alert" and pretty in (m["text"] or "") for m in msgs.json()["items"])

    # correction: requester sees names; cannot approve own; principal approves
    c = owner.post(f"{A}/attendance/records/{mine['record_id']}/corrections",
                   json={"requested_status": "late", "reason": "Arrived after assembly", "base_version": mine["version"]})
    assert c.status_code == 201, c.text
    p = login("principal@school-a.example")
    pend = next(x for x in p.get(f"{A}/attendance/corrections").json() if x["id"] == c.json()["id"])
    assert pend["full_name"] and pend["on_date"] == day and pend["current_status"] == "absent" and not pend["requested_by_me"]
    again = owner.get(f"{A}/attendance/register", params={"section_id": sec, "on_date": day}).json()
    assert next(s for s in again["students"] if s["student_id"] == child)["correction_pending"] is True
    assert p.post(f"{A}/attendance/corrections/{c.json()['id']}/decide",
                  json={"approve": True, "reason": "Gate log"}).json()["status"] == "approved"
    after = owner.get(f"{A}/attendance/register", params={"section_id": sec, "on_date": day}).json()
    assert next(s for s in after["students"] if s["student_id"] == child)["status"] == "late"


def test_teacher_not_assigned_cannot_open_register(login, owner_db):
    sec = str(owner_db.execute(text("SELECT s.id FROM section s JOIN tenant t ON t.id=s.tenant_id "
                                    "WHERE t.slug='school-a' AND s.name='Class 8-A'")).scalar())
    t2 = login("teacher2@school-a.example", mfa=False)
    r = t2.get(f"{A}/attendance/register", params={"section_id": sec, "on_date": institution_today().isoformat()})
    assert r.status_code == 403
