"""Document Studio outbox handlers and receipts obligation probe."""
from __future__ import annotations

import uuid

from sqlalchemy import func, select

from ...core.outbox import handler
from ..entitlements.service import obligation_probe
from . import service as D
from .models import DocumentIssue, Receipt
from .receipts import render_and_store


@handler("documents.render_receipt")
def on_render_receipt(db, tenant_id, payload):
    r = db.get(Receipt, uuid.UUID(payload["receipt_id"]), with_for_update=True)
    if r is not None:
        render_and_store(db, r)


@handler("documents.render_issue")
def on_render_issue(db, tenant_id, payload):
    di = db.get(DocumentIssue, uuid.UUID(payload["issue_id"]), with_for_update=True)
    if di is not None:
        D.render_issue(db, di)


@handler("documents.issue_requested")
def on_issue_requested(db, tenant_id, payload):
    """Other modules (exams hall tickets/report cards, people payslips, TC on exit) request a governed document."""
    D.issue_document(db, doc_type=payload["doc_type"], subject_type=payload["subject_type"],
                     subject_id=uuid.UUID(payload["subject_id"]), data=payload.get("data") or {},
                     actor=uuid.UUID(payload["requested_by"]) if payload.get("requested_by") else None,
                     source_key=payload.get("source_key"), auto_issue=bool(payload.get("auto_issue", False)))


@handler("documents.bulk_job")
def on_bulk_job(db, tenant_id, payload):
    D.run_bulk_job(db, uuid.UUID(payload["job_id"]))


@handler("documents.deliver")
def on_deliver(db, tenant_id, payload):
    D.deliver(db, uuid.UUID(payload["attempt_id"]), payload["recipient"])


@obligation_probe("documents.receipts")
def probe_receipts(db, tenant_id):
    return {"receipts_issued": int(db.scalar(select(func.count()).select_from(Receipt)) or 0),
            "renders_pending": int(db.scalar(select(func.count()).select_from(Receipt).where(
                Receipt.render_status != "rendered")) or 0)}
