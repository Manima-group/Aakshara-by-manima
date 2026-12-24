"""CCTV camera register, daily checks and footage requests with second-person approval (gap build 2026-12-24).
No video is shown or stored by the app. Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.integration.w4_support import set_features

CC = "/api/v1/campus/cctv"


def test_camera_register_checks_and_footage_approval(login, owner_db):
    set_features(login, "school-a", {"campus.cctv": "on"})
    o = login("owner@school-a.example")
    gate = login("gate@school-a.example")
    pr = login("principal@school-a.example")
    code = f"CAM-{uuid.uuid4().hex[:4]}"
    cam = o.post(f"{CC}/cameras", json={"code": code, "location": "Main gate, facing road", "area": "gate",
                                        "recorder": "NVR-1", "channel": 3, "retention_days": 15})
    assert cam.status_code == 201, cam.text
    c = cam.json()
    assert "stream" not in str(c).lower() and "password" not in str(c).lower()
    assert gate.post(f"{CC}/cameras", json={"code": "X-1", "location": "Somewhere", "area": "gate"}).status_code == 403

    bad = gate.post(f"{CC}/cameras/{c['id']}/checks", json={"status": "faulty"})
    assert bad.json()["error"]["code"] == "note_required"
    ok = gate.post(f"{CC}/cameras/{c['id']}/checks", json={"status": "faulty", "note": "Lens fogged"})
    assert ok.status_code == 201 and ok.json()["status"] == "faulty" and ok.json()["last_checked_at"]
    gate.post(f"{CC}/cameras/{c['id']}/checks", json={"status": "working"})
    assert [k["status"] for k in gate.get(f"{CC}/cameras/{c['id']}/checks").json()["items"]][:2] == ["working", "faulty"]
    with pytest.raises(DBAPIError):
        owner_db.execute(text("update cctv_check set status = 'x' where camera_id = :c"), {"c": c["id"]})
    owner_db.rollback()

    t = datetime.now(UTC)
    body = {"camera_ids": [c["id"]], "from_at": (t - timedelta(hours=3)).isoformat(), "to_at": (t - timedelta(hours=2)).isoformat(),
            "purpose": "lost_property", "reason": "Student lost a bag near the gate at dismissal"}
    old = {**body, "from_at": (t - timedelta(days=20)).isoformat(), "to_at": (t - timedelta(days=20) + timedelta(hours=1)).isoformat()}
    assert gate.post(f"{CC}/footage-requests", json=old).json()["error"]["code"] == "beyond_retention"
    assert gate.post(f"{CC}/footage-requests", json={**body, "to_at": (t - timedelta(hours=4)).isoformat()}).status_code == 422
    req = gate.post(f"{CC}/footage-requests", json=body)
    assert req.status_code == 201, req.text
    rid = req.json()["id"]
    assert login("teacher@school-a.example").get(f"{CC}/cameras").status_code == 403
    assert gate.post(f"{CC}/footage-requests/{rid}/decide", json={"approve": True, "note": "ok"}).status_code == 403
    assert gate.post(f"{CC}/footage-requests/{rid}/close", json={"outcome": "found"}).json()["error"]["code"] == "invalid_state"

    # the owner asks; the owner cannot approve their own request
    own = o.post(f"{CC}/footage-requests", json={**body, "purpose": "incident", "reason": "Check a reported scuffle at the gate"}).json()
    assert o.post(f"{CC}/footage-requests/{own['id']}/decide", json={"approve": True, "note": "self"}
                  ).json()["error"]["code"] == "second_person_required"
    dec = pr.post(f"{CC}/footage-requests/{rid}/decide", json={"approve": True, "note": "Approved for lost property only"})
    assert dec.status_code == 200 and dec.json()["status"] == "approved" and dec.json()["decided_by"]
    assert pr.post(f"{CC}/footage-requests/{rid}/decide", json={"approve": False, "note": "again"}).status_code == 409
    closed = gate.post(f"{CC}/footage-requests/{rid}/close", json={"outcome": "Bag seen taken by a sibling; returned"})
    assert closed.json()["status"] == "closed"
    mine = gate.get(f"{CC}/footage-requests").json()["items"]
    assert {r["id"] for r in mine} == {r["id"] for r in mine if r["mine"]}  # gate staff see only their own
    assert own["id"] in {r["id"] for r in pr.get(f"{CC}/footage-requests").json()["items"]}
