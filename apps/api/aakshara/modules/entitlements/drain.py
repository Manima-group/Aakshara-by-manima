"""Runtime policy on disable (V4-32.16.04, D-DRAIN-01).

When a feature is switched off, work that has not started yet is stopped safely: queued background jobs for that
feature are cancelled and queued outbound messages on that channel are suppressed. Nothing that already happened is
undone, records stay readable, and money/provider callbacks (payment and refund webhooks, delivery receipts) and data
exports are never drained: they are history, not new actions. Each worker also re-checks the feature when it starts,
which covers scheduled disables and jobs queued in the gap before the drain runs."""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...core import audit
from ...core.models import Job

# job kind prefix -> feature that must be on for the job to start
JOB_FEATURES = {"documents.bulk:": "documents.bulk", "migration.": "migration.core"}
DISABLED_NOTE = "Cancelled: the feature was switched off before this job started"


def feature_on(db: Session, tenant_id: uuid.UUID, key: str | None) -> bool:
    if not key:
        return True
    from .resolver import resolve

    eff = resolve(db, tenant_id, use_cache=False).get(key)
    return bool(eff and eff.enabled)


def job_feature(kind: str) -> str | None:
    return next((f for p, f in JOB_FEATURES.items() if kind.startswith(p)), None)


def cancel_if_disabled(db: Session, job: Job) -> bool:
    """Call when a job is about to start. Returns True (and marks it cancelled) when its feature is off."""
    if feature_on(db, job.tenant_id, job_feature(job.kind)):
        return False
    job.status, job.error_summary = "cancelled", DISABLED_NOTE
    return True


def drain(db: Session, tenant_id: uuid.UUID, disabled: set[str]) -> dict:
    from ..communications.models import MessageDelivery
    from ..communications.service import CHANNEL_FEATURE

    out = {"jobs_cancelled": 0, "messages_suppressed": 0}
    if not disabled:
        return out
    for job in db.scalars(select(Job).where(Job.tenant_id == tenant_id, Job.status == "queued").with_for_update()):
        if job_feature(job.kind) in disabled:
            job.status, job.error_summary = "cancelled", DISABLED_NOTE
            out["jobs_cancelled"] += 1
    channels = [c for c, f in CHANNEL_FEATURE.items() if f in disabled]
    if channels:
        for d in db.scalars(select(MessageDelivery).where(MessageDelivery.tenant_id == tenant_id, MessageDelivery.status == "queued",
                                                         MessageDelivery.channel.in_(channels)).with_for_update()):
            d.status, d.suppressed_reason = "suppressed", "feature_disabled"
            out["messages_suppressed"] += 1
    if out["jobs_cancelled"] or out["messages_suppressed"]:
        audit.record(db, action="entitlement.drained", target_type="tenant", target_id=tenant_id, actor_label="worker",
                     after={**out, "features": sorted(disabled)}, tenant_id=tenant_id)
    return out
