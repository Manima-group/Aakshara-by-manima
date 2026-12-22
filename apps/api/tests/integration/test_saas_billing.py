"""Manima SaaS billing acceptance (V4-05.03, V4-05.05, A-02.03, A-13.05.03).

Each test onboards its own synthetic tenant so lifecycle changes never touch the demo tenants' state.
"""
from __future__ import annotations

import io
import json
import uuid
import zipfile
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from aakshara.db import scoped_session
from aakshara.modules.billing import service as billing
from aakshara.modules.finance.providers import SandboxProvider, resolve_secret


def _onboard(login, *, trial_days=0, plan="pathashala-starter", edition="school"):
    po = login("owner@manima.example", portal="platform")
    slug = f"saas-{uuid.uuid4().hex[:8]}"
    r = po.post("/api/v1/platform/tenants", json={
        "slug": slug, "name": f"Synthetic {slug}", "edition": edition, "plan_code": plan, "trial_days": trial_days,
        "campuses": [{"code": "MAIN", "name": "Main"}], "owner_email": f"owner@{slug}.example", "owner_name": "Synthetic Owner"})
    assert r.status_code == 201, r.text
    return po, r.json()["id"]


def _sub(owner_db, tid):
    return owner_db.execute(text("SELECT id, status, plan_version_id, quantity, scheduled_plan_version_id, cancel_at "
                                 "FROM subscription WHERE tenant_id = :t"), {"t": tid}).mappings().one()


def owner_lifecycle(tid):
    with scoped_session(platform=True) as db:
        return db.execute(text("SELECT lifecycle FROM tenant WHERE id = :t"), {"t": tid}).scalar()


def _run(now=None):
    with scoped_session(platform=True) as db:
        return billing.run_lifecycle(db, now=now)


def _webhook(app, typ, invoice, amount, payment_id=None, currency="INR"):
    raw = json.dumps({"id": f"evt_{uuid.uuid4().hex[:10]}", "type": typ,
                      "data": {"invoice_number": invoice, "payment_id": payment_id or f"pay_{uuid.uuid4().hex[:8]}",
                               "amount_minor": amount, "currency": currency}}).encode()
    sig = SandboxProvider.sign(resolve_secret("sandbox", "manima-saas", None), raw)
    r = TestClient(app).post("/api/v1/webhooks/saas-billing/sandbox", content=raw, headers={"X-Aakshara-Signature": sig})
    assert r.status_code == 200, r.text
    return r.json()["status"], raw, sig


def _invoice(owner_db, number):
    return owner_db.execute(text("SELECT status, total_minor, paid_minor, credited_minor FROM saas_invoice WHERE number = :n"),
                            {"n": number}).mappings().one()


