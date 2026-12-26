"""Aakshara Connect API (/api/v1/connect) and messaging provider callbacks."""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.scope import get_student
from ...core.text import clean_plain, clean_rich
from ..academics.models import Enrollment
from ..students.models import Guardian, GuardianStudent, Student
from . import service as svc
from .models import (
    BulkMessage,
    MessageDelivery,
    MessageTemplate,
    Notice,
    NotificationPreference,
    Poll,
    PollResponse,
    Ticket,
    TicketMessage,
)

router = APIRouter(prefix="/api/v1/connect", tags=["connect"])
STAFF_EXCLUDED = {"guardian", "student"}
SLA_HOURS = {"p1": 4, "p2": 24, "p3": 72}


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------- templates
class TemplateIn(BaseModel):
    key: str = Field(pattern=r"^[a-z0-9_.]{2,60}$")
    channel: str
    language: str = Field(default="en", max_length=10)
    purpose: str = Field(default="transactional", pattern="^(transactional|marketing|emergency)$")
    subject: str | None = Field(default=None, max_length=200)
    body: str = Field(min_length=1, max_length=4000)


def _tpl(t: MessageTemplate) -> dict:
    return {"id": str(t.id), "key": t.key, "channel": t.channel, "language": t.language, "version_no": t.version_no,
            "status": t.status, "purpose": t.purpose, "subject": t.subject, "body": t.body}


@router.get("/templates")
def list_templates(ctx: Ctx = access(None, "connect.template.read")):
    rows = ctx.db.scalars(select(MessageTemplate).order_by(MessageTemplate.key, MessageTemplate.channel,
                                                           MessageTemplate.language, MessageTemplate.version_no))
    return {"items": [_tpl(t) for t in rows]}


@router.post("/templates", status_code=201)
def create_template(body: TemplateIn, ctx: Ctx = access(None, "connect.template.administer")):
    if body.channel not in svc.CHANNELS:
        raise Unprocessable("Unknown channel", code="channel_invalid")
    last = ctx.db.scalar(select(func.max(MessageTemplate.version_no)).where(
        MessageTemplate.key == body.key, MessageTemplate.channel == body.channel, MessageTemplate.language == body.language))
    text = clean_rich(body.body) if body.channel == "email" else clean_plain(body.body)
    t = MessageTemplate(key=body.key, channel=body.channel, language=body.language, version_no=(last or 0) + 1,
                        purpose=body.purpose, subject=clean_plain(body.subject) if body.subject else None, body=text,
                        created_by=ctx.user_id)
    ctx.db.add(t)
    ctx.db.flush()
    ctx.audit("connect.template.create", "message_template", t.id, after={"key": t.key, "version": t.version_no})
    return _tpl(t)


@router.post("/templates/{tid}/approve")
def approve_template(tid: uuid.UUID, ctx: Ctx = access(None, "connect.template.administer")):
    t = ctx.db.get(MessageTemplate, tid)
    if t is None:
        raise NotFound("Template not found")
    if t.status != "draft":
        raise Conflict("Only draft templates can be approved", code="template_state")
    if t.created_by == ctx.user_id:
        raise Forbidden("A second person must approve message wording", code="self_approval_denied")
    for old in ctx.db.scalars(select(MessageTemplate).where(
            MessageTemplate.key == t.key, MessageTemplate.channel == t.channel, MessageTemplate.language == t.language,
            MessageTemplate.status == "approved")):
        old.status = "retired"
    t.status, t.approved_by = "approved", ctx.user_id
    ctx.audit("connect.template.approve", "message_template", t.id)
    return _tpl(t)


# ---------------------------------------------------------------- preferences
def _self_subject(ctx: Ctx) -> tuple[str, uuid.UUID]:
    if "guardian" in ctx.principal.roles:
        g = ctx.db.scalar(select(Guardian).where(Guardian.user_id == ctx.user_id))
        if g:
            return "guardian", g.id
    if "student" in ctx.principal.roles:
        s = ctx.db.scalar(select(Student).where(Student.user_id == ctx.user_id))
        if s:
            return "student", s.id
    return "user", ctx.user_id


