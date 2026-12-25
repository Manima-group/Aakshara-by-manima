"""Events (V4-17.04.01): guardian consent is recorded before a permission-slip event confirms a seat or charges a
fee; an event fee reaches finance as a real invoice (it used to dead-letter); cancelling the event cancels what is
unpaid and opens a refund request for what was collected, never refunding by itself. Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from aakshara.core.outbox import dispatch_tenant

from .w4_support import children_of, set_features, students, tenant_id

CP, F = "/api/v1/campus", "/api/v1/finance"


def _charge_line(owner_db, reg_id):
    owner_db.rollback()
    return owner_db.execute(text(
        "SELECT l.id::text, l.amount_minor, l.paid_minor, l.status, l.fee_head, i.number FROM fee_invoice_line l "
        "JOIN fee_invoice i ON i.id = l.invoice_id WHERE i.provenance->'source'->>'id' = :r"), {"r": reg_id}).one_or_none()


def test_consent_charge_and_cancellation_refund(login, owner_db):
    set_features(login, "school-a", {"campus.events": "on"})
    tid = tenant_id(owner_db, "school-a")
    o, g = login("owner@school-a.example"), login("parent@school-a.example", mfa=False)
    kid = children_of(owner_db, "school-a", "parent@school-a.example")[0]
    other = next(s for s in students(owner_db, "school-a", 12) if s != kid)
    ev = o.post(f"{CP}/events", json={"title": f"Zoo trip {uuid.uuid4().hex[:4]}", "capacity": 3, "fee_minor": 45000,
                                      "requires_permission": True,
                                      "starts_at": (datetime.now(UTC) + timedelta(days=12)).isoformat()}).json()

    # staff registration holds a seat but waits for the guardian; nothing is billed yet
    r = o.post(f"{CP}/events/{ev['id']}/registrations", json={"student_id": kid}).json()
    assert r["status"] == "awaiting_consent" and r["consent_status"] == "pending"
    dispatch_tenant(tid)
    assert _charge_line(owner_db, r["id"]) is None
    row = next(x for x in g.get(f"{CP}/events/{ev['id']}/registrations").json() if x["id"] == r["id"])
    assert row["can_consent"] and len(g.get(f"{CP}/events/{ev['id']}/registrations").json()) == 1  # own child only
    fam = next(x for x in g.get(f"{CP}/events/for-student/{kid}").json() if x["id"] == ev["id"])
    assert fam["registration"]["can_consent"] and fam["fee_minor"] == 45000 and fam["requires_permission"]
    assert g.get(f"{CP}/events/for-student/{other}").status_code == 404
    assert o.post(f"{CP}/events/{ev['id']}/registrations/{r['id']}/consent",
                  json={"decision": "give"}).json()["error"]["code"] == "guardian_only"
    c = g.post(f"{CP}/events/{ev['id']}/registrations/{r['id']}/consent", json={"decision": "give"}).json()
    assert c["status"] == "registered" and c["consent_status"] == "given"
    assert g.post(f"{CP}/events/{ev['id']}/registrations/{r['id']}/consent",
                  json={"decision": "give"}).json()["error"]["code"] == "invalid_state"
    owner_db.rollback()
    assert owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action = 'event.consent_given' AND "
                                 "target_id = :r"), {"r": r["id"]}).scalar() == 1

    dispatch_tenant(tid)
    line_id, amount, paid, status, head, number = _charge_line(owner_db, r["id"])
    assert amount == 45000 and paid == 0 and status == "open" and head == "MISC" and number.startswith("CHG-")

    # a second, staff-registered child whose fee stays unpaid
    r2 = o.post(f"{CP}/events/{ev['id']}/registrations", json={"student_id": other}).json()
    assert r2["status"] == "awaiting_consent"
    assert g.post(f"{CP}/events/{ev['id']}/registrations/{r2['id']}/consent",
                  json={"decision": "give"}).status_code == 404  # not this guardian's child

    # the cashier collects the first child's event fee against that line
    cashier, acc = login("cashier@school-a.example"), login("accounts@school-a.example")
    cur = cashier.get(f"{F}/shifts/current").json()
    shift = cur if (cur and cur.get("id")) else cashier.post(f"{F}/shifts", json={"opening_float_minor": 0}).json()
    try:
        p = cashier.post(f"{F}/collections", json={"student_id": kid, "tenders": [{"mode": "cash", "amount_minor": 45000}],
                                                   "allocations": [{"invoice_line_id": line_id, "amount_minor": 45000}]},
                         headers={"Idempotency-Key": uuid.uuid4().hex})
        assert p.status_code == 201, p.text
    finally:
        cashier.post(f"{F}/shifts/{shift['id']}/close", json={"counted_cash_minor": 45000})
        acc.post(f"{F}/shifts/{shift['id']}/approve")

    cancel = o.post(f"{CP}/events/{ev['id']}/cancel", json={"reason": "Zoo closed for repairs"})
    assert cancel.status_code == 200 and cancel.json()["charges_cancelled"] == 1, cancel.text  # r2 was never charged
    dispatch_tenant(tid)
    dispatch_tenant(tid)
    _, _, paid, status, _, _ = _charge_line(owner_db, r["id"])
    assert paid == 45000 and status == "paid"  # money is not moved back automatically
    item = owner_db.execute(text("SELECT amount_minor, payload FROM work_item WHERE source_topic = 'finance.refund_requested' "
                                 "AND payload->>'invoice_line_id' = :l"), {"l": line_id}).one()
    assert item[0] == 45000 and item[1]["invoice_number"] == number and "Zoo closed" in item[1]["reason"]
    regs = o.get(f"{CP}/events/{ev['id']}/registrations").json()
    assert {x["status"] for x in regs} == {"cancelled"}


def test_unpaid_event_fee_is_cancelled_with_a_reversing_journal(login, owner_db):
    set_features(login, "school-a", {"campus.events": "on"})
    tid = tenant_id(owner_db, "school-a")
    o = login("owner@school-a.example")
    kid = students(owner_db, "school-a", 14)[-1]
    ev = o.post(f"{CP}/events", json={"title": f"Quiz night {uuid.uuid4().hex[:4]}", "capacity": 5, "fee_minor": 12000,
                                      "starts_at": (datetime.now(UTC) + timedelta(days=5)).isoformat()}).json()
    r = o.post(f"{CP}/events/{ev['id']}/registrations", json={"student_id": kid}).json()
    assert r["status"] == "registered" and r["consent_status"] == "not_needed"
    dispatch_tenant(tid)
    line_id, *_ = _charge_line(owner_db, r["id"])
    before = o.get(f"{F}/students/{kid}/balance").json()["due_minor"]
    assert o.post(f"{CP}/events/{ev['id']}/cancel", json={"reason": "Not enough teams"}).status_code == 200
    dispatch_tenant(tid)
    _, _, paid, status, _, _ = _charge_line(owner_db, r["id"])
    assert status == "cancelled" and paid == 0
    assert o.get(f"{F}/students/{kid}/balance").json()["due_minor"] == before - 12000
    j = owner_db.execute(text("SELECT count(*) FROM journal WHERE ref = :r"), {"r": f"chgcancel:{line_id}"}).scalar()
    assert j == 1
    assert owner_db.execute(text("SELECT count(*) FROM work_item WHERE source_topic = 'finance.refund_requested' AND "
                                 "payload->>'invoice_line_id' = :l"), {"l": line_id}).scalar() == 0


def test_module_charges_in_the_shape_modules_send_become_invoices(owner_db):
    """Hostel damage, library fines and canteen sales send {fee_head_code, source} (older ones without source_key);
    each must become exactly one invoice instead of dead-lettering."""
    from .test_w1_finance import _emit
    tid = tenant_id(owner_db, "school-a")
    kid = students(owner_db, "school-a", 3)[-1]
    srcs = []
    for head, typ in (("HOSTEL_DAMAGE", "hostel_allocation"), ("LIBRARY_FINE", "library_loan"), ("CANTEEN", "pos_order")):
        sid = str(uuid.uuid4())
        srcs.append(sid)
        payload = {"student_id": kid, "fee_head_code": head, "amount_minor": 2500, "currency": "INR",
                   "reason": f"{head.title()} (synthetic)", "source": {"type": typ, "id": sid}}
        _emit(owner_db, tid, "finance.charge_requested", payload)
        _emit(owner_db, tid, "finance.charge_requested", payload)  # retried delivery
    owner_db.rollback()
    rows = owner_db.execute(text("SELECT i.provenance->'source'->>'id', l.amount_minor, l.description FROM fee_invoice i "
                                 "JOIN fee_invoice_line l ON l.invoice_id = i.id WHERE i.provenance->'source'->>'id' = ANY(:s)"),
                            {"s": srcs}).all()
    assert sorted(r[0] for r in rows) == sorted(srcs) and all(r[1] == 2500 for r in rows)
    assert owner_db.execute(text("SELECT count(*) FROM outbox_event WHERE topic = 'finance.charge_requested' AND "
                                 "status = 'dead' AND payload->'source'->>'id' = ANY(:s)"), {"s": srcs}).scalar() == 0
