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


SWEEPS = {"connect.helpdesk": escalate_helpdesk, "campus.maintenance": escalate_maintenance}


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


JOBS = {"dispatch_outbox": dispatch_outbox, "billing_lifecycle": billing_lifecycle, "sla_sweeps": sla_sweeps}


if __name__ == "__main__":  # pragma: no cover - ops entry point
    logging.basicConfig(level=logging.INFO)
    name = sys.argv[1] if len(sys.argv) > 1 else ""
    if name not in JOBS:
        sys.exit(f"usage: python -m aakshara.workers.jobs [{'|'.join(JOBS)}]")
    print(JOBS[name]())