def test_trial_expiry_grace_failed_payment_suspension_and_reactivation(app, login, owner_db):
    po, tid = _onboard(login, trial_days=0)
    bill = login("billing@manima.example", portal="platform")
    _run()
    assert _sub(owner_db, tid)["status"] == "grace" and owner_lifecycle(tid) == "grace"

    inv = bill.post(f"/api/v1/platform/tenants/{tid}/invoices")
    assert inv.status_code == 201, inv.text
    number, total = inv.json()["number"], inv.json()["total_minor"]
    assert number.startswith("MAN-INV-") and total > 0

    # A failed provider payment never implies paid status.
    status, _, _ = _webhook(app, "payment.failed", number, total)
    assert status == "ignored"
    assert _invoice(owner_db, number)["status"] == "issued"
    assert _sub(owner_db, tid)["status"] == "grace"

    # Grace runs out: suspended. Core features stay on, optional ones become suspended.
    owner_db.execute(text("UPDATE subscription SET grace_ends_at = now() - interval '1 minute' WHERE tenant_id = :t"), {"t": tid})
    owner_db.commit()
    _run()
    assert _sub(owner_db, tid)["status"] == "suspended" and owner_lifecycle(tid) == "suspended"
    ent = {e["key"]: e for e in po.get(f"/api/v1/platform/tenants/{tid}/entitlements").json()["features"]}
    assert ent["core.export"]["state"] == "enabled" and ent["saas.subscription"]["state"] == "enabled"
    assert ent["academics.attendance"]["state"] == "suspended"

    # Amount mismatch is flagged and does not pay; the duplicate delivery is a no-op.
    status, raw, sig = _webhook(app, "payment.captured", number, total + 1)
    assert status == "flagged"
    again = TestClient(app).post("/api/v1/webhooks/saas-billing/sandbox", content=raw, headers={"X-Aakshara-Signature": sig})
    assert again.json()["status"] == "duplicate"
    assert _invoice(owner_db, number)["paid_minor"] == 0

    # Verified captured payment settles the invoice, issues a Manima receipt and reactivates the tenant.
    pid = f"pay_{uuid.uuid4().hex[:8]}"
    assert _webhook(app, "payment.captured", number, total, payment_id=pid)[0] == "processed"
    assert _webhook(app, "payment.captured", number, total, payment_id=pid)[0] == "duplicate_payment"
    inv_row = _invoice(owner_db, number)
    assert inv_row["status"] == "paid" and inv_row["paid_minor"] == total
    assert _sub(owner_db, tid)["status"] == "active" and owner_lifecycle(tid) == "active"
    rct = owner_db.execute(text("SELECT p.receipt_number FROM saas_payment p JOIN saas_invoice i ON i.id = p.invoice_id "
                                "WHERE i.number = :n"), {"n": number}).scalars().all()
    assert len(rct) == 1 and rct[0].startswith("MAN-RCT-")


def test_overdue_recurring_invoice_moves_active_customer_to_grace(login, owner_db):
    _, tid = _onboard(login, trial_days=30)
    owner_db.execute(text("UPDATE subscription SET status = 'active' WHERE tenant_id = :t"), {"t": tid})
    owner_db.execute(text("UPDATE tenant SET lifecycle = 'active' WHERE id = :t"), {"t": tid})
    owner_db.commit()
    bill = login("billing@manima.example", portal="platform")
    number = bill.post(f"/api/v1/platform/tenants/{tid}/invoices").json()["number"]
    _run()
    assert _sub(owner_db, tid)["status"] == "active", "not yet due"
    owner_db.execute(text("UPDATE saas_invoice SET due_at = now() - interval '1 day' WHERE number = :n"), {"n": number})
    owner_db.commit()
    _run()
    assert _sub(owner_db, tid)["status"] == "grace" and owner_lifecycle(tid) == "grace"
    assert _invoice(owner_db, number)["status"] == "issued"


