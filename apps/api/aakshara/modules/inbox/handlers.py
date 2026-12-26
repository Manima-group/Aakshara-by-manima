"""Consumers for cross-module topics that had no handler (would otherwise retry and dead-letter).

Money-out and payables are never automated here: they become work items for the accountant, who acts through the
finance workflows (refunds against a payment, maker-checker). Notifications go through Connect, which applies
consent, preferences, provider readiness and migration-mode suppression.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from ...core.models import OutboxEvent
from ...core.outbox import handler
from . import service

ADMIN_AUDIENCE_ROLE = {"campus_admins": "principal", "helpdesk_admins": "principal", "finance": "accountant",
                       "safety_officers": "campus_admin"}


def _key(db, payload: dict, *fallback: str) -> str:
    return db.info.get("outbox_key") or ":".join(str(payload.get(f, "")) for f in fallback)


@handler("connect.notification_requested")
def on_notification_requested(db, tenant_id: uuid.UUID, payload: dict) -> None:
    from ..communications import service as connect
    from ..students.models import GuardianStudent

    template = payload["template"]
    audience = payload.get("audience", "")
    data = {k: v for k, v in payload.items() if isinstance(v, (str, int, float, bool))}
    if audience == "guardians" and payload.get("student_id"):
        sid = uuid.UUID(payload["student_id"])
        for gs in db.scalars(select(GuardianStudent).where(GuardianStudent.student_id == sid,
                                                           GuardianStudent.can_view.is_(True))):
            connect.send_notification(db, tenant_id, event=template, recipient_type="guardian",
                                      recipient_id=gs.guardian_id, channel="inapp", template_key=template, data=data,
                                      dedupe_key=f"{_key(db, payload, 'template', 'student_id')}:{gs.guardian_id}")
        return
    role = ADMIN_AUDIENCE_ROLE.get(audience, "principal")
    service.open_item(db, tenant_id, topic="connect.notification_requested",
                      key=_key(db, payload, "template", "ticket_id"), kind="notice", role=role,
                      title=template.replace("_", " ").capitalize(), payload=payload)


@handler("finance.payable_requested")
def on_payable_requested(db, tenant_id, payload):
    src = payload.get("source", "payable")
    title = {"supplier_bill": f"Supplier bill {payload.get('bill_no', '')} (PO {payload.get('po_number', '')})",
             "expense_claim": "Approved expense claim to reimburse"}.get(src, "Payable")
    service.open_item(db, tenant_id, topic="finance.payable_requested", key=f"{src}:{payload['source_id']}",
                      kind="payable", role="accountant", title=title, payload=payload,
                      amount_minor=int(payload["amount_minor"]), currency=payload.get("currency", "INR"))


@handler("finance.refund_requested")
def on_refund_requested(db, tenant_id, payload):
    service.open_item(db, tenant_id, topic="finance.refund_requested", key=_key(db, payload, "student_id", "reason"),
                      kind="refund_review", role="accountant", title=payload.get("reason") or "Refund review",
                      payload=payload, amount_minor=payload.get("amount_minor"), currency=payload.get("currency", "INR"),
                      detail="Issue the refund from Finance → Refunds against the original payment, or dismiss with a reason.")


@handler("admissions.refund_requested")
def on_admission_refund_requested(db, tenant_id, payload):
    paid, unpaid = int(payload.get("amount_minor") or 0), int(payload.get("unpaid_minor") or 0)
    title = (f"Cancelled application {payload.get('application_no', '')}: refund admission fees paid"
             if paid else f"Cancelled application {payload.get('application_no', '')}: cancel unpaid admission fees"
             if unpaid else "Cancelled application: nothing was charged")
    service.open_item(db, tenant_id, topic="admissions.refund_requested", key=payload["application_id"],
                      kind="refund_review", role="accountant", title=title.replace("  ", " "), payload=payload,
                      amount_minor=paid or None, currency=payload.get("currency", "INR"),
                      detail=f"{payload.get('reason') or ''} Invoices: "
                             + (", ".join(i["number"] for i in payload.get("invoices", [])) or "none"))


@handler("exams.revaluation_fee_due")
def on_revaluation_fee_due(db, tenant_id, payload):
    from ..finance.handlers import on_charge_requested

    on_charge_requested(db, tenant_id, {"student_id": payload["student_id"], "amount_minor": payload["amount_minor"],
                                        "currency": payload.get("currency", "INR"),
                                        "source_key": f"reval:{payload['revaluation_id']}",
                                        "fee_head": payload.get("fee_head_code", "REVAL"),
                                        "description": "Revaluation fee", "module": "exams"})


@handler("exams.results_published")
def on_results_published(db, tenant_id, payload):
    """Notify linked guardians once results are visible. Never before publish_at (embargo): if early, re-queue
    one follow-up event that becomes available at publish_at."""
    from ..exams.models import ResultVersion

    publish_at = datetime.fromisoformat(payload["publish_at"])
    if publish_at.tzinfo is None:
        publish_at = publish_at.replace(tzinfo=UTC)
    if publish_at > datetime.now(UTC):
        key = f"results-notify:{payload['session_id']}"
        if db.scalar(select(OutboxEvent.id).where(OutboxEvent.topic == "exams.results_published",
                                                  OutboxEvent.dedupe_key == key)) is None:
            db.add(OutboxEvent(tenant_id=tenant_id, topic="exams.results_published", dedupe_key=key, payload=payload,
                               status="pending", attempts=0, available_at=publish_at))
        return
    sids = set(db.scalars(select(ResultVersion.student_id).where(
        ResultVersion.session_id == uuid.UUID(payload["session_id"]))))
    for sid in sids:
        on_notification_requested(db, tenant_id, {"template": "exam_results_published", "audience": "guardians",
                                                  "student_id": str(sid), "session_id": payload["session_id"]})


@handler("studio.task_requested")
def on_studio_task(db, tenant_id, payload):
    service.open_item(db, tenant_id, topic="studio.task_requested", key=_key(db, payload, "role", "title"),
                      kind="studio_task", role=payload.get("role") or "studio_admin",
                      title=payload.get("title") or "Automation task", payload=payload)


@handler("studio.export_requested")
def on_studio_export(db, tenant_id, payload):
    # Exports carry personal data, so an automation never generates one unattended: the studio admin runs it
    # (permission + row-level checks apply at that moment).
    service.open_item(db, tenant_id, topic="studio.export_requested", key=_key(db, payload, "report_key"),
                      kind="report_export", role="studio_admin",
                      title=f"Run report export: {payload.get('report_key') or 'report'}", payload=payload)


@handler("lms.grade_sync")
def on_lms_grade_sync(db, tenant_id, payload):
    """LMS percentages never overwrite official marks: mark the sync record as awaiting mapping and give the exam
    controller one review item per course per day (they map it to an exam component and enter/approve marks)."""
    from ..lms.models import LmsGradeSync

    key = db.info.get("outbox_key")
    if key:
        rec = db.scalar(select(LmsGradeSync).where(LmsGradeSync.sync_key == key))
        if rec is not None and rec.status == "queued":
            rec.status = "awaiting_mapping"
    day = datetime.now(UTC).date().isoformat()
    w = service.open_item(db, tenant_id, topic="lms.grade_sync", key=f"{payload['course_id']}:{day}",
                          kind="grade_review", role="exam_controller", title="LMS grades ready for exam mapping",
                          payload={"course_id": payload["course_id"], "subject_id": payload.get("subject_id"), "students": 0},
                          detail="Map the course to an exam component, then enter or approve marks in Examinations.")
    w.payload = {**w.payload, "students": int(w.payload.get("students", 0)) + 1}