class PreferenceIn(BaseModel):
    channel: str
    event: str = Field(default="*", max_length=60)
    enabled: bool = True
    language: str = Field(default="en", max_length=10)
    quiet_start_hour: int | None = Field(default=None, ge=0, le=23)
    quiet_end_hour: int | None = Field(default=None, ge=0, le=23)


@router.get("/preferences")
def my_preferences(ctx: Ctx = access(None, "connect.preference.read")):
    st, sid = _self_subject(ctx)
    rows = ctx.db.scalars(select(NotificationPreference).where(NotificationPreference.subject_type == st,
                                                               NotificationPreference.subject_id == sid))
    return {"subject_type": st, "items": [{"channel": p.channel, "event": p.event, "enabled": p.enabled,
                                           "language": p.language, "quiet_start_hour": p.quiet_start_hour,
                                           "quiet_end_hour": p.quiet_end_hour} for p in rows]}


@router.put("/preferences")
def set_preference(body: PreferenceIn, ctx: Ctx = access(None, "connect.preference.update")):
    if body.channel not in svc.CHANNELS:
        raise Unprocessable("Unknown channel", code="channel_invalid")
    st, sid = _self_subject(ctx)
    vals = dict(enabled=body.enabled, language=body.language, quiet_start_hour=body.quiet_start_hour,
                quiet_end_hour=body.quiet_end_hour)
    ctx.db.execute(insert(NotificationPreference).values(id=uuid.uuid4(), tenant_id=ctx.tenant_id, subject_type=st,
                                                         subject_id=sid, channel=body.channel, event=body.event,
                                                         created_at=_now(), **vals)
                   .on_conflict_do_update(index_elements=["tenant_id", "subject_type", "subject_id", "channel", "event"],
                                          set_=vals))
    ctx.audit("connect.preference.update", "notification_preference", sid, after=body.model_dump())
    return {"ok": True}


# ---------------------------------------------------------------- single send + delivery log
class SendIn(BaseModel):
    event: str = Field(max_length=60)
    recipient_type: str = Field(pattern="^(guardian|student|user)$")
    recipient_id: uuid.UUID
    channel: str
    template_key: str
    data: dict = Field(default_factory=dict)
    purpose: str = Field(default="transactional", pattern="^(transactional|marketing|emergency)$")


def _delivery(d: MessageDelivery) -> dict:
    return {"id": str(d.id), "event": d.event, "recipient_type": d.recipient_type, "recipient": d.recipient_masked,
            "channel": d.channel, "template_key": d.template_key, "template_version": d.template_version,
            "purpose": d.purpose, "status": d.status, "suppressed_reason": d.suppressed_reason, "attempts": d.attempts,
            "provider": d.provider, "sandbox": d.sandbox, "provider_message_id": d.provider_message_id,
            "not_before": d.not_before.isoformat() if d.not_before else None, "bulk_id": str(d.bulk_id) if d.bulk_id else None}


