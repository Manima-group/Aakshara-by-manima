"""Enquiry-to-enrolment CRM (V4-06.01.01-03, V4-06.02.01/03): every enquiry source is captured with campaign attribution
and consent; counsellors are assigned only from the counsellor role and act only on their own or unassigned leads;
visits, interviews and follow-ups are recorded; lost needs a reason and waitlisted is a stage; stage changes and seat
capacity changes are audited, capacity cannot drop below committed seats and needs approver permission.
Synthetic data only."""
from __future__ import annotations

from sqlalchemy import text

from .w4_support import add_member, user_id

L = "/api/v1/admissions"


def test_enquiries_counsellors_follow_ups_and_lost_reasons(login, owner_db):
    o = login("owner@school-a.example")
    c = login("admissions@school-a.example")
    add_member(owner_db, "school-a", "admissions2@school-a.example", "admission_counsellor")
    c2 = login("admissions2@school-a.example", mfa=False)
    ids = {}
    for src in ("website", "walk_in", "phone", "referral", "campaign", "messaging"):
        r = c.post(f"{L}/leads", json={"source": src, "contact_name": f"Enquirer {src}", "student_name": f"Child {src}",
                                       "consent_contact": src != "phone"})
        assert r.status_code == 201, (src, r.text)
        ids[src] = r.json()["id"]
    assert c.post(f"{L}/leads", json={"source": "billboard", "contact_name": "X Y", "student_name": "Z W"}).status_code == 422
    row = owner_db.execute(text("SELECT source, consent_contact FROM adm_lead WHERE id = :i"), {"i": ids["phone"]}).one()
    assert row == ("phone", False)
    owner_db.rollback()

    lead = ids["walk_in"]
    teacher_id = str(user_id(owner_db, "teacher@school-a.example"))
    assert o.post(f"{L}/leads/{lead}/assign", json={"counsellor_user_id": teacher_id}).json()["error"]["code"] == \
        "not_counsellor"
    c1_id = str(user_id(owner_db, "admissions@school-a.example"))
    assert o.post(f"{L}/leads/{lead}/assign", json={"counsellor_user_id": c1_id}).status_code == 200
    # another counsellor can neither see nor act on a lead assigned to someone else
    assert all(x["id"] != lead for x in c2.get(f"{L}/leads").json())
    assert c2.post(f"{L}/leads/{lead}/activities", json={"kind": "note", "note": "poaching"}).status_code == 404
    for kind in ("call", "visit", "interview"):
        assert c.post(f"{L}/leads/{lead}/activities", json={"kind": kind, "note": f"{kind} done"}).status_code == 201
    assert c.post(f"{L}/leads/{lead}/activities", json={"kind": "follow_up", "scheduled_at": "2027-01-10T10:00:00+05:30",
                                                         "stage": "contacted"}).status_code == 201
    r = c.post(f"{L}/leads/{lead}/activities", json={"kind": "note", "stage": "lost"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "lost_reason_required"
    w = c.post(f"{L}/leads/{ids['website']}/activities", json={"kind": "note", "stage": "waitlisted"})
    assert w.status_code == 422 and w.json()["error"]["code"] == "waitlist_reason_required"
    assert c.post(f"{L}/leads/{ids['website']}/activities", json={"kind": "note", "stage": "waitlisted",
                                                                  "lost_reason": "Class full"}).status_code == 201
    assert c.post(f"{L}/leads/{lead}/activities", json={"kind": "note", "stage": "lost",
                                                         "lost_reason": "Chose a school nearer home"}).status_code == 201
    row = owner_db.execute(text("SELECT stage, lost_reason, next_follow_up IS NOT NULL FROM adm_lead WHERE id = :i"),
                           {"i": lead}).one()
    assert row == ("lost", "Chose a school nearer home", True)
    n = owner_db.execute(text("SELECT count(*) FROM adm_lead_activity WHERE lead_id = :i"), {"i": lead}).scalar()
    assert n == 5  # the refused "lost" without a reason left no activity
    stages = owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action = 'lead.stage' AND target_id = :i"),
                              {"i": lead}).scalar()
    assert stages == 2
    fun = o.get(f"{L}/funnel").json()
    assert fun["leads_by_stage"].get("waitlisted", 0) >= 1 and fun["definition"]


def test_seat_capacity_changes_need_approver_and_never_undercut_commitments(login, owner_db):
    o = login("owner@school-a.example")
    c = login("admissions@school-a.example")
    pools = o.get(f"{L}/seat-pools").json()
    pool = pools[0] if isinstance(pools, list) else pools["items"][0]
    pid = pool["id"]
    row = owner_db.execute(text("SELECT capacity, reserved + filled, rules_version FROM adm_seat_pool WHERE id = :p"),
                           {"p": pid}).one()
    cap, committed, ver = row
    owner_db.rollback()
    assert c.post(f"{L}/seat-pools/{pid}/capacity", json={"capacity": cap + 5, "reason": "More rooms"}).status_code == 403
    if committed > 0:
        r = o.post(f"{L}/seat-pools/{pid}/capacity", json={"capacity": committed - 1, "reason": "Fewer rooms"})
        assert r.json()["error"]["code"] == "capacity_below_committed"
    r = o.post(f"{L}/seat-pools/{pid}/capacity", json={"capacity": cap + 5, "reason": "New classroom block opened"})
    assert r.status_code == 200, r.text
    try:
        v2 = owner_db.execute(text("SELECT rules_version FROM adm_seat_pool WHERE id = :p"), {"p": pid}).scalar()
        assert v2 == ver + 1  # selection rules are versioned on every capacity change
        n = owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action = 'seat_pool.capacity' "
                                  "AND target_id = :p"), {"p": pid}).scalar()
        assert n >= 1
    finally:
        o.post(f"{L}/seat-pools/{pid}/capacity", json={"capacity": cap, "reason": "Restore test capacity"})
