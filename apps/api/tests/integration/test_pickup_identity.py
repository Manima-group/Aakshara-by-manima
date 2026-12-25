"""Authorised pickup at the gate (V4-15.02.02): a pickup person who is one of the child's guardians is re-checked
against that guardian link (a restricted or ended link is refused), identity is never waved through when the gate
did not check it, and every uncertain case is sent to the office. Synthetic data only."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import text

from aakshara.core.clock import institution_today

from .w4_support import children_of, set_features

V = "/api/v1/campus/gate/pickup/verify"


def test_guardian_pickup_follows_the_guardian_link_and_identity_is_always_checked(login, owner_db):
    set_features(login, "school-a", {"campus.gate": "on"})
    child = children_of(owner_db, "school-a", "parent@school-a.example")[-1]
    o, g = login("owner@school-a.example"), login("gate@school-a.example")
    gid = owner_db.execute(text("SELECT gs.guardian_id::text FROM guardian_student gs JOIN guardian gu ON gu.id = gs.guardian_id "
                                "WHERE gs.student_id = :s AND gu.email = 'parent@school-a.example'"), {"s": child}).scalar()
    other_gid = owner_db.execute(text("SELECT gs.guardian_id::text FROM guardian_student gs WHERE gs.student_id <> :s "
                                      "AND gs.guardian_id NOT IN (SELECT guardian_id FROM guardian_student WHERE student_id = :s) "
                                      "LIMIT 1"), {"s": child}).scalar()
    bad = o.post(f"/api/v1/students/{child}/pickups", json={"full_name": "Not Their Parent", "relation": "mother",
                                                            "phone_last4": "5555", "guardian_id": other_gid})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "guardian_not_linked"
    pid = o.post(f"/api/v1/students/{child}/pickups", json={"full_name": "Demo Parent", "relation": "mother",
                                                            "phone_last4": "6789", "guardian_id": gid}).json()["id"]
    nothing = o.post(f"/api/v1/students/{child}/pickups", json={"full_name": "Neighbour", "relation": "neighbour"}).json()["id"]

    def verify(p, phone):
        r = g.post(V, json={"student_id": child, "pickup_id": p, "phone_last4": phone})
        assert r.status_code == 200
        return r.json()

    assert verify(pid, "6789")["allowed"] is True
    assert verify(pid, None) == {"allowed": False, "reason": "identity_unverified", "action": "escalate_to_office"}
    assert verify(nothing, "1234") == {"allowed": False, "reason": "identity_unverifiable", "action": "escalate_to_office"}
    try:  # a custody restriction on the guardian link stops the pickup even though the pickup entry is still valid
        owner_db.execute(text("UPDATE guardian_student SET can_view = false WHERE guardian_id = :g AND student_id = :s"),
                         {"g": gid, "s": child})
        owner_db.commit()
        assert verify(pid, "6789") == {"allowed": False, "reason": "guardian_link_inactive", "action": "escalate_to_office"}
        owner_db.execute(text("UPDATE guardian_student SET can_view = true, valid_to = :d WHERE guardian_id = :g AND "
                              "student_id = :s"), {"g": gid, "s": child, "d": institution_today() - timedelta(days=1)})
        owner_db.commit()
        assert verify(pid, "6789")["reason"] == "guardian_link_inactive"
    finally:
        owner_db.execute(text("UPDATE guardian_student SET can_view = true, valid_to = NULL WHERE guardian_id = :g AND "
                              "student_id = :s"), {"g": gid, "s": child})
        owner_db.commit()
    assert verify(pid, "6789")["allowed"] is True
    owner_db.rollback()
    denied = owner_db.execute(text("SELECT count(*) FROM gate_log WHERE subject_id = :s AND outcome = 'denied' "
                                   "AND reason IN ('identity_unverified', 'identity_unverifiable', 'guardian_link_inactive')"),
                              {"s": child}).scalar()
    assert denied >= 4
