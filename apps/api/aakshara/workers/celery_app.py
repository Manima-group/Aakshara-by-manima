"""Celery worker + beat. Broker/result backend come from AAKSHARA_REDIS_URL. Tasks are thin wrappers over
`aakshara.workers.jobs`; each job is idempotent, so at-least-once delivery is safe."""
from __future__ import annotations

from celery import Celery
from celery.signals import worker_process_init

from ..config import get_settings
from . import jobs

settings = get_settings()


@worker_process_init.connect
def _load_handlers(**_: object) -> None:
    from ..main import load_handlers

    load_handlers()


app = Celery("aakshara", broker=settings.redis_url, backend=None)
app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_default_queue="aakshara",
    timezone="Asia/Kolkata",
    beat_schedule={
        "outbox-dispatch": {"task": "aakshara.dispatch_outbox", "schedule": 10.0},
        "sla-sweeps": {"task": "aakshara.sla_sweeps", "schedule": 300.0},
        "billing-lifecycle": {"task": "aakshara.billing_lifecycle", "schedule": 3600.0},
        "fee-reminders": {"task": "aakshara.fee_reminders", "schedule": 3600.0},
        "report-schedules": {"task": "aakshara.report_schedules", "schedule": 3600.0},  # idempotent per line and stage
    },
)


@app.task(name="aakshara.dispatch_outbox")
def dispatch_outbox() -> dict:
    return jobs.dispatch_outbox()


@app.task(name="aakshara.sla_sweeps")
def sla_sweeps() -> dict:
    return jobs.sla_sweeps()


@app.task(name="aakshara.billing_lifecycle")
def billing_lifecycle() -> dict:
    return jobs.billing_lifecycle()


@app.task(name="aakshara.fee_reminders")
def fee_reminders() -> dict:
    return jobs.fee_reminders()


@app.task(name="aakshara.report_schedules")
def report_schedules() -> dict:
    return jobs.report_schedules()