def test_upgrade_preview_confirmation_and_scheduled_downgrade(login, owner_db):
    _, tid = _onboard(login, trial_days=30)
    owner_db.execute(text("UPDATE subscription SET status = 'active', quantity = 100 WHERE tenant_id = :t"), {"t": tid})
    owner_db.commit()
    plans = {p["code"]: p for p in login("owner@manima.example", portal="platform").get("/api/v1/platform/plans").json()}
    starter = _sub(owner_db, tid)["plan_version_id"]
    growth = next(v["id"] for v in plans["pathashala-growth"]["versions"] if v["status"] == "active")
    bill = login("billing@manima.example", portal="platform")
    url = f"/api/v1/platform/tenants/{tid}/subscription/plan-change"

    prev = bill.post(url, json={"plan_version_id": growth})
    assert prev.status_code == 200, prev.text
    p = prev.json()["preview"]
    assert p["upgrade"] is True and p["net_minor"] > 0 and p["charge_new_minor"] - p["credit_unused_minor"] == p["net_minor"]
    assert str(_sub(owner_db, tid)["plan_version_id"]) == str(starter), "preview changes nothing"

    stale = bill.post(url, json={"plan_version_id": growth, "confirm_net_minor": p["net_minor"] + 1})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "proration_changed"
    # Proration is time-based; preview again right before confirming.
    p = bill.post(url, json={"plan_version_id": growth}).json()["preview"]
    done = bill.post(url, json={"plan_version_id": growth, "confirm_net_minor": p["net_minor"]})
    if done.status_code == 409:  # a second ticked over between preview and confirm
        p = done.json()["error"]["details"]
        done = bill.post(url, json={"plan_version_id": growth, "confirm_net_minor": p["net_minor"]})
    assert done.status_code == 200, done.text
    assert done.json()["applied"] == "immediately" and done.json()["invoice"].startswith("MAN-INV-")
    assert str(_sub(owner_db, tid)["plan_version_id"]) == str(growth)
    pr = owner_db.execute(text("SELECT kind, total_minor FROM saas_invoice WHERE number = :n"), {"n": done.json()["invoice"]}).one()
    assert pr.kind == "proration" and pr.total_minor == p["net_minor"]

    # Downgrade back to starter is scheduled for period end, not applied now.
    p2 = bill.post(url, json={"plan_version_id": str(starter)}).json()["preview"]
    assert p2["upgrade"] is False
    dn = bill.post(url, json={"plan_version_id": str(starter), "confirm_net_minor": p2["net_minor"]})
    if dn.status_code == 409:
        dn = bill.post(url, json={"plan_version_id": str(starter), "confirm_net_minor": dn.json()["error"]["details"]["net_minor"]})
    assert dn.json()["applied"] == "scheduled"
    s = _sub(owner_db, tid)
    assert str(s["plan_version_id"]) == str(growth) and str(s["scheduled_plan_version_id"]) == str(starter)
    period_end = owner_db.execute(text("SELECT current_period_end FROM subscription WHERE tenant_id = :t"), {"t": tid}).scalar()
    _run(now=period_end - timedelta(seconds=1))
    assert str(_sub(owner_db, tid)["plan_version_id"]) == str(growth)
    owner_db.execute(text("UPDATE subscription SET scheduled_change_at = now() - interval '1 second' WHERE tenant_id = :t"), {"t": tid})
    owner_db.commit()
    _run()
    s = _sub(owner_db, tid)
    assert str(s["plan_version_id"]) == str(starter) and s["scheduled_plan_version_id"] is None
    audits = owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action = 'saas.plan_changed' AND target_id = :s"),
                              {"s": str(s["id"])}).scalar()
    assert audits == 2


def test_discount_credit_note_keeps_invoice_number_and_needs_reverse_permission(login, owner_db):
    _, tid = _onboard(login, trial_days=30)
    bill = login("billing@manima.example", portal="platform")
    number = bill.post(f"/api/v1/platform/tenants/{tid}/invoices").json()["number"]
    total = _invoice(owner_db, number)["total_minor"]
    op = login("operator@manima.example", portal="platform")
    denied = op.post(f"/api/v1/platform/billing/invoices/{number}/credit-notes", json={"amount_minor": 100, "reason": "discount"})
    assert denied.status_code == 403
    over = bill.post(f"/api/v1/platform/billing/invoices/{number}/credit-notes", json={"amount_minor": total + 1, "reason": "too much"})
    assert over.status_code == 422 and over.json()["error"]["code"] == "credit_exceeds_outstanding"
    cn = bill.post(f"/api/v1/platform/billing/invoices/{number}/credit-notes", json={"amount_minor": 500, "reason": "agreed discount"})
    assert cn.status_code == 201 and cn.json()["number"].startswith("MAN-CN-")
    row = _invoice(owner_db, number)
    assert row["credited_minor"] == 500 and row["total_minor"] == total and row["status"] == "issued"
    # Ledger: SaaS journal balances and never touches the student-fee journal tables.
    with scoped_session(platform=True) as db:
        bal = db.execute(text("SELECT sum(debit_minor) - sum(credit_minor) FROM saas_ledger_entry WHERE tenant_id = :t"),
                         {"t": tid}).scalar()
        refs = db.execute(text("SELECT DISTINCT journal_ref FROM saas_ledger_entry WHERE tenant_id = :t"), {"t": tid}).scalars().all()
    assert bal == 0 and {r.split(":")[0] for r in refs} == {"inv", "cn"}
    fee_journals = owner_db.execute(text("SELECT count(*) FROM journal WHERE tenant_id = :t"), {"t": tid}).scalar()
    assert fee_journals == 0
    assert owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action = 'saas.credit_note'"
                                 " AND after->>'credit_note' = :c"), {"c": cn.json()["number"]}).scalar() == 1