@router.post("/messages", status_code=202)
def send_message(body: SendIn, ctx: Ctx = access(None, "connect.message.send")):
    if body.channel not in svc.CHANNELS:
        raise Unprocessable("Unknown channel", code="channel_invalid")
    if body.purpose == "marketing":
        raise Unprocessable("Marketing messages require a bulk send with approval", code="bulk_required")
    if body.recipient_type == "student":
        get_student(ctx, body.recipient_id)
    # D-SEND-01: a repeated click or retried request sends once. With an Idempotency-Key the key decides; without
    # one, the same message to the same person within 10 minutes is the same send (a deliberate resend later is new).
    idem = (ctx.request.headers.get("idempotency-key") or "")[:80] if ctx.request is not None else ""
    content = hashlib.sha256(json.dumps([body.event, body.template_key, body.purpose, body.data or {}], sort_keys=True, default=str)
                             .encode()).hexdigest()[:16]
    window = int(datetime.now(UTC).timestamp() // 600)
    dk = f"manual:{ctx.user_id}:{body.recipient_id}:{body.channel}:" + (f"k:{idem}" if idem else f"c:{content}:{window}")
    d = svc.send_notification(ctx.db, ctx.tenant_id, event=body.event, recipient_type=body.recipient_type,
                              recipient_id=body.recipient_id, channel=body.channel, template_key=body.template_key,
                              data=body.data, purpose=body.purpose, dedupe_key=dk)
    ctx.audit("connect.message.send", "message_delivery", d.id, after={"status": d.status, "channel": d.channel})
    return _delivery(d)


@router.get("/deliveries")
def list_deliveries(status: str | None = None, bulk_id: uuid.UUID | None = None,
                    ctx: Ctx = access(None, "connect.message.read")):
    q = select(MessageDelivery).order_by(MessageDelivery.created_at.desc()).limit(500)
    if status:
        q = q.where(MessageDelivery.status == status)
    if bulk_id:
        q = q.where(MessageDelivery.bulk_id == bulk_id)
    return {"items": [_delivery(d) for d in ctx.db.scalars(q)]}


@router.get("/my-messages")
def my_messages(ctx: Ctx = access(None, "connect.preference.read")):
    """In-app messages addressed to the signed-in guardian/student/user (absence alerts, grades, notices)."""
    st, sid = _self_subject(ctx)
    q = select(MessageDelivery).where(MessageDelivery.recipient_type == st, MessageDelivery.recipient_id == sid,
                                      MessageDelivery.channel == "inapp", MessageDelivery.status != "suppressed")
    return {"items": [{"id": str(d.id), "event": d.event, "text": d.rendered, "status": d.status,
                       "created_at": d.created_at.isoformat()}
                      for d in ctx.db.scalars(q.order_by(MessageDelivery.created_at.desc()).limit(50))]}


# ---------------------------------------------------------------- bulk send with preview + approval
class BulkIn(BaseModel):
    template_key: str
    channel: str
    audience: dict  # {"type": "guardians_of_section", "section_id": ...} | {"type": "all_guardians"}
    purpose: str = Field(default="transactional", pattern="^(transactional|marketing|emergency)$")
    data: dict = Field(default_factory=dict)
    event: str = Field(default="bulk", max_length=60)


def _audience(ctx: Ctx, audience: dict) -> list[uuid.UUID]:
    kind = audience.get("type")
    if kind == "all_guardians":
        return list(ctx.db.scalars(select(Guardian.id)))
    if kind == "guardians_of_section":
        try:
            sec = uuid.UUID(str(audience.get("section_id")))
        except ValueError as exc:
            raise Unprocessable("section_id required", code="audience_invalid") from exc
        students = select(Enrollment.student_id).where(Enrollment.section_id == sec, Enrollment.status == "active")
        return list(ctx.db.scalars(select(GuardianStudent.guardian_id).where(
            GuardianStudent.student_id.in_(students)).distinct()))
    raise Unprocessable("Unsupported audience", code="audience_invalid")


@router.post("/bulk/preview", status_code=201)
def bulk_preview(body: BulkIn, ctx: Ctx = access(None, "connect.message.send")):
    if body.channel not in svc.CHANNELS:
        raise Unprocessable("Unknown channel", code="channel_invalid")
    feat = svc.CHANNEL_FEATURE[body.channel]
    if feat:
        ctx.require_feature(feat, live_provider=True)
    tpl = svc.current_template(ctx.db, body.template_key, body.channel, "en")
    if tpl is None:
        raise Unprocessable("No approved template", code="template_missing")
    ids = _audience(ctx, body.audience)
    b = BulkMessage(template_key=body.template_key, channel=body.channel,
                    audience={**body.audience, "purpose": body.purpose, "data": body.data, "event": body.event},
                    preview={"recipients": len(ids), "sample": svc.render(tpl, body.data), "template_version": tpl.version_no,
                             "sandbox": True},
                    created_by=ctx.user_id)
    ctx.db.add(b)
    ctx.db.flush()
    ctx.audit("connect.bulk.preview", "bulk_message", b.id, after=b.preview)
    return {"id": str(b.id), "status": b.status, "preview": b.preview}


@router.get("/bulk")
def list_bulk(status: str | None = "pending_approval", ctx: Ctx = access(None, "connect.message.read")):
    """Bulk sends with their preview, for the approver's queue and the sender's history."""
    from ..academics.models import Section
    from ..identity.models import User
    q = select(BulkMessage).order_by(BulkMessage.created_at.desc()).limit(100)
    if status:
        q = q.where(BulkMessage.status == status)
    rows = list(ctx.db.scalars(q))
    users = {u.id: u.full_name for u in ctx.db.scalars(select(User).where(User.id.in_({b.created_by for b in rows})))}
    out = []
    for b in rows:
        a = b.audience or {}
        label = "All guardians"
        if a.get("type") == "guardians_of_section":
            try:
                sec = ctx.db.get(Section, uuid.UUID(str(a.get("section_id"))))
            except ValueError:
                sec = None
            label = f"Guardians of {sec.name}" if sec else "Guardians of a class"
        out.append({"id": str(b.id), "template_key": b.template_key, "channel": b.channel, "audience": label,
                    "purpose": a.get("purpose"), "status": b.status, "preview": b.preview, "reason": b.reason,
                    "requested_by": users.get(b.created_by), "requested_by_me": b.created_by == ctx.user_id,
                    "created_at": b.created_at.isoformat()})
    return {"items": out}


@router.post("/bulk/{bid}/approve")
def bulk_approve(bid: uuid.UUID, ctx: Ctx = access(None, "connect.message.approve_bulk")):
    b = ctx.db.get(BulkMessage, bid, with_for_update=True)
    if b is None:
        raise NotFound("Bulk message not found")
    if b.created_by == ctx.user_id:
        raise Forbidden("The requester cannot approve their own bulk send", code="self_approval_denied")
    if b.status != "pending_approval":
        raise Conflict("Bulk message already decided", code="bulk_state")
    a = b.audience
    feat = svc.CHANNEL_FEATURE[b.channel]
    if feat:
        ctx.require_feature(feat, live_provider=True)
    counts: dict[str, int] = {}
    for gid in _audience(ctx, a):
        d = svc.send_notification(ctx.db, ctx.tenant_id, event=a.get("event", "bulk"), recipient_type="guardian",
                                  recipient_id=gid, channel=b.channel, template_key=b.template_key, data=a.get("data", {}),
                                  purpose=a.get("purpose", "transactional"), dedupe_key=f"bulk:{b.id}:{gid}", bulk_id=b.id)
        counts[d.status] = counts.get(d.status, 0) + 1
    b.status, b.approved_by = "sent", ctx.user_id
    ctx.audit("connect.bulk.approve", "bulk_message", b.id, after=counts)
    return {"id": str(b.id), "status": b.status, "counts": counts}


@router.post("/bulk/{bid}/reject")
def bulk_reject(bid: uuid.UUID, body: dict, ctx: Ctx = access(None, "connect.message.approve_bulk")):
    b = ctx.db.get(BulkMessage, bid)
    if b is None:
        raise NotFound("Bulk message not found")
    if b.status != "pending_approval":
        raise Conflict("Bulk message already decided", code="bulk_state")
    b.status, b.reason, b.approved_by = "rejected", clean_plain(str(body.get("reason", "")))[:500], ctx.user_id
    ctx.audit("connect.bulk.reject", "bulk_message", b.id, reason=b.reason)
    return {"id": str(b.id), "status": b.status}


# ---------------------------------------------------------------- notices
class NoticeIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20000)
    audience: str = Field(default="all", pattern="^(all|staff|guardians|students)$")
    publish_at: datetime | None = None
    expires_at: datetime | None = None
    emergency: bool = False
    language: str = "en"


