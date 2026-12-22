"""/api/v1/inbox — a member sees only items addressed to one of their roles or to them personally."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from ...core.access import SELF_SERVICE_ROLES, Ctx, authenticated
from ...core.errors import Conflict, Forbidden, NotFound
from ...core.text import clean_plain
from .models import WorkItem

router = APIRouter(prefix="/api/v1/inbox", tags=["inbox"])


def _staff(ctx: Ctx) -> list[str]:
    p = ctx.principal
    if p.tenant_id is None:
        raise Forbidden("Institution session required", code="tenant_required")
    roles = [r for r in p.roles if r not in SELF_SERVICE_ROLES]
    if not roles:
        raise Forbidden("Staff access required", code="permission_denied")
    return roles


def _mine(ctx: Ctx, roles: list[str]):
    return or_(WorkItem.assignee_role.in_(roles), WorkItem.assignee_user_id == ctx.user_id)


def source_link(topic: str | None, payload: dict | None) -> dict | None:
    """Where the person acts on this item: the screen of the record that raised it."""
    p = payload or {}
    if topic == "admissions.refund_requested" and p.get("application_id"):
        return {"href": f"/app/admissions/{p['application_id']}", "label": "Open application"}
    if topic == "finance.refund_requested":
        if p.get("student_id"):
            return {"href": f"/app/students/{p['student_id']}?tab=fees", "label": "Open student fees"}
        return {"href": "/app/refunds", "label": "Open refunds"}
    if topic == "finance.payable_requested":
        return {"href": "/app/ledger", "label": "Open ledger"}
    if topic == "connect.notification_requested" and p.get("student_id"):
        return {"href": f"/app/students/{p['student_id']}", "label": "Open student"}
    if topic == "lms.grade_sync" and p.get("course_id"):
        return {"href": "/app/lms", "label": "Open Aakshara Learn"}
    if topic == "studio.export_requested":
        return {"href": "/app/reports", "label": "Open reports"}
    if topic == "studio.task_requested":
        return {"href": "/app/studios", "label": "Open Studios"}
    return None


def _out(w: WorkItem) -> dict:
    return {"id": str(w.id), "kind": w.kind, "title": w.title, "detail": w.detail, "assignee_role": w.assignee_role,
            "status": w.status, "amount_minor": w.amount_minor, "currency": w.currency, "source_topic": w.source_topic,
            "payload": w.payload, "created_at": w.created_at.isoformat() if w.created_at else None,
            "closed_at": w.closed_at.isoformat() if w.closed_at else None, "resolution": w.resolution,
            "link": source_link(w.source_topic, w.payload)}


@router.get("/approvals")
def approvals(ctx: Ctx = authenticated()):
    """Live count of things waiting for the caller's decision across modules, each with the screen to act on.
    Counts exclude items the caller raised (maker-checker: they cannot approve their own)."""
    from ..academics.ops_models import AttendanceCorrection, LeaveRequest, RolloverRun
    from ..admissions.models import Offer
    from ..documents.models import DocumentIssue
    from ..exams.models import ExamSession
    from ..finance.models import CashierShift, Refund

    _staff(ctx)
    p, db, me = ctx.principal, ctx.db, ctx.user_id
    checks = [
        ("academics.attendance.approve", "Attendance corrections", "/app/attendance?tab=corrections",
         select(func.count()).select_from(AttendanceCorrection).where(AttendanceCorrection.status == "pending",
                                                                      AttendanceCorrection.created_by != me)),
        ("academics.leave.approve", "Leave requests", "/app/attendance?tab=leave",
         select(func.count()).select_from(LeaveRequest).where(LeaveRequest.status.in_(("submitted", "teacher_approved")))),
        ("admissions.offer.approve", "Admission offers to approve", "/app/admissions?status=offered",
         select(func.count()).select_from(Offer).where(Offer.status == "pending_approval",
                                                       or_(Offer.created_by_user.is_(None), Offer.created_by_user != me))),
        ("finance.cashier.approve", "Cashier shifts to approve", "/app/cashier?tab=shifts",
         select(func.count()).select_from(CashierShift).where(CashierShift.status == "closed", CashierShift.user_id != me)),
        ("finance.refund.approve", "Refunds to approve", "/app/refunds",
         select(func.count()).select_from(Refund).where(Refund.status == "requested")),
        ("exams.result.publish", "Exam results to approve or publish", "/app/exams",
         select(func.count()).select_from(ExamSession).where(ExamSession.status.in_(("moderation", "approved")))),
        ("academics.rollover.approve", "Year rollover to approve", "/app/rollover",
         select(func.count()).select_from(RolloverRun).where(RolloverRun.status == "previewed", RolloverRun.created_by != me)),
        ("documents.issue.approve", "Certificates to approve (TC, bonafide…)", "/app/certificates",
         select(func.count()).select_from(DocumentIssue).where(DocumentIssue.status == "pending")),
    ]
    out = []
    for perm, label, href, q in checks:
        if perm in p.permissions:
            n = db.scalar(q) or 0
            if n:
                out.append({"key": perm, "label": label, "count": int(n), "href": href})
    return {"items": out, "total": sum(i["count"] for i in out)}


@router.get("")
def list_items(status: str = "open", ctx: Ctx = authenticated()):
    roles = _staff(ctx)
    q = select(WorkItem).where(_mine(ctx, roles))
    if status in ("open", "done", "dismissed"):
        q = q.where(WorkItem.status == status)
    items = [_out(w) for w in ctx.db.scalars(q.order_by(WorkItem.created_at.desc()).limit(200))]
    return {"items": items, "total": len(items), "next_cursor": None}


class CloseIn(BaseModel):
    status: str = Field(pattern="^(done|dismissed)$")
    resolution: str = Field(min_length=3, max_length=1000)


@router.post("/{item_id}/close")
def close_item(item_id: uuid.UUID, body: CloseIn, ctx: Ctx = authenticated()):
    roles = _staff(ctx)
    w = ctx.db.scalar(select(WorkItem).where(WorkItem.id == item_id, _mine(ctx, roles)).with_for_update())
    if w is None:
        raise NotFound("Item not found")
    if w.status != "open":
        raise Conflict("Item already closed", code="already_closed")
    w.status, w.resolution = body.status, clean_plain(body.resolution)
    w.closed_by, w.closed_at = ctx.user_id, datetime.now(UTC)
    ctx.audit("inbox.item_closed", "work_item", w.id, after={"status": w.status, "kind": w.kind}, reason=w.resolution)
    return _out(w)
