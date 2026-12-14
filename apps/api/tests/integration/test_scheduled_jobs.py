"""Scheduled jobs run as the runtime role under per-tenant RLS context and respect entitlements."""
from __future__ import annotations

from sqlalchemy import text

from aakshara.workers import jobs

from .w4_support import set_features, tenant_id

C = "/api/v1/connect"


def test_sla_sweep_escalates_only_entitled_tenants_and_is_idempotent(login, owner_db):
    # school-a: helpdesk enabled in plan; overdue ticket gets escalated once
    g = login("parent@school-a.example")
    tid = g.post(f"{C}/tickets", json={"category": "general", "subject": "Bus late", "body": "Details",
                                       "priority": "p3"}).json()["id"]
    # college-c: maintenance on, overdue ticket
    set_features(login, "college-c", {"campus.facilities": "on", "campus.maintenance": "on"})
    mt = login("teacher@college-c.example").post("/api/v1/campus/maintenance/tickets",
                                                 json={"title": "Fan broken", "priority": "p3"}).json()["id"]
    owner_db.execute(text("UPDATE ticket SET sla_due_at = now() - interval '1 hour' WHERE id = :i"), {"i": tid})
    owner_db.execute(text("UPDATE maintenance_ticket SET sla_due_at = now() - interval '1 hour' WHERE id = :i"), {"i": mt})
    owner_db.commit()
    # turn maintenance off for college-c: the sweep must not act on a disabled optional module
    set_features(login, "college-c", {"campus.maintenance": "off"})
    jobs.sla_sweeps()
    assert owner_db.execute(text("SELECT escalated FROM ticket WHERE id = :i"), {"i": tid}).scalar() is True
    assert owner_db.execute(text("SELECT escalated FROM maintenance_ticket WHERE id = :i"), {"i": mt}).scalar() is False
    set_features(login, "college-c", {"campus.maintenance": "on"})
    jobs.sla_sweeps()
    jobs.sla_sweeps()  # idempotent: second run finds nothing new
    assert owner_db.execute(text("SELECT escalated FROM maintenance_ticket WHERE id = :i"), {"i": mt}).scalar() is True
    n = owner_db.execute(text("SELECT count(*) FROM outbox_event WHERE dedupe_key = :k"),
                         {"k": f"maintenance-escalated:{mt}"}).scalar()
    assert n == 1
    row = owner_db.execute(text("SELECT tenant_id FROM outbox_event WHERE dedupe_key = :k"),
                           {"k": f"ticket-escalated:{tid}"}).scalar()
    assert str(row) == str(tenant_id(owner_db, "school-a"))


def test_outbox_dispatch_and_billing_lifecycle_jobs_run_as_runtime_role(owner_db):
    assert "dispatched" in jobs.dispatch_outbox()
    out = jobs.billing_lifecycle()
    assert set(out) >= {"grace", "suspended", "downgraded", "renewed"}
    assert owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action = 'billing.lifecycle.run'")).scalar() >= 1