def _notice(n: Notice) -> dict:
    return {"id": str(n.id), "title": n.title, "body": n.body, "audience": n.audience, "emergency": n.emergency,
            "publish_at": n.publish_at.isoformat(), "expires_at": n.expires_at.isoformat() if n.expires_at else None}


@router.post("/notices", status_code=201)
def create_notice(body: NoticeIn, ctx: Ctx = access(None, "connect.notice.publish")):
    pub = body.publish_at or _now()
    if body.expires_at and body.expires_at <= pub:
        raise Unprocessable("Expiry must be after publish time", code="notice_window_invalid")
    n = Notice(title=clean_plain(body.title), body=clean_rich(body.body), audience=body.audience, publish_at=pub,
               expires_at=body.expires_at, emergency=body.emergency, language=body.language, created_by=ctx.user_id)
    ctx.db.add(n)
    ctx.db.flush()
    ctx.audit("connect.notice.publish", "notice", n.id, after={"audience": n.audience, "publish_at": pub.isoformat()})
    return _notice(n)


def _audiences_for(ctx: Ctx) -> list[str]:
    roles = set(ctx.principal.roles)
    out = ["all"]
    if roles - STAFF_EXCLUDED:
        out.append("staff")
    if "guardian" in roles:
        out.append("guardians")
    if "student" in roles:
        out.append("students")
    return out


