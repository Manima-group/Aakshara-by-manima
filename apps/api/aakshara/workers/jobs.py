"""Scheduled jobs (Celery beat or `python -m aakshara.workers.jobs <name>`).

Every job opens its own RLS-scoped transaction as the non-owner runtime role (SEC-01): platform jobs use the
platform context; tenant sweeps iterate active tenants and run each under that tenant's context, re-checking
the tenant's effective entitlements first so a disabled optional module never acts (V4 entitlement rule).
"""
from __future__ import annotations

import logging
import sys
import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from ..core import audit
from ..core.outbox import dispatch_all, emit
from ..db import scoped_session

log = logging.getLogger("aakshara.jobs")
ACTIVE_LIFECYCLES = ("trial", "active", "grace")


def _now() -> datetime:
    return datetime.now(UTC)


def dispatch_outbox() -> dict:
    return {"dispatched": dispatch_all()}


def billing_lifecycle() -> dict:
    from ..modules.billing.service import run_lifecycle

    with scoped_session(platform=True) as db:
        out = run_lifecycle(db)
        audit.record(db, action="billing.lifecycle.run", target_type="job", actor_label="scheduler", after=out)
    return out


def _active_tenants() -> list[uuid.UUID]:
    from ..modules.tenancy.models import Tenant

    with scoped_session(platform=True) as db:
        return list(db.scalars(select(Tenant.id).where(Tenant.lifecycle.in_(ACTIVE_LIFECYCLES))))


def _enabled(db, tenant_id: uuid.UUID, feature: str) -> bool:
    from ..modules.entitlements.resolver import resolve

    eff = resolve(db, tenant_id).get(feature)
    return bool(eff and eff.enabled)


def escalate_helpdesk(tenant_id: uuid.UUID, db) -> int:
    from ..modules.communications.models import Ticket

    rows = db.scalars(select(Ticket).where(Ticket.status.in_(["open", "assigned", "reopened"]),
                                           Ticket.sla_due_at < _now(), Ticket.escalated.is_(False))
                      .with_for_update(skip_locked=True)).all()
    for t in rows:
        t.escalated = True
        emit(db, "connect.notification_requested", f"ticket-escalated:{t.id}",
             {"template": "helpdesk_sla_breach", "ticket_id": str(t.id), "audience": "helpdesk_admins"},
             tenant_id=tenant_id)
    return len(rows)


def escalate_maintenance(tenant_id: uuid.UUID, db) -> int:
    from ..modules.campus.models import MaintenanceTicket

    rows = db.scalars(select(MaintenanceTicket).where(
        MaintenanceTicket.status.in_(("open", "assigned", "in_progress")), MaintenanceTicket.sla_due_at < _now(),
        MaintenanceTicket.escalated.is_(False)).with_for_update(skip_locked=True)).all()
    for t in rows:
        t.escalated = True
        emit(db, "connect.notification_requested", f"maintenance-escalated:{t.id}",
             {"template": "maintenance_sla_breach", "ticket_id": str(t.id), "priority": t.priority,
              "audience": "campus_admins"}, tenant_id=tenant_id)
    return len(rows)


def maintenance_sweep(tenant_id: uuid.UUID, db) -> int:
    """Open preventive/inspection jobs that fell due, then escalate overdue jobs."""
    from ..core.clock import institution_today
    from ..modules.campus.routes_facilities import open_due_plans

    return open_due_plans(db, institution_today()) + escalate_maintenance(tenant_id, db)


SWEEPS = {"connect.helpdesk": escalate_helpdesk, "campus.maintenance": maintenance_sweep}


def sla_sweeps() -> dict:
    out: dict[str, int] = {}
    for tid in _active_tenants():
        with scoped_session(tenant_id=tid) as db:
            for feature, fn in SWEEPS.items():
                if not _enabled(db, tid, feature):
                    continue
                n = fn(tid, db)
                if n:
                    audit.record(db, action=f"{feature}.sla_escalated", target_type="job", actor_label="scheduler",
                                 after={"escalated": n}, tenant_id=tid)
                    out[f"{tid}:{feature}"] = n
    return out