def test_cancellation_at_period_end_and_metrics(login, owner_db):
    _, tid = _onboard(login, trial_days=30)
    owner_db.execute(text("UPDATE subscription SET status = 'active' WHERE tenant_id = :t"), {"t": tid})
    owner_db.commit()
    bill = login("billing@manima.example", portal="platform")
    before = bill.get("/api/v1/platform/billing/metrics").json()
    r = bill.post(f"/api/v1/platform/tenants/{tid}/subscription/cancel", json={"reason": "customer chose not to renew"})
    assert r.status_code == 200, r.text
    assert _sub(owner_db, tid)["status"] == "active", "cancellation is scheduled, not immediate"
    _run()
    assert _sub(owner_db, tid)["status"] == "active"
    owner_db.execute(text("UPDATE subscription SET cancel_at = now() - interval '1 second' WHERE tenant_id = :t"), {"t": tid})
    owner_db.commit()
    _run()
    assert _sub(owner_db, tid)["status"] == "cancelled" and owner_lifecycle(tid) == "cancelled"
    after = bill.get("/api/v1/platform/billing/metrics").json()
    assert after["cancelled_subscriptions"] == before["cancelled_subscriptions"] + 1
    assert after["mrr_minor"] < before["mrr_minor"] and after["arr_minor"] == after["mrr_minor"] * 12
    again = bill.post(f"/api/v1/platform/tenants/{tid}/subscription/cancel", json={"reason": "second attempt"})
    assert again.status_code == 409


def test_suspended_institution_keeps_export_subscription_and_finance_history(login, owner_db):
    po = login("owner@manima.example", portal="platform")
    tid = str(owner_db.execute(text("SELECT id FROM tenant WHERE slug = 'school-b'")).scalar())
    other = str(owner_db.execute(text("SELECT id FROM tenant WHERE slug = 'school-a'")).scalar())
    set_lc = lambda lc: po.post(f"/api/v1/platform/tenants/{tid}/lifecycle", json={"lifecycle": lc, "reason": "acceptance test"})  # noqa: E731
    assert set_lc("suspended").status_code == 200
    try:
        owner = login("owner@school-b.example")
        sub = owner.get("/api/v1/institution/subscription")
        assert sub.status_code == 200 and sub.json()["lifecycle"] == "suspended"
        exp = owner.get("/api/v1/institution/data-export")
        assert exp.status_code == 200 and exp.headers["content-type"] == "application/zip"
        zf = zipfile.ZipFile(io.BytesIO(exp.content))
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["tenant_id"] == tid and manifest["tables"]["student"]["rows"] > 0
        students = zf.read("student.csv").decode().splitlines()
        tcol = students[0].split(",").index("tenant_id")
        assert {ln.split(",")[tcol] for ln in students[1:]} == {tid} and other not in exp.content.decode("latin-1")
        assert "verification_token" not in zf.read("receipt.csv").decode().splitlines()[0]
        # Optional modules are suspended, finance history stays readable.
        lms = owner.get("/api/v1/lms/courses")
        assert lms.status_code == 403 and lms.json()["error"]["details"]["state"] == "suspended"
        acc = login("accounts@school-b.example")
        assert acc.get("/api/v1/finance/dues").status_code == 200
        # Export needs the explicit permission, not just a login.
        assert login("teacher@school-b.example", mfa=False).get("/api/v1/institution/data-export").status_code == 403
        assert owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action = 'tenant.data_exported' AND tenant_id = :t"),
                                {"t": tid}).scalar() >= 1
    finally:
        assert set_lc("active").status_code == 200