@router.get("/notices")
def list_notices(include_all: bool = False, ctx: Ctx = access(None, "connect.notice.read")):
    q = select(Notice).order_by(Notice.emergency.desc(), Notice.publish_at.desc())
    if not (include_all and ctx.principal.has("connect.notice.publish")):
        now = _now()
        q = q.where(Notice.publish_at <= now, or_(Notice.expires_at.is_(None), Notice.expires_at > now),
                    Notice.audience.in_(_audiences_for(ctx)))
    return {"items": [_notice(n) for n in ctx.db.scalars(q.limit(200))]}


# ---------------------------------------------------------------- helpdesk
class TicketIn(BaseModel):
    category: str = Field(max_length=40)
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=5000)
    priority: str = Field(default="p3", pattern="^p[123]$")
    sensitive: bool = False
    student_id: uuid.UUID | None = None


SENSITIVE_CATEGORIES = {"safeguarding", "health", "counselling", "harassment"}


def _ticket(ctx: Ctx, t: Ticket) -> dict:
    full = (not t.sensitive) or t.created_by == ctx.user_id or t.assigned_to == ctx.user_id
    return {"id": str(t.id), "category": t.category, "subject": t.subject if full else "Sensitive ticket",
            "status": t.status, "priority": t.priority, "sensitive": t.sensitive,
            "assigned_to": str(t.assigned_to) if t.assigned_to else None, "sla_due_at": t.sla_due_at.isoformat(),
            "escalated": t.escalated, "redacted": not full, "created_at": t.created_at.isoformat(),
            "raised_by_me": t.created_by == ctx.user_id, "assigned_to_me": t.assigned_to == ctx.user_id}


def _visible_tickets(ctx: Ctx):
    p = ctx.principal
    q = select(Ticket)
    if p.has("connect.ticket.administer"):
        return q  # sensitive tickets are listed redacted so they can be routed
    if p.has("connect.ticket.update"):
        return q.where(or_(Ticket.sensitive.is_(False), Ticket.assigned_to == ctx.user_id, Ticket.created_by == ctx.user_id))
    return q.where(or_(Ticket.created_by == ctx.user_id, Ticket.assigned_to == ctx.user_id))


def _get_ticket(ctx: Ctx, tid: uuid.UUID, *, content: bool = False) -> Ticket:
    t = ctx.db.scalar(_visible_tickets(ctx).where(Ticket.id == tid))
    if t is None:
        raise NotFound("Ticket not found")
    if content and t.sensitive and ctx.user_id not in (t.created_by, t.assigned_to):
        raise NotFound("Ticket not found")
    return t


