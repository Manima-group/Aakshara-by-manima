"""Attendance readers (V4-08.03.03/05): a reader is registered and gets its own key, shown once; events posted with
that key are recorded against that reader; a wrong, missing or revoked key is refused; replays are deduplicated;
staff upload remains the manual fallback. Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import text

from aakshara.core.clock import institution_today

from .test_w2_academic_ops import A, _roster, _sec

HOOK = "/api/v1/webhooks/attendance-devices"


def test_reader_key_identity_revocation_and_manual_fallback(app, login, owner_db):
    p = login("principal@school-a.example")
    code = f"GATE-{uuid.uuid4().hex[:6]}"
    assert login("teacher@school-a.example").post(f"{A}/attendance/devices", json={"code": code, "name": "x"}
                                                  ).status_code == 403
    r = p.post(f"{A}/attendance/devices", json={"code": code, "name": "Main gate reader"})
    assert r.status_code == 201, r.text
    dev = r.json()
    key = dev["key"]
    assert p.post(f"{A}/attendance/devices", json={"code": code, "name": "dup"}).status_code == 409
    listed = p.get(f"{A}/attendance/devices").json()["items"]
    assert any(d["code"] == code for d in listed) and all("key" not in d for d in listed)  # never shown again
    stored = owner_db.execute(text("SELECT key_hash FROM attendance_device WHERE id = :i"), {"i": dev["id"]}).scalar()
    assert key.split(".", 1)[1] not in stored and len(stored) == 64

    sec = _sec(owner_db, "school-a", "Class 7-A")
    st = _roster(owner_db, sec)[0]
    ref = f"RFID-DEV-{uuid.uuid4().hex[:6]}"
    assert p.post(f"{A}/attendance/device-map", json={"subject_ref": ref, "student_id": st}).status_code == 201
    day = institution_today() - timedelta(days=70)
    ev = {"events": [{"external_event_id": "D-1", "subject_ref": ref, "occurred_at": f"{day}T08:01:00+05:30"}]}
    c = TestClient(app)
    assert c.post(HOOK, json=ev).status_code == 401
    assert c.post(HOOK, json=ev, headers={"Authorization": f"Device {dev['id']}.wrong"}).status_code == 401
    assert c.post(HOOK, json=ev, headers={"Authorization": f"Device {uuid.uuid4()}.{key.split('.')[1]}"}).status_code == 401
    ok = c.post(HOOK, json=ev, headers={"Authorization": f"Device {key}"})
    assert ok.status_code == 200, ok.text
    assert ok.json()["accepted"] == 1 and ok.json()["applied"] == 1
    again = c.post(HOOK, json=ev, headers={"Authorization": f"Device {key}"}).json()
    assert again["duplicates"] == 1 and again["accepted"] == 0
    row = owner_db.execute(text("SELECT device_id FROM attendance_device_event WHERE external_event_id = 'D-1' AND "
                                "subject_ref = :r"), {"r": ref}).scalar()
    assert row == code  # identity comes from the key, not from the request body
    src = owner_db.execute(text("""SELECT r.source FROM attendance_record r JOIN attendance_session s ON s.id = r.session_id
        WHERE r.student_id = :st AND s.on_date = :d AND s.period = 0"""), {"st": st, "d": day}).scalar()
    assert src == "device"
    seen = owner_db.execute(text("SELECT last_seen_at FROM attendance_device WHERE id = :i"), {"i": dev["id"]}).scalar()
    assert seen is not None
    assert owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action = 'attendance.device_import' AND "
                                 "target_id = :i AND actor_label = :l"), {"i": dev["id"], "l": f"device:{code}"}).scalar() == 2

    # revoked readers are refused (and the refusal is audited)
    assert p.post(f"{A}/attendance/devices/{dev['id']}/revoke").json()["active"] is False
    ev2 = {"events": [{"external_event_id": "D-2", "subject_ref": ref, "occurred_at": f"{day}T09:01:00+05:30"}]}
    r = c.post(HOOK, json=ev2, headers={"Authorization": f"Device {key}"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "device_revoked"
    assert owner_db.execute(text("SELECT count(*) FROM attendance_device_event WHERE external_event_id = 'D-2' AND "
                                 "subject_ref = :r"), {"r": ref}).scalar() == 0
    assert owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action = 'attendance.device_refused' AND "
                                 "target_id = :i"), {"i": dev["id"]}).scalar() == 1

    # manual fallback: staff upload the offline reader's export; same dedupe, audited as staff
    fb = p.post(f"{A}/attendance/device-events", json={"device_id": code, **ev2})
    assert fb.status_code == 200 and fb.json()["accepted"] == 1
    assert owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action = 'attendance.device_import' AND "
                                 "after->>'via' = 'staff' AND after->>'device_id' = :c"), {"c": code}).scalar() == 1
    # another institution's staff cannot see this reader
    other = login("principal@school-b.example").get(f"{A}/attendance/devices")
    assert other.status_code in (200, 403)
    if other.status_code == 200:
        assert all(d["code"] != code for d in other.json()["items"])
