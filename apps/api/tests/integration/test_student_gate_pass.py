"""Student gate passes (V4-15.02.02, D-GATEPASS-01): a family or staff member asks, a different person approves, and the
gate lets the child go only on an approved pass, in its time window, at the child's campus, with the named pickup
person checked against the current pickup list and guardian link. Anything uncertain goes to the office."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from .w4_support import children_of, set_features

B = "/api/v1/campus/gate"


def test_gate_pass_request_approval_and_release(login, owner_db):
    set_features(login, "school-a", {"campus.gate": "on"})
    child = children_of(owner_db, "school-a", "parent@school-a.example")[0]
    parent, principal = login("parent@school-a.example"), login("principal@school-a.example")
    owner, gate = login("owner@school-a.example"), login("gate@school-a.example")
    gid = owner_db.execute(text("SELECT gs.guardian_id::text FROM guardian_student gs JOIN guardian gu ON gu.id = gs.guardian_id "
                                "WHERE gs.student_id = :s AND gu.email = 'parent@school-a.example'"), {"s": child}).scalar()
    pid = owner.post(f"/api/v1/students/{child}/pickups", json={"full_name": "Gate Pass Parent", "relation": "father",
                                                                "phone_last4": "4321", "guardian_id": gid}).json()["id"]
    soon = (datetime.now(UTC) + timedelta(minutes=10)).isoformat()

    # the family sees who may collect, names only, and must name one of them for a child under 18
    opts = parent.get(f"{B}/student-passes/pickup-options/{child}").json()
    assert any(o["id"] == pid for o in opts) and all(set(o) == {"id", "full_name", "relation"} for o in opts)
    r = parent.post(f"{B}/student-passes", json={"student_id": child, "reason": "Doctor visit", "leave_at": soon})
    assert r.status_code == 422 and r.json()["error"]["code"] == "pickup_required"
    gp = parent.post(f"{B}/student-passes", json={"student_id": child, "reason": "Doctor visit", "leave_at": soon,
                                                   "pickup_id": pid})
    assert gp.status_code == 201, gp.text
    gp = gp.json()
    assert gp["status"] == "requested" and gp["requested_by_me"] is True

    # a family cannot ask for someone else's child (404, not visible)
    other = owner_db.execute(text("SELECT s.id::text FROM student s JOIN tenant t ON t.id = s.tenant_id WHERE t.slug='school-a' "
                                  "AND s.status='active' AND NOT (s.id::text = ANY(:m)) LIMIT 1"),
                             {"m": children_of(owner_db, "school-a", "parent@school-a.example")}).scalar()
    assert parent.post(f"{B}/student-passes", json={"student_id": other, "reason": "x" * 5, "leave_at": soon,
                                                    "pickup_id": pid}).status_code == 404

    # not approved yet: the gate sends it to the office
    rel = gate.post(f"{B}/student-passes/{gp['id']}/release", json={"phone_last4": "4321"}).json()
    assert rel == {"allowed": False, "reason": "pass_not_approved", "action": "escalate_to_office"}
    assert parent.post(f"{B}/student-passes/{gp['id']}/decision", json={"decision": "approve"}).status_code == 403
    ok = principal.post(f"{B}/student-passes/{gp['id']}/decision", json={"decision": "approve", "note": "Fine"})
    assert ok.status_code == 200 and ok.json()["status"] == "approved", ok.text
    assert principal.post(f"{B}/student-passes/{gp['id']}/decision", json={"decision": "reject"}).status_code == 409
    today = gate.get(f"{B}/students/{child}/passes-today").json()
    assert [p["id"] for p in today] == [gp["id"]] and today[0]["pickup"]["full_name"] == "Gate Pass Parent"

    # identity is always checked; a wrong or missing number never lets the child go
    assert gate.post(f"{B}/student-passes/{gp['id']}/release", json={}).json()["reason"] == "identity_unverified"
    assert gate.post(f"{B}/student-passes/{gp['id']}/release", json={"phone_last4": "0000"}).json()["reason"] == "identity_mismatch"
    done = gate.post(f"{B}/student-passes/{gp['id']}/release", json={"phone_last4": "4321"}).json()
    assert done["allowed"] is True and done["pickup_name"] == "Gate Pass Parent"
    assert gate.post(f"{B}/student-passes/{gp['id']}/release", json={"phone_last4": "4321"}).json()["reason"] == "pass_already_used"
    listed = parent.get(f"{B}/student-passes", params={"student_id": child}).json()
    assert next(p for p in listed if p["id"] == gp["id"])["status"] == "used"
    owner_db.rollback()
    acts = [a for (a,) in owner_db.execute(text("SELECT action FROM audit_event WHERE target_id = :i ORDER BY created_at"),
                                            {"i": gp["id"]})]
    assert acts == ["gate.student_pass.requested", "gate.student_pass.approved", "gate.student_pass.used"]


def test_gate_pass_needs_a_second_person_window_and_a_current_pickup(login, owner_db):
    set_features(login, "school-a", {"campus.gate": "on"})
    child = children_of(owner_db, "school-a", "parent@school-a.example")[0]
    principal, owner, gate = login("principal@school-a.example"), login("owner@school-a.example"), login("gate@school-a.example")
    pid = owner.post(f"/api/v1/students/{child}/pickups", json={"full_name": "Aunt Synthetic", "relation": "aunt",
                                                                "phone_last4": "1111"}).json()["id"]
    later = (datetime.now(UTC) + timedelta(hours=5)).isoformat()
    soon = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
    mine = principal.post(f"{B}/student-passes", json={"student_id": child, "reason": "Family event", "leave_at": later,
                                                       "pickup_id": pid}).json()
    r = principal.post(f"{B}/student-passes/{mine['id']}/decision", json={"decision": "approve"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "separation_of_duties"
    assert owner.post(f"{B}/student-passes/{mine['id']}/decision", json={"decision": "approve"}).json()["status"] == "approved"
    early = gate.post(f"{B}/student-passes/{mine['id']}/release", json={"phone_last4": "1111"}).json()
    assert early["allowed"] is False and early["reason"] == "outside_pass_window"

    # pickup revoked after approval: the pass no longer lets the child go
    second = principal.post(f"{B}/student-passes", json={"student_id": child, "reason": "Family event", "leave_at": soon,
                                                         "pickup_id": pid}).json()
    owner.post(f"{B}/student-passes/{second['id']}/decision", json={"decision": "approve"})
    owner.post(f"/api/v1/students/{child}/pickups/{pid}/revoke", json={"reason": "Family asked to remove"})
    res = gate.post(f"{B}/student-passes/{second['id']}/release", json={"phone_last4": "1111"}).json()
    assert res["allowed"] is False and res["reason"] in ("authorisation_revoked",)

    # cancelled and rejected passes never work; another institution cannot see the pass
    third = principal.post(f"{B}/student-passes", json={"student_id": child, "reason": "Family event", "leave_at": soon,
                                                        "pickup_id": None}).json()
    assert third["error"]["code"] == "pickup_required"
    assert login("principal@school-b.example").post(f"{B}/student-passes/{mine['id']}/cancel").status_code in (403, 404)
    assert principal.post(f"{B}/student-passes/{mine['id']}/cancel").json()["status"] == "cancelled"
    assert gate.post(f"{B}/student-passes/{mine['id']}/release", json={"phone_last4": "1111"}).json()["reason"] == "pass_not_approved"