@router.post("/tickets", status_code=201)
def create_ticket(body: TicketIn, ctx: Ctx = access("connect.helpdesk", "connect.ticket.create")):
    if body.student_id:
        get_student(ctx, body.student_id)
    t = Ticket(category=clean_plain(body.category), subject=clean_plain(body.subject), priority=body.priority,
               sensitive=body.sensitive or body.category in SENSITIVE_CATEGORIES, student_id=body.student_id,
               sla_due_at=_now() + timedelta(hours=SLA_HOURS[body.priority]), created_by=ctx.user_id)
    ctx.db.add(t)
    ctx.db.flush()
    ctx.db.add(TicketMessage(ticket_id=t.id, author_user_id=ctx.user_id, body=clean_plain(body.body), created_by=ctx.user_id))
    ctx.audit("connect.ticket.create", "ticket", t.id, after={"category": t.category, "sensitive": t.sensitive})
    return _ticket(ctx, t)


@router.get("/tickets")
def list_tickets(ctx: Ctx = access("connect.helpdesk", "connect.ticket.read", history=True)):
    rows = ctx.db.scalars(_visible_tickets(ctx).order_by(Ticket.created_at.desc()).limit(500))
    return {"items": [_ticket(ctx, t) for t in rows]}


@router.get("/tickets/{tid}")
def get_ticket(tid: uuid.UUID, ctx: Ctx = access("connect.helpdesk", "connect.ticket.read", history=True)):
    t = _get_ticket(ctx, tid, content=True)
    msgs = ctx.db.scalars(select(TicketMessage).where(TicketMessage.ticket_id == t.id).order_by(TicketMessage.created_at))
    mine = t.created_by == ctx.user_id and not ctx.principal.has("connect.ticket.update")
    from ..identity.models import User
    msgs = list(msgs)
    names = {u.id: u.full_name for u in ctx.db.scalars(select(User).where(
        User.id.in_({m.author_user_id for m in msgs} | {t.created_by} | ({t.assigned_to} if t.assigned_to else set()))))}
    return {**_ticket(ctx, t), "raised_by": names.get(t.created_by), "assignee": names.get(t.assigned_to),
            "raised_by_me": t.created_by == ctx.user_id,
            "messages": [{"body": m.body, "internal": m.internal, "at": m.created_at.isoformat(),
                          "author": names.get(m.author_user_id), "mine": m.author_user_id == ctx.user_id}
                         for m in msgs if not (mine and m.internal)]}


@router.get("/ticket-assignees")
def ticket_assignees(ctx: Ctx = access("connect.helpdesk", "connect.ticket.administer")):
    """Active staff of this institution (no guardians or students) who can take a ticket."""
    from ..identity.models import User
    from ..tenancy.models import Membership
    rows = ctx.db.execute(select(Membership, User).join(User, User.id == Membership.user_id)
                          .where(Membership.status == "active").order_by(User.full_name)).all()
    return [{"user_id": str(u.id), "name": u.full_name} for m, u in rows
            if set(m.roles or []) - {"guardian", "student"}]


class TicketMsgIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)
    internal: bool = False


@router.post("/tickets/{tid}/messages", status_code=201)
def add_ticket_message(tid: uuid.UUID, body: TicketMsgIn, ctx: Ctx = access("connect.helpdesk", "connect.ticket.create")):
    t = _get_ticket(ctx, tid, content=True)
    internal = body.internal and ctx.principal.has("connect.ticket.update")
    ctx.db.add(TicketMessage(ticket_id=t.id, author_user_id=ctx.user_id, body=clean_plain(body.body), internal=internal,
                             created_by=ctx.user_id))
    if t.status == "resolved" and t.created_by == ctx.user_id:
        t.status = "reopened"
    return {"ok": True}


class AssignIn(BaseModel):
    user_id: uuid.UUID


@router.post("/tickets/{tid}/assign")
def assign_ticket(tid: uuid.UUID, body: AssignIn, ctx: Ctx = access("connect.helpdesk", "connect.ticket.administer")):
    t = _get_ticket(ctx, tid)
    from ..tenancy.models import Membership

    if not ctx.db.scalar(select(Membership.id).where(Membership.user_id == body.user_id)):
        raise Unprocessable("Assignee must be a staff member of this institution", code="assignee_invalid")
    t.assigned_to, t.status = body.user_id, "assigned"
    ctx.audit("connect.ticket.assign", "ticket", t.id, after={"assigned_to": str(body.user_id)})
    return _ticket(ctx, t)