def test_customer_sees_only_its_own_manima_invoices(login, owner_db):
    bill = login("billing@manima.example", portal="platform")
    a = str(owner_db.execute(text("SELECT id FROM tenant WHERE slug = 'school-a'")).scalar())
    b = str(owner_db.execute(text("SELECT id FROM tenant WHERE slug = 'school-b'")).scalar())
    na = bill.post(f"/api/v1/platform/tenants/{a}/invoices").json()["number"]
    nb = bill.post(f"/api/v1/platform/tenants/{b}/invoices").json()["number"]
    try:
        view = login("owner@school-a.example").get("/api/v1/institution/subscription").json()
        numbers = {i["number"] for i in view["invoices"]}
        assert na in numbers and nb not in numbers
        mine = next(i for i in view["invoices"] if i["number"] == na)
        assert mine["issuer"] == "Manima AI-Tech Solutions" and mine["lines"] and mine["outstanding_minor"] == mine["total_minor"]
        # Not a school fee receipt: nothing lands in the institution's own fee invoices.
        assert owner_db.execute(text("SELECT count(*) FROM fee_invoice WHERE number = :n"), {"n": na}).scalar() == 0
    finally:
        # Void the synthetic invoices so demo tenants are not left owing (keeps the lifecycle job neutral).
        for n in (na, nb):
            total = _invoice(owner_db, n)["total_minor"]
            bill.post(f"/api/v1/platform/billing/invoices/{n}/credit-notes", json={"amount_minor": total, "reason": "test cleanup"})


def test_platform_catalog_and_saas_children_are_protected_by_rls():
    with scoped_session(platform=True) as db:
        t = dict(db.execute(text("SELECT slug, id FROM tenant")).all())
        lines_total = db.execute(text("SELECT count(*) FROM saas_invoice_line")).scalar()
    with scoped_session(tenant_id=t["school-a"]) as db:
        # Catalog is readable (the resolver needs it) but child rows are limited to the tenant's own invoices.
        assert db.execute(text("SELECT count(*) FROM plan_feature")).scalar() > 0
        foreign = db.execute(text("SELECT count(*) FROM saas_invoice_line l JOIN saas_invoice i ON i.id = l.invoice_id "
                                  "WHERE i.tenant_id <> :t"), {"t": t["school-a"]}).scalar()
        unjoined = db.execute(text("SELECT count(*) FROM saas_invoice_line")).scalar()
        assert foreign == 0 and unjoined <= lines_total
        for tbl in ("saas_payment", "saas_credit_note"):
            n = db.execute(text(f"SELECT count(*) FROM {tbl} x WHERE x.invoice_id NOT IN (SELECT id FROM saas_invoice)")).scalar()
            assert n == 0
        assert db.execute(text("SELECT count(*) FROM saas_provider_event")).scalar() == 0
        assert db.execute(text("SELECT count(*) FROM platform_sequence")).scalar() == 0
    for stmt in ("UPDATE plan_version SET price_minor = 0", "DELETE FROM platform_feature_block",
                 "DELETE FROM plan_feature", "UPDATE feature_definition SET core = true"):
        with scoped_session(tenant_id=t["school-a"]) as db:
            assert db.execute(text(stmt)).rowcount == 0, stmt
    with pytest.raises(Exception, match="row-level security"):
        with scoped_session(tenant_id=t["school-a"]) as db:
            db.execute(text("INSERT INTO plan_feature (plan_version_id, feature_key, addon) "
                            "SELECT id, 'campus.gps', false FROM plan_version LIMIT 1"))