REMINDER_STAGES = (("before", -3), ("on", 0), ("after", 7))  # days relative to the due date


def fee_reminders_for_tenant(tenant_id: uuid.UUID, db) -> int:
    """Aakshara Collect (V4-11.02.07, A-07.05): one reminder per open fee line per stage (3 days before, on the day,
    7 days after), only to the student's linked guardians, through the consent/preference/quiet-hours pipeline.
    Disputed lines and lines under a paused (hardship) plan get nothing. Wording is neutral (no debt pressure)."""
    from datetime import timedelta

    from ..core.clock import institution_today
    from ..modules.finance.models import InstallmentPlan, Invoice, InvoiceLine
    from ..modules.students.models import Student

    today = institution_today()
    paused = select(InstallmentPlan.invoice_id).where(InstallmentPlan.status == "paused")
    n = 0
    for stage, offset in REMINDER_STAGES:
        due_on = today - timedelta(days=offset)
        rows = db.execute(select(InvoiceLine, Student.first_name).join(Invoice, Invoice.id == InvoiceLine.invoice_id)
                          .join(Student, Student.id == InvoiceLine.student_id)
                          .where(InvoiceLine.status == "open", InvoiceLine.disputed.is_(False),
                                 InvoiceLine.due_date == due_on, InvoiceLine.invoice_id.not_in(paused))).all()
        for ln, name in rows:
            if ln.collectible_minor <= 0:
                continue
            emit(db, "connect.notification_requested", f"fee-reminder:{ln.id}:{stage}",
                 {"template": "fee_due", "audience": "guardians", "student_id": str(ln.student_id), "student": name,
                  "amount": f"{ln.currency} {ln.collectible_minor / 100:,.2f}", "due_date": ln.due_date.isoformat(),
                  "stage": stage}, tenant_id=tenant_id)
            n += 1
    return n


def expire_orders_for_tenant(tenant_id: uuid.UUID, db) -> int:
    """Checkout orders past their expiry become `expired` (no receipt, dues unchanged). A capture that still arrives
    later is recorded, because the provider moved real money (A-07.03.01, A-21.05.01)."""
    from ..modules.finance.models import PaymentOrder

    rows = db.scalars(select(PaymentOrder).where(PaymentOrder.status.in_(("created", "pending")),
                                                PaymentOrder.expires_at < _now()).with_for_update(skip_locked=True)).all()
    for o in rows:
        o.status = "expired"
    return len(rows)


def fee_reminders() -> dict:
    out: dict[str, int] = {}
    for tid in _active_tenants():
        with scoped_session(tenant_id=tid) as db:
            if _enabled(db, tid, "finance.pay"):
                expired = expire_orders_for_tenant(tid, db)
                if expired:
                    out[f"{tid}:expired_orders"] = expired
            if not (_enabled(db, tid, "finance.collect") and _enabled(db, tid, "finance.fees")):
                continue
            n = fee_reminders_for_tenant(tid, db)
            if n:
                audit.record(db, action="finance.fee_reminders", target_type="job", actor_label="scheduler",
                             after={"queued": n}, tenant_id=tid)
                out[str(tid)] = n
    return out


JOBS = {"dispatch_outbox": dispatch_outbox, "billing_lifecycle": billing_lifecycle, "sla_sweeps": sla_sweeps,
        "fee_reminders": fee_reminders}


if __name__ == "__main__":  # pragma: no cover - ops entry point
    logging.basicConfig(level=logging.INFO)
    name = sys.argv[1] if len(sys.argv) > 1 else ""
    if name not in JOBS:
        sys.exit(f"usage: python -m aakshara.workers.jobs [{'|'.join(JOBS)}]")
    print(JOBS[name]())


def report_schedules() -> dict:
    """Run due scheduled report exports for every active institution (each re-checks features and permissions)."""
    from ..modules.studios.routes import run_due_schedules

    out = {}
    for tid in _active_tenants():
        with scoped_session(tenant_id=tid) as db:
            n = run_due_schedules(db, tid)
            if n:
                out[str(tid)] = n
    return out