class StatusIn(BaseModel):
    status: str = Field(pattern="^(resolved|closed|open)$")
    satisfaction: int | None = Field(default=None, ge=1, le=5)


@router.post("/tickets/{tid}/status")
def ticket_status(tid: uuid.UUID, body: StatusIn, ctx: Ctx = access("connect.helpdesk", "connect.ticket.read")):
    t = _get_ticket(ctx, tid)
    staff = ctx.principal.has("connect.ticket.update")
    if not staff and not (t.created_by == ctx.user_id and body.status == "closed"):
        raise Forbidden("Only staff can change ticket status", code="permission_denied")
    t.status = body.status
    if body.satisfaction and t.created_by == ctx.user_id:
        t.satisfaction = body.satisfaction
    ctx.audit("connect.ticket.status", "ticket", t.id, after={"status": t.status})
    return _ticket(ctx, t)


@router.post("/tickets/escalations/run")
def escalate_overdue(ctx: Ctx = access("connect.helpdesk", "connect.ticket.administer")):
    n = 0
    for t in ctx.db.scalars(select(Ticket).where(Ticket.status.in_(["open", "assigned", "reopened"]),
                                                 Ticket.sla_due_at < _now(), Ticket.escalated.is_(False))):
        t.escalated = True
        n += 1
    ctx.audit("connect.ticket.escalate", "ticket", None, after={"escalated": n})
    return {"escalated": n}


# ---------------------------------------------------------------- polls (minimal)
class PollIn(BaseModel):
    question: str = Field(min_length=1, max_length=300)
    options: list[str] = Field(min_length=2, max_length=10)
    audience: str = Field(default="all", pattern="^(all|staff|guardians|students)$")
    closes_at: datetime | None = None


@router.post("/polls", status_code=201)
def create_poll(body: PollIn, ctx: Ctx = access(None, "connect.notice.publish")):
    p = Poll(question=clean_plain(body.question), options=[clean_plain(o)[:120] for o in body.options],
             audience=body.audience, closes_at=body.closes_at, created_by=ctx.user_id)
    ctx.db.add(p)
    ctx.db.flush()
    return {"id": str(p.id), "question": p.question, "options": p.options}


class VoteIn(BaseModel):
    option_index: int = Field(ge=0)


@router.post("/polls/{pid}/responses")
def vote(pid: uuid.UUID, body: VoteIn, ctx: Ctx = access(None, "connect.notice.read")):
    p = ctx.db.get(Poll, pid)
    if p is None or p.audience not in _audiences_for(ctx):
        raise NotFound("Poll not found")
    if p.closes_at and p.closes_at <= _now():
        raise Conflict("Poll closed", code="poll_closed")
    if body.option_index >= len(p.options):
        raise Unprocessable("Invalid option", code="poll_option_invalid")
    r = ctx.db.execute(insert(PollResponse).values(id=uuid.uuid4(), tenant_id=ctx.tenant_id, poll_id=p.id,
                                                   user_id=ctx.user_id, option_index=body.option_index, created_at=_now())
                       .on_conflict_do_nothing(index_elements=["tenant_id", "poll_id", "user_id"]).returning(PollResponse.id))
    if r.first() is None:
        raise Conflict("Already responded", code="poll_already_responded")
    return {"ok": True}


@router.get("/polls/{pid}/results")
def poll_results(pid: uuid.UUID, ctx: Ctx = access(None, "connect.notice.publish")):
    p = ctx.db.get(Poll, pid)
    if p is None:
        raise NotFound("Poll not found")
    counts = dict(ctx.db.execute(select(PollResponse.option_index, func.count()).where(PollResponse.poll_id == p.id)
                                 .group_by(PollResponse.option_index)).all())
    return {"question": p.question, "results": [{"option": o, "count": counts.get(i, 0)} for i, o in enumerate(p.options)]}
