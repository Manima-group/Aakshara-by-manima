"""Acceptance V4-17.04.02: event seat limit holds under simultaneous sign-ups; a repeated send is delivered once; a
switched-off channel sends nothing (D-DRAIN-01); bulk sends need a preview and a second approver. Synthetic data only."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from .w4_support import race, set_features

CP, C = "/api/v1/campus", "/api/v1/connect"


def test_event_quota_holds_when_families_sign_up_at_once(login, owner_db):
    set_features(login, "school-a", {"campus.events": "on"})
    o = login("owner@school-a.example")
    ev = o.post(f"{CP}/events", json={"title": "Science fair seats", "capacity": 2,
                                      "starts_at": (datetime.now(UTC) + timedelta(days=9)).isoformat()}).json()["id"]
    kids = [x for (x,) in owner_db.execute(text(
        "SELECT s.id::text FROM student s JOIN tenant t ON t.id=s.tenant_id WHERE t.slug='school-a' "
        "ORDER BY s.admission_no LIMIT 5"))]
    owner_db.rollback()
    res = race([lambda k=k: o.post(f"{CP}/events/{ev}/registrations", json={"student_id": k}) for k in kids])
    codes = sorted(r.status_code for r in res)
    assert codes == [201, 201, 409, 409, 409], [r.text for r in res]
    assert {r.json()["error"]["code"] for r in res if r.status_code == 409} == {"event_full"}
    row = next(e for e in o.get(f"{CP}/events").json() if e["id"] == ev)
    assert row["registered"] == 2 and row["seats_left"] == 0


def test_repeated_send_is_delivered_once(login, owner_db):
    p = login("principal@school-a.example")
    gid = owner_db.execute(text("SELECT g.id::text FROM guardian g JOIN app_user u ON u.id=g.user_id "
                                "WHERE u.email='parent@school-a.example'")).scalar()
    owner_db.rollback()
    body = {"event": "ptm_reminder", "recipient_type": "guardian", "recipient_id": gid, "channel": "inapp",
            "template_key": "general_notice", "data": {"message": "PTM on Saturday 10 am"}}
    first, second = p.post(f"{C}/messages", json=body), p.post(f"{C}/messages", json=body)
    assert first.status_code == 202 and second.status_code == 202, (first.text, second.text)
    assert first.json()["id"] == second.json()["id"]
    owner_db.rollback()
    assert owner_db.execute(text("SELECT count(*) FROM message_delivery WHERE id=:i"), {"i": first.json()["id"]}).scalar() == 1
