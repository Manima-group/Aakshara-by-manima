"""Canteen meal plans (V4-16.03.01, D-MEAL-01): a meal plan is billed to the family's account through finance; the
counter serves one token per student, meal and day only while a plan covers it, showing recorded allergens; a
cancelled plan stops tokens and cancels the unpaid charge; the day close compares cash sales with cash counted and
then takes no more sales or tokens for that counter. Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import text

from aakshara.core.clock import institution_today

from .w4_support import add_member, children_of, set_features, tenant_id

C = "/api/v1/campus/canteen"


def test_meal_plan_billing_tokens_cancel_and_day_close(login, owner_db):
    from aakshara.core.outbox import dispatch_tenant

    set_features(login, "school-a", {"campus.inventory": "on", "campus.canteen": "on"})
    add_member(owner_db, "school-a", "store@school-a.example", "store_manager")
    tid = tenant_id(owner_db, "school-a")
    owner, sm = login("owner@school-a.example"), login("store@school-a.example")
    kid = children_of(owner_db, "school-a", "parent@school-a.example")[0]
    owner_db.rollback()
    campus = str(owner_db.execute(text("SELECT campus_id FROM student WHERE id=:s"), {"s": kid}).scalar())
    owner_db.execute(text("INSERT INTO student_allergy (id, tenant_id, student_id, allergen, severity, created_at) "
                          "VALUES (gen_random_uuid(), :t, :s, 'peanut', 'severe', now()) ON CONFLICT DO NOTHING"),
                     {"t": tid, "s": kid})
    owner_db.commit()
    today = institution_today()
    code = f"LUNCH-{uuid.uuid4().hex[:6].upper()}"
    plan = owner.post(f"{C}/meal-plans", json={"code": code, "name": "Lunch, synthetic term", "meal": "lunch",
                                                "price_minor": 450000, "valid_from": (today - timedelta(days=1)).isoformat(),
                                                "valid_to": (today + timedelta(days=60)).isoformat()})
    assert plan.status_code == 201, plan.text
    pid = plan.json()["id"]
    assert owner.post(f"{C}/meal-plans", json={**plan.json(), "valid_from": today.isoformat(),
                                               "valid_to": today.isoformat()}).status_code == 409

    # no plan yet: the counter refuses a token
    r = sm.post(f"{C}/meal-tokens", json={"student_id": kid, "meal": "lunch", "campus_id": campus})
    assert r.status_code == 409 and r.json()["error"]["code"] == "no_meal_plan", r.text
    sub = owner.post(f"{C}/meal-plans/{pid}/subscriptions", json={"student_id": kid})
    assert sub.status_code == 201 and sub.json()["charged_minor"] == 450000, sub.text
    assert owner.post(f"{C}/meal-plans/{pid}/subscriptions", json={"student_id": kid}).json()["error"]["code"] == "already_subscribed"
    dispatch_tenant(tid)
    owner_db.rollback()
    billed = owner_db.execute(text("SELECT sum(l.amount_minor) FROM fee_invoice_line l JOIN fee_invoice i ON i.id = l.invoice_id "
                                   "WHERE i.provenance::jsonb->>'source_key' = :k"), {"k": f"meal:{sub.json()['id']}"}).scalar()
    assert billed == 450000

    tok = sm.post(f"{C}/meal-tokens", json={"student_id": kid, "meal": "lunch", "campus_id": campus})
    assert tok.status_code == 201, tok.text
    assert tok.json()["allergens"] == ["peanut"] and tok.json()["token_no"] >= 1
    again = sm.post(f"{C}/meal-tokens", json={"student_id": kid, "meal": "lunch", "campus_id": campus})
    assert again.status_code == 409 and again.json()["error"]["code"] == "meal_already_served"
    r = sm.post(f"{C}/meal-tokens", json={"student_id": kid, "meal": "breakfast", "campus_id": campus})
    assert r.json()["error"]["code"] == "no_meal_plan"  # the plan covers lunch only

    # cancelling stops the plan and cancels the unpaid charge in finance
    assert owner.post(f"{C}/meal-subscriptions/{sub.json()['id']}/cancel").json()["status"] == "cancelled"
    dispatch_tenant(tid)
    owner_db.rollback()
    st = owner_db.execute(text("SELECT l.status FROM fee_invoice_line l JOIN fee_invoice i ON i.id = l.invoice_id "
                               "WHERE i.provenance::jsonb->>'source_key' = :k"), {"k": f"meal:{sub.json()['id']}"}).scalar()
    assert st == "cancelled"
    assert any(p["id"] == pid and p["subscribers"] == 0 for p in sm.get(f"{C}/meal-plans").json())

    # day close for this counter: cash difference needs a note; afterwards no more sales or tokens there
    item = sm.post("/api/v1/campus/inventory/items", json={"code": f"TEA-{uuid.uuid4().hex[:6]}", "name": "Tea",
                                                           "category": "canteen", "price_minor": 1500}).json()["id"]
    sm.post(f"/api/v1/campus/inventory/items/{item}/movements", json={"qty": 5, "kind": "receipt", "reason": "Batch"})
    sale = sm.post(f"{C}/orders", headers={"Idempotency-Key": str(uuid.uuid4())},
                   json={"lines": [{"item_id": item, "qty": 2}], "payment_mode": "cash", "campus_id": campus})
    assert sale.status_code == 201, sale.text
    r = login("teacher@school-a.example").post(f"{C}/day-close", json={"campus_id": campus, "cash_counted_minor": 2000})
    assert r.status_code == 403
    r = owner.post(f"{C}/day-close", json={"campus_id": campus, "cash_counted_minor": 2000})
    assert r.status_code == 422 and r.json()["error"]["code"] == "variance_note_required"
    closed = owner.post(f"{C}/day-close", json={"campus_id": campus, "cash_counted_minor": 2000, "note": "Change given short"})
    assert closed.status_code == 201, closed.text
    c = closed.json()
    assert c["cash_expected_minor"] >= 3000 and c["variance_minor"] == 2000 - c["cash_expected_minor"] and c["tokens_served"] >= 1
    late = sm.post(f"{C}/orders", headers={"Idempotency-Key": str(uuid.uuid4())},
                   json={"lines": [{"item_id": item, "qty": 1}], "payment_mode": "cash", "campus_id": campus})
    assert late.status_code == 409 and late.json()["error"]["code"] == "day_closed"
    assert owner.post(f"{C}/day-close", json={"campus_id": campus, "cash_counted_minor": 0, "note": "again"}).status_code == 409
