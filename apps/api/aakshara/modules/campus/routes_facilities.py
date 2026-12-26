"""Facility booking (exclusion constraint), maintenance SLA, events, sports/houses/clubs, lost & found (V4-17)."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, File, UploadFile
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.models import StoredFile
from ...core.outbox import emit
from ...core.scope import campus_allowed, get_student, student_scope
from ...core.storage import storage
from ...core.text import clean_plain
from ...core.uploads import accept_upload, require_clean
from .common import aware, get_or_404, insert_or_conflict, now
from .models import (
    AssetMovement,
    CampusEvent,
    Club,
    ClubMember,
    EventRegistration,
    FacilityBooking,
    FacilityResource,
    FixedAsset,
    LostItem,
    MaintenancePlan,
    MaintenanceTicket,
)

router = APIRouter(prefix="/api/v1/campus", tags=["campus-facilities"])
SLA_HOURS = {"p1": 4, "p2": 24, "p3": 72, "p4": 168}


class ResourceIn(BaseModel):
    campus_id: uuid.UUID | None = None
    name: str = Field(min_length=2, max_length=200)
    kind: str = Field(pattern="^(classroom|auditorium|lab|field|equipment|room)$")
    capacity: int = Field(default=0, ge=0)
    buffer_minutes: int = Field(default=0, ge=0, le=240)
    requires_approval: bool = False
    hourly_fee_minor: int = Field(default=0, ge=0, le=10_000_000)


class BookingIn(BaseModel):
    resource_id: uuid.UUID
    starts_at: datetime
    ends_at: datetime
    purpose: str = Field(min_length=2, max_length=200)
    attendees: int = Field(default=0, ge=0)
    # shared equipment needed with the room (projector, PA system...): all of it is reserved together or nothing is
    with_resource_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)
    # recurring reservation: the same slot this many further weeks (all weeks are booked together or none are)
    repeat_weeks: int = Field(default=0, ge=0, le=30)

    @model_validator(mode="after")
    def _range(self):
        if aware(self.ends_at) <= aware(self.starts_at):
            raise ValueError("ends_at must be after starts_at")
        return self


class BookingDecisionIn(BaseModel):
    decision: str = Field(pattern=r"^(approve|reject)$")


class TicketIn(BaseModel):
    campus_id: uuid.UUID | None = None
    title: str = Field(min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    location: str | None = Field(default=None, max_length=200)
    priority: str = Field(default="p3", pattern="^p[1-4]$")
    safety_incident: bool = False
    asset_id: uuid.UUID | None = None


class PartIn(BaseModel):
    item: str = Field(min_length=2, max_length=120)
    qty: int = Field(ge=1, le=1000)
    cost_minor: int = Field(ge=0, le=100_000_000)  # total for this line


class TicketUpdateIn(BaseModel):
    status: str = Field(pattern="^(assigned|in_progress|resolved|closed)$")
    assigned_to: uuid.UUID | None = None
    vendor_name: str | None = Field(default=None, max_length=200)
    parts: list[PartIn] | None = Field(default=None, max_length=50)
    resolution_note: str | None = Field(default=None, max_length=1000)
    inspection_result: str | None = Field(default=None, pattern="^(pass|fail)$")


class PlanIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    kind: str = Field(pattern="^(preventive|inspection)$")
    asset_id: uuid.UUID | None = None
    campus_id: uuid.UUID | None = None
    location: str | None = Field(default=None, max_length=200)
    every_days: int = Field(ge=1, le=730)
    first_due_on: date
    priority: str = Field(default="p3", pattern="^p[1-4]$")


class EventIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    starts_at: datetime
    capacity: int = Field(gt=0)
    fee_minor: int = Field(default=0, ge=0)
    requires_permission: bool = False


class RegisterIn(BaseModel):
    student_id: uuid.UUID


class CancelIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


class ClubIn(BaseModel):
    kind: str = Field(pattern="^(house|club|team)$")
    name: str = Field(min_length=2, max_length=120)
    coach_user_id: uuid.UUID | None = None


class MemberIn(BaseModel):
    student_id: uuid.UUID
    role: str = Field(default="member", max_length=30)


class PointsIn(BaseModel):
    points: int = Field(ge=-1000, le=1000)
    reason: str = Field(min_length=2, max_length=200)


class FoundIn(BaseModel):
    description: str = Field(min_length=3, max_length=300)
    location: str = Field(min_length=2, max_length=200)
    hidden_marks: str | None = Field(default=None, max_length=300)
    photo_file_id: uuid.UUID | None = None


class ClaimIn(BaseModel):
    claimant_name: str = Field(min_length=2, max_length=200)
    claim_details: str = Field(min_length=5, max_length=2000)
    proof_file_id: uuid.UUID | None = None


class VerifyIn(BaseModel):
    verified: bool
    note: str | None = Field(default=None, max_length=300)


class CollectIn(BaseModel):
    collected_by_name: str = Field(min_length=2, max_length=200)
    id_checked: bool


class DisposeIn(BaseModel):
    reason: str = Field(min_length=5, max_length=300)


def _names(ctx: Ctx, ids) -> dict:
    from ..identity.models import User
    ids = {i for i in ids if i}
    return {u.id: u.full_name for u in ctx.db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}


def _ist_day(d: date | None) -> tuple[datetime, datetime]:
    tz = ZoneInfo("Asia/Kolkata")  # institution day (all tenants are India-based in V4)
    start = datetime.combine(d or datetime.now(tz).date(), datetime.min.time(), tzinfo=tz)
    return start, start + timedelta(days=1)


# ---------------- Facilities ----------------

@router.post("/facilities/resources", status_code=201)
def add_resource(body: ResourceIn, ctx: Ctx = access("campus.facilities", "campus.facility.administer")):
    if body.campus_id and not campus_allowed(ctx, body.campus_id):
        raise NotFound("Campus not found")
    r = FacilityResource(campus_id=body.campus_id, name=clean_plain(body.name), kind=body.kind, capacity=body.capacity,
                         buffer_minutes=body.buffer_minutes, requires_approval=body.requires_approval,
                         hourly_fee_minor=body.hourly_fee_minor)
    ctx.db.add(r)
    ctx.db.flush()
    return {"id": str(r.id)}


@router.get("/facilities/resources")
def list_resources(ctx: Ctx = access("campus.facilities", "campus.facility.read")):
    return [{"id": str(r.id), "name": r.name, "kind": r.kind, "capacity": r.capacity,
             "requires_approval": r.requires_approval, "buffer_minutes": r.buffer_minutes,
             "hourly_fee_minor": r.hourly_fee_minor}
            for r in ctx.db.scalars(select(FacilityResource).order_by(FacilityResource.name))
            if not r.campus_id or campus_allowed(ctx, r.campus_id)]


@router.post("/facilities/bookings", status_code=201)
def book(body: BookingIn, ctx: Ctx = access("campus.facilities", "campus.facility.book")):
    """Reserve a room/field/lab and any shared equipment for the same slot (V4-17.01.01). Confirmed bookings never
    overlap (exclusion constraint + turnaround buffer); a resource that needs approval is held as a request until a
    different person with facility admin rights confirms it."""
    main = _bookable(ctx, body.resource_id)
    starts, ends = aware(body.starts_at), aware(body.ends_at)
    if main.capacity and body.attendees > main.capacity:
        raise Unprocessable("Attendees exceed resource capacity", code="capacity_exceeded")
    extra = []
    for rid in dict.fromkeys(body.with_resource_ids):
        if rid == main.id:
            continue
        r = _bookable(ctx, rid)
        if r.kind != "equipment":
            raise Unprocessable("Only shared equipment can be added to a booking", code="not_equipment")
        extra.append(r)
    admin = ctx.principal.has("campus.facility.administer")
    status = "requested" if any(r.requires_approval for r in [main, *extra]) and not admin else "confirmed"
    series = uuid.uuid4() if extra or body.repeat_weeks else None
    made, items = [], []
    slots = [(starts + timedelta(weeks=k), ends + timedelta(weeks=k)) for k in range(body.repeat_weeks + 1)]
    try:
        with ctx.db.begin_nested():  # all or nothing: a clash on any item or week books none of them
            for s_at, e_at in slots:
                for r in [main, *extra]:
                    if status == "confirmed":
                        try:
                            _check_clear(ctx, r, s_at, e_at)
                        except Conflict as exc:
                            exc.details = {"clash_on": s_at.isoformat(), "resource": r.name}
                            raise
                    fee = round(r.hourly_fee_minor * (e_at - s_at).total_seconds() / 3600)
                    b = FacilityBooking(resource_id=r.id, starts_at=s_at, ends_at=e_at, purpose=clean_plain(body.purpose),
                                        attendees=body.attendees if r is main else 0, status=status, series_id=series,
                                        fee_minor=fee)
                    ctx.db.add(b)
                    ctx.db.flush()
                    made.append(b)
                    items.append(r)
    except IntegrityError as exc:  # ex_facility_booking_overlap: race-safe backstop
        raise Conflict("Resource is already booked for that time", code="booking_overlap") from exc
    for b, r in zip(made, items, strict=True):
        ctx.audit("facility.booked" if status == "confirmed" else "facility.booking.requested", "facility_booking", b.id,
                  after={"resource": r.name, "starts_at": b.starts_at.isoformat(), "fee_minor": b.fee_minor})
    return {"id": str(made[0].id), "status": status, "series_id": str(series) if series else None,
            "occurrences": len(slots), "fee_minor": sum(b.fee_minor for b in made),
            "items": [{"id": str(b.id), "resource_id": str(b.resource_id), "starts_at": b.starts_at.isoformat()}
                      for b in made]}


def _bookable(ctx: Ctx, resource_id) -> FacilityResource:
    r = get_or_404(ctx, FacilityResource, resource_id, "Resource")
    if r.campus_id and not campus_allowed(ctx, r.campus_id):
        raise NotFound("Resource not found")
    return r


def _check_clear(ctx: Ctx, r: FacilityResource, starts, ends, skip_id=None) -> None:
    buf = timedelta(minutes=r.buffer_minutes)
    q = select(FacilityBooking.id).where(FacilityBooking.resource_id == r.id, FacilityBooking.status == "confirmed",
                                         FacilityBooking.starts_at < ends + buf, FacilityBooking.ends_at > starts - buf)
    if skip_id is not None:
        q = q.where(FacilityBooking.id != skip_id)
    if ctx.db.scalar(q):
        raise Conflict(f"{r.name} is already booked for that time (including turnaround)", code="booking_overlap")


@router.get("/facilities/bookings/requests")
def booking_requests(ctx: Ctx = access("campus.facilities", "campus.facility.administer")):
    rows = ctx.db.execute(select(FacilityBooking, FacilityResource).join(
        FacilityResource, FacilityResource.id == FacilityBooking.resource_id).where(FacilityBooking.status == "requested")
        .order_by(FacilityBooking.starts_at)).all()
    rows = [(b, r) for b, r in rows if not r.campus_id or campus_allowed(ctx, r.campus_id)]
    names = _names(ctx, [b.created_by for b, _ in rows])
    return [{"id": str(b.id), "resource": r.name, "kind": r.kind, "starts_at": b.starts_at.isoformat(),
             "ends_at": b.ends_at.isoformat(), "purpose": b.purpose, "attendees": b.attendees,
             "booked_by": names.get(b.created_by), "mine": b.created_by == ctx.user_id,
             "series_id": str(b.series_id) if b.series_id else None} for b, r in rows]


@router.post("/facilities/bookings/{booking_id}/decision")
def decide_booking(booking_id: uuid.UUID, body: BookingDecisionIn,
                   ctx: Ctx = access("campus.facilities", "campus.facility.administer")):
    """Approve or decline a held request (with the rest of its equipment). Approval re-checks every item for clashes."""
    first = get_or_404(ctx, FacilityBooking, booking_id, "Booking")
    group = [first] if first.series_id is None else list(ctx.db.scalars(select(FacilityBooking).where(
        FacilityBooking.series_id == first.series_id, FacilityBooking.status == "requested").with_for_update()))
    if first.status != "requested":
        raise Conflict("This booking was already decided", code="invalid_state")
    if first.created_by == ctx.user_id:
        raise Forbidden("Someone else must approve a booking you asked for", code="separation_of_duties")
    res = {b.id: ctx.db.get(FacilityResource, b.resource_id) for b in group}
    if any(r.campus_id and not campus_allowed(ctx, r.campus_id) for r in res.values()):
        raise NotFound("Booking not found")
    if body.decision == "reject":
        for b in group:
            b.status = "cancelled"
            ctx.audit("facility.booking.rejected", "facility_booking", b.id)
        return {"id": str(first.id), "status": "rejected"}
    try:
        with ctx.db.begin_nested():
            for b in group:
                _check_clear(ctx, res[b.id], b.starts_at, b.ends_at, skip_id=b.id)
                b.status = "confirmed"
                ctx.db.flush()
    except IntegrityError as exc:
        raise Conflict("Resource is already booked for that time", code="booking_overlap") from exc
    for b in group:
        ctx.audit("facility.booking.approved", "facility_booking", b.id, after={"resource": res[b.id].name})
    return {"id": str(first.id), "status": "confirmed"}


@router.get("/facilities/bookings")
def list_bookings(on_date: date | None = None, resource_id: uuid.UUID | None = None,
                  ctx: Ctx = access("campus.facilities", "campus.facility.read")):
    """Confirmed bookings on one institution day (default today), with resource and booker names."""
    start, end = _ist_day(on_date)
    q = (select(FacilityBooking, FacilityResource).join(FacilityResource, FacilityResource.id == FacilityBooking.resource_id)
         .where(FacilityBooking.status == "confirmed", FacilityBooking.starts_at < end, FacilityBooking.ends_at > start)
         .order_by(FacilityBooking.starts_at))
    if resource_id:
        q = q.where(FacilityBooking.resource_id == resource_id)
    rows = [(b, r) for b, r in ctx.db.execute(q).all() if not r.campus_id or campus_allowed(ctx, r.campus_id)]
    names = _names(ctx, [b.created_by for b, _ in rows])
    admin = "campus.facility.administer" in ctx.principal.permissions
    return [{"id": str(b.id), "resource_id": str(r.id), "resource": r.name, "starts_at": b.starts_at.isoformat(),
             "ends_at": b.ends_at.isoformat(), "purpose": b.purpose, "attendees": b.attendees,
             "booked_by": names.get(b.created_by), "mine": b.created_by == ctx.user_id,
             "can_cancel": admin or b.created_by == ctx.user_id} for b, r in rows]


@router.post("/facilities/bookings/{booking_id}/cancel")
def cancel_booking(booking_id: uuid.UUID, all_weeks: bool = False,
                   ctx: Ctx = access("campus.facilities", "campus.facility.book")):
    """Cancel one slot (with the equipment booked alongside it), or every remaining week of a recurring booking.
    Past slots are kept as history."""
    b = get_or_404(ctx, FacilityBooking, booking_id, "Booking")
    if b.created_by != ctx.user_id and "campus.facility.administer" not in ctx.principal.permissions:
        raise NotFound("Booking not found")
    if b.status == "cancelled":
        raise Conflict("Booking is already cancelled", code="invalid_state")
    q = select(FacilityBooking).where(FacilityBooking.series_id == b.series_id, FacilityBooking.status != "cancelled")
    q = q.where(FacilityBooking.ends_at > now()) if all_weeks else q.where(FacilityBooking.starts_at == b.starts_at)
    group = [b] if b.series_id is None else list(ctx.db.scalars(q))
    for x in group:  # the room and the equipment booked with it are released together
        x.status = "cancelled"
        ctx.audit("facility.booking.cancelled", "facility_booking", x.id)
    return {"id": str(b.id), "status": "cancelled", "released": len(group)}


@router.get("/facilities/usage")
def facility_usage(from_date: date, to_date: date, ctx: Ctx = access("campus.facilities", "campus.facility.administer")):
    """Usage per resource for a date range: confirmed slots, hours booked, cancellations, hire charges recorded and
    utilisation against an 8-hour institution day (reversible assumption, D-FAC-03)."""
    if to_date < from_date or (to_date - from_date).days > 366:
        raise Unprocessable("Choose a range of up to one year", code="range_invalid")
    start, _ = _ist_day(from_date)
    _, end = _ist_day(to_date)
    days = (to_date - from_date).days + 1
    rows = ctx.db.execute(select(FacilityBooking, FacilityResource).join(
        FacilityResource, FacilityResource.id == FacilityBooking.resource_id).where(
        FacilityBooking.starts_at < end, FacilityBooking.ends_at > start)).all()
    out: dict = {}
    for r in ctx.db.scalars(select(FacilityResource).order_by(FacilityResource.name)):
        if not r.campus_id or campus_allowed(ctx, r.campus_id):
            out[r.id] = {"resource_id": str(r.id), "resource": r.name, "kind": r.kind, "bookings": 0, "hours": 0.0,
                         "cancelled": 0, "requested": 0, "fees_minor": 0}
    for b, r in rows:
        u = out.get(r.id)
        if u is None:
            continue
        if b.status == "confirmed":
            u["bookings"] += 1
            u["hours"] += (min(b.ends_at, end) - max(b.starts_at, start)).total_seconds() / 3600
            u["fees_minor"] += b.fee_minor
        else:
            u[b.status] += 1
    for u in out.values():
        u["hours"] = round(u["hours"], 2)
        u["utilisation_pct"] = round(100 * u["hours"] / (8 * days), 1)
    return {"from": from_date.isoformat(), "to": to_date.isoformat(), "days": days, "day_hours": 8,
            "resources": list(out.values())}


# ---------------- Maintenance ----------------

def _ticket_out(t: MaintenanceTicket) -> dict:
    return {"id": str(t.id), "title": t.title, "priority": t.priority, "status": t.status, "kind": t.kind,
            "sla_due_at": t.sla_due_at.isoformat(), "escalated": t.escalated, "safety_incident": t.safety_incident,
            "asset_id": str(t.asset_id) if t.asset_id else None, "vendor_name": t.vendor_name, "parts": t.parts or [],
            "parts_cost_minor": t.parts_cost_minor, "resolution_note": t.resolution_note,
            "inspection_result": t.inspection_result}


def _asset(ctx: Ctx, asset_id) -> FixedAsset:
    a = ctx.db.get(FixedAsset, asset_id)
    if a is None or (a.campus_id and not campus_allowed(ctx, a.campus_id)):
        raise Unprocessable("Choose an asset from the register", code="asset_invalid")
    return a


def open_ticket(db, *, title, kind="repair", priority="p3", campus_id=None, location=None, description=None,
                safety_incident=False, asset_id=None, plan_id=None, created_by=None) -> MaintenanceTicket:
    prio = "p1" if safety_incident else priority
    t = MaintenanceTicket(campus_id=campus_id, title=title, description=description, location=location, priority=prio,
                          safety_incident=safety_incident, kind=kind, asset_id=asset_id, plan_id=plan_id,
                          sla_due_at=now() + timedelta(hours=SLA_HOURS[prio]), created_by=created_by)
    db.add(t)
    db.flush()
    if safety_incident:  # D-MAINT-01: reaches the principal and campus administrators at once, not at SLA breach
        for audience in ("campus_admins", "safety_officers"):
            emit(db, "connect.notification_requested", f"safety-incident:{t.id}:{audience}",
                 {"template": "safety_incident_reported", "ticket_id": str(t.id), "priority": t.priority,
                  "audience": audience, "location": location or ""})
    return t


@router.post("/maintenance/tickets", status_code=201)
def raise_ticket(body: TicketIn, ctx: Ctx = access("campus.maintenance", "campus.maintenance.create")):
    if body.campus_id and not campus_allowed(ctx, body.campus_id):
        raise NotFound("Campus not found")
    if body.asset_id:
        _asset(ctx, body.asset_id)
    t = open_ticket(ctx.db, title=clean_plain(body.title), priority=body.priority, campus_id=body.campus_id,
                    location=clean_plain(body.location) if body.location else None,
                    description=clean_plain(body.description) if body.description else None,
                    safety_incident=body.safety_incident, asset_id=body.asset_id, created_by=ctx.user_id)
    ctx.audit("maintenance.safety_reported" if t.safety_incident else "maintenance.raised", "maintenance_ticket", t.id,
              after={"priority": t.priority})
    return _ticket_out(t)


@router.get("/maintenance/tickets")
def list_tickets(ctx: Ctx = access("campus.maintenance", "campus.maintenance.read")):
    stmt = select(MaintenanceTicket).order_by(MaintenanceTicket.sla_due_at)
    if "campus.maintenance.administer" not in ctx.principal.permissions:
        mine = or_(MaintenanceTicket.created_by == ctx.user_id, MaintenanceTicket.assigned_to == ctx.user_id)
        if ctx.principal.has_role("principal"):  # safety incidents are the head of institution's to see
            mine = or_(mine, MaintenanceTicket.safety_incident.is_(True))
        stmt = stmt.where(mine)
    rows = [t for t in ctx.db.scalars(stmt) if not t.campus_id or campus_allowed(ctx, t.campus_id)]
    names = _names(ctx, [t.created_by for t in rows] + [t.assigned_to for t in rows])
    return [{**_ticket_out(t), "location": t.location, "description": t.description, "created_at": t.created_at.isoformat(),
             "raised_by": names.get(t.created_by), "assignee": names.get(t.assigned_to),
             "assigned_to": str(t.assigned_to) if t.assigned_to else None, "mine": t.created_by == ctx.user_id}
            for t in rows]


@router.get("/maintenance/assignees")
def maintenance_assignees(ctx: Ctx = access("campus.maintenance", "campus.maintenance.administer")):
    """Active staff (no guardians or students) a maintenance job can be given to."""
    from ..identity.models import User
    from ..tenancy.models import Membership
    rows = ctx.db.execute(select(Membership, User).join(User, User.id == Membership.user_id)
                          .where(Membership.status == "active").order_by(User.full_name)).all()
    return [{"user_id": str(u.id), "name": u.full_name} for m, u in rows if set(m.roles or []) - {"guardian", "student"}]


@router.post("/maintenance/tickets/{ticket_id}")
def update_ticket(ticket_id: uuid.UUID, body: TicketUpdateIn,
                  ctx: Ctx = access("campus.maintenance", "campus.maintenance.read")):
    """Administrators route and close jobs; the person a job is assigned to may start it and mark it resolved."""
    t = get_or_404(ctx, MaintenanceTicket, ticket_id, "Ticket")
    if "campus.maintenance.administer" not in ctx.principal.permissions:
        if t.assigned_to != ctx.user_id:
            raise NotFound("Ticket not found")
        if body.status not in ("in_progress", "resolved") or body.assigned_to:
            raise Forbidden("Only an administrator can reassign or close a job", code="permission_denied")
    if t.status == "closed":
        raise Conflict("This job is closed", code="invalid_state")
    if body.status == "resolved" and t.kind == "inspection" and not body.inspection_result:
        raise Unprocessable("Record whether the inspection passed or failed", code="inspection_result_required")
    before = t.status
    t.status = body.status
    if body.assigned_to:
        t.assigned_to = body.assigned_to
    if body.vendor_name is not None:
        t.vendor_name = clean_plain(body.vendor_name) or None
    if body.parts is not None:
        t.parts = [{"item": clean_plain(p.item), "qty": p.qty, "cost_minor": p.cost_minor} for p in body.parts]
        t.parts_cost_minor = sum(p.cost_minor for p in body.parts)
    if body.resolution_note:
        t.resolution_note = clean_plain(body.resolution_note)
    if body.inspection_result and t.kind == "inspection":
        t.inspection_result = body.inspection_result
    if body.status == "resolved":
        t.resolved_at = now()
    if t.asset_id and before != t.status:
        a = ctx.db.get(FixedAsset, t.asset_id, with_for_update=True)
        if t.status == "in_progress" and t.kind == "repair" and a.status == "in_use":
            a.status = "repair"
            ctx.db.add(AssetMovement(asset_id=a.id, kind="repair", note=f"Maintenance: {t.title}"[:500]))
        elif t.status in ("resolved", "closed") and a.status == "repair":
            a.status = "in_use"
            ctx.db.add(AssetMovement(asset_id=a.id, kind="returned", note=f"Repaired: {t.title}"[:500]))
    ctx.audit("maintenance.updated", "maintenance_ticket", t.id, before={"status": before},
              after={"status": t.status, "parts_cost_minor": t.parts_cost_minor, "vendor": t.vendor_name,
                     "inspection_result": t.inspection_result})
    return _ticket_out(t)


@router.post("/maintenance/plans", status_code=201)
def add_plan(body: PlanIn, ctx: Ctx = access("campus.maintenance", "campus.maintenance.administer")):
    if body.asset_id:
        _asset(ctx, body.asset_id)
    if body.campus_id and not campus_allowed(ctx, body.campus_id):
        raise NotFound("Campus not found")
    p = MaintenancePlan(title=clean_plain(body.title), kind=body.kind, asset_id=body.asset_id, campus_id=body.campus_id,
                        location=clean_plain(body.location) if body.location else None, every_days=body.every_days,
                        next_due_on=body.first_due_on, priority=body.priority)
    ctx.db.add(p)
    ctx.db.flush()
    ctx.audit("maintenance.plan_added", "maintenance_plan", p.id, after={"every_days": p.every_days, "kind": p.kind})
    return {"id": str(p.id), "next_due_on": p.next_due_on.isoformat()}


@router.get("/maintenance/plans")
def list_plans(ctx: Ctx = access("campus.maintenance", "campus.maintenance.administer")):
    return [{"id": str(p.id), "title": p.title, "kind": p.kind, "every_days": p.every_days, "location": p.location,
             "asset_id": str(p.asset_id) if p.asset_id else None, "next_due_on": p.next_due_on.isoformat(), "active": p.active}
            for p in ctx.db.scalars(select(MaintenancePlan).order_by(MaintenancePlan.next_due_on))
            if not p.campus_id or campus_allowed(ctx, p.campus_id)]


def open_due_plans(db, today: date) -> int:
    """Open one job per plan that has fallen due, then move the plan to its next date (scheduler and admins)."""
    n = 0
    for p in db.scalars(select(MaintenancePlan).where(MaintenancePlan.active.is_(True), MaintenancePlan.next_due_on <= today)
                        .with_for_update(skip_locked=True)):
        open_ticket(db, title=p.title, kind=p.kind, priority=p.priority, campus_id=p.campus_id, location=p.location,
                    asset_id=p.asset_id, plan_id=p.id, created_by=p.created_by)
        while p.next_due_on <= today:
            p.next_due_on += timedelta(days=p.every_days)
        n += 1
    return n


@router.post("/maintenance/plans/open-due")
def run_due_plans(ctx: Ctx = access("campus.maintenance", "campus.maintenance.administer")):
    from ...core.clock import institution_today

    return {"opened": open_due_plans(ctx.db, institution_today())}


@router.get("/maintenance/assets/{asset_id}/history")
def asset_history(asset_id: uuid.UUID, ctx: Ctx = access("campus.maintenance", "campus.maintenance.administer")):
    """Every job on one asset, with vendors, parts and their cost."""
    a = _asset(ctx, asset_id)
    jobs = list(ctx.db.scalars(select(MaintenanceTicket).where(MaintenanceTicket.asset_id == a.id)
                               .order_by(MaintenanceTicket.created_at.desc())))
    return {"asset": {"id": str(a.id), "tag": a.tag, "name": a.name, "status": a.status},
            "jobs": [{**_ticket_out(t), "created_at": t.created_at.isoformat(),
                      "resolved_at": t.resolved_at.isoformat() if t.resolved_at else None} for t in jobs],
            "total_parts_cost_minor": sum(t.parts_cost_minor for t in jobs)}


@router.post("/maintenance/escalate")
def escalate(ctx: Ctx = access("campus.maintenance", "campus.maintenance.administer")):
    """SLA sweep (also callable by scheduler): overdue unresolved tickets are escalated once."""
    rows = ctx.db.scalars(select(MaintenanceTicket).where(
        MaintenanceTicket.status.in_(("open", "assigned", "in_progress")), MaintenanceTicket.sla_due_at < now(),
        MaintenanceTicket.escalated.is_(False)).with_for_update()).all()
    for t in rows:
        t.escalated = True
        emit(ctx.db, "connect.notification_requested", f"maintenance-escalated:{t.id}",
             {"template": "maintenance_sla_breach", "ticket_id": str(t.id), "priority": t.priority,
              "audience": "campus_admins"})
    return {"escalated": [str(t.id) for t in rows]}


# ---------------- Events ----------------

@router.post("/events", status_code=201)
def create_event(body: EventIn, ctx: Ctx = access("campus.events", "campus.event.administer")):
    e = CampusEvent(title=clean_plain(body.title), starts_at=aware(body.starts_at), capacity=body.capacity,
                    fee_minor=body.fee_minor, requires_permission=body.requires_permission)
    ctx.db.add(e)
    ctx.db.flush()
    ctx.audit("event.created", "campus_event", e.id)
    return {"id": str(e.id), "status": e.status}


@router.get("/events")
def list_events(ctx: Ctx = access("campus.events", "campus.event.read")):
    out = []
    for e in ctx.db.scalars(select(CampusEvent).where(CampusEvent.status != "cancelled").order_by(CampusEvent.starts_at)):
        taken = ctx.db.scalar(select(func.count()).select_from(EventRegistration).where(
            EventRegistration.event_id == e.id, EventRegistration.status.in_(HOLDS_SEAT)))
        out.append({"id": str(e.id), "title": e.title, "starts_at": e.starts_at.isoformat(), "status": e.status,
                    "fee_minor": e.fee_minor, "seats_left": max(0, e.capacity - taken), "capacity": e.capacity,
                    "registered": taken, "requires_permission": e.requires_permission})
    return out


@router.get("/events/{event_id}/registrations")
def event_registrations(event_id: uuid.UUID, ctx: Ctx = access("campus.events", "campus.event.read")):
    """Who is registered. Staff see everyone they may see; a guardian or student sees only their own children/self."""
    from ..students.models import Student
    e = get_or_404(ctx, CampusEvent, event_id, "Event")
    rows = ctx.db.execute(select(EventRegistration, Student).join(Student, Student.id == EventRegistration.student_id)
                          .where(EventRegistration.event_id == e.id, EventRegistration.student_id.in_(student_scope(ctx)))
                          .order_by(Student.first_name)).all()
    return [{"id": str(r.id), "student_id": str(s.id), "student": s.full_name, "admission_no": s.admission_no,
             "status": r.status, "paid_minor": r.paid_minor, "consent_status": r.consent_status,
             "consent_at": r.consent_at.isoformat() if r.consent_at else None,
             "can_consent": r.status == "awaiting_consent" and _is_own_guardian(ctx, s.id)} for r, s in rows]


HOLDS_SEAT = ("registered", "awaiting_consent")


def _is_own_guardian(ctx: Ctx, student_id: uuid.UUID) -> bool:
    from ..students.models import Guardian, GuardianStudent
    if "guardian" not in ctx.principal.roles:
        return False
    return ctx.db.scalar(select(GuardianStudent.id).join(Guardian, Guardian.id == GuardianStudent.guardian_id).where(
        GuardianStudent.student_id == student_id, Guardian.user_id == ctx.user_id,
        GuardianStudent.verified.is_(True))) is not None


def _charge(ctx: Ctx, e: CampusEvent, reg: EventRegistration) -> None:
    """Bill the event fee once the registration is confirmed. Each confirmation gets its own charge key, so a student
    who cancels and registers again is billed again, while a retried request is not billed twice (V4-17.04.01)."""
    if not e.fee_minor:
        return
    n = 1 + int(reg.charge_key.rsplit(":", 1)[1]) if reg.charge_key else 1
    reg.charge_key, reg.paid_minor = f"event-fee:{reg.id}:{n}", e.fee_minor
    emit(ctx.db, "finance.charge_requested", reg.charge_key,
         {"student_id": str(reg.student_id), "source_key": reg.charge_key, "fee_head_code": "EVENT_FEE",
          "amount_minor": e.fee_minor, "currency": e.currency, "description": f"Event: {e.title}",
          "source": {"type": "event_registration", "id": str(reg.id)}}, tenant_id=ctx.tenant_id)


@router.post("/events/{event_id}/registrations", status_code=201)
def register(event_id: uuid.UUID, body: RegisterIn, ctx: Ctx = access("campus.events", "campus.event.register")):
    """Register a student. When the event needs parent permission, a registration made by the child's own guardian
    records their consent; one made by staff or the student holds a seat until a guardian gives consent, and no fee
    is charged before that."""
    s = get_student(ctx, body.student_id)  # guardian/student scope enforced
    e = get_or_404(ctx, CampusEvent, event_id, "Event", lock=True)  # serialise capacity check
    if e.status != "open":
        raise Conflict("Event is not open for registration", code="event_closed")
    taken = ctx.db.scalar(select(func.count()).select_from(EventRegistration).where(
        EventRegistration.event_id == e.id, EventRegistration.status.in_(HOLDS_SEAT)))
    if taken >= e.capacity:
        raise Conflict("Event is full", code="event_full")
    existing = ctx.db.scalar(select(EventRegistration).where(EventRegistration.event_id == e.id,
                                                             EventRegistration.student_id == s.id))
    if existing and existing.status in HOLDS_SEAT:
        raise Conflict("Already registered", code="already_registered")
    reg = existing or EventRegistration(event_id=e.id, student_id=s.id, paid_minor=0)
    if existing is None:
        ctx.db.add(reg)
        ctx.db.flush()
    reg.consent_by = reg.consent_at = None
    if not e.requires_permission:
        reg.status, reg.consent_status = "registered", "not_needed"
    elif _is_own_guardian(ctx, s.id):
        reg.status, reg.consent_status, reg.consent_by, reg.consent_at = "registered", "given", ctx.user_id, now()
    else:
        reg.status, reg.consent_status = "awaiting_consent", "pending"
    if reg.status == "registered":
        _charge(ctx, e, reg)
    ctx.audit("event.registered", "event_registration", reg.id,
              after={"status": reg.status, "consent": reg.consent_status, "event_id": str(e.id)})
    return {"id": str(reg.id), "status": reg.status, "consent_status": reg.consent_status}


@router.get("/events/for-student/{student_id}")
def events_for_student(student_id: uuid.UUID, ctx: Ctx = access("campus.events", "campus.event.read")):
    """The family view: upcoming events with this child's registration, whether permission is still needed from
    this guardian, and the fee. Only a child the caller may see."""
    s = get_student(ctx, student_id)
    regs = {r.event_id: r for r in ctx.db.scalars(select(EventRegistration).where(EventRegistration.student_id == s.id))}
    mine = _is_own_guardian(ctx, s.id)
    out = []
    for e in ctx.db.scalars(select(CampusEvent).where(CampusEvent.starts_at >= now() - timedelta(days=1))
                            .order_by(CampusEvent.starts_at).limit(100)):
        r = regs.get(e.id)
        if e.status == "cancelled" and r is None:
            continue
        taken = ctx.db.scalar(select(func.count()).select_from(EventRegistration).where(
            EventRegistration.event_id == e.id, EventRegistration.status.in_(HOLDS_SEAT)))
        out.append({"id": str(e.id), "title": e.title, "starts_at": e.starts_at.isoformat(), "status": e.status,
                    "fee_minor": e.fee_minor, "currency": e.currency, "requires_permission": e.requires_permission,
                    "seats_left": max(0, e.capacity - taken),
                    "registration": None if r is None else {
                        "id": str(r.id), "status": r.status, "consent_status": r.consent_status,
                        "can_consent": mine and r.status == "awaiting_consent" and e.status == "open"},
                    "can_register": e.status == "open" and taken < e.capacity and (r is None or r.status not in HOLDS_SEAT)})
    return out


class ConsentIn(BaseModel):
    decision: str = Field(pattern="^(give|decline)$")


@router.post("/events/{event_id}/registrations/{registration_id}/consent")
def consent(event_id: uuid.UUID, registration_id: uuid.UUID, body: ConsentIn,
            ctx: Ctx = access("campus.events", "campus.event.register")):
    """Only a verified guardian of the child can give or decline permission; the decision is recorded and audited."""
    e = get_or_404(ctx, CampusEvent, event_id, "Event", lock=True)
    reg = get_or_404(ctx, EventRegistration, registration_id, "Registration", lock=True)
    if reg.event_id != e.id:
        raise NotFound("Registration not found")
    get_student(ctx, reg.student_id)  # out-of-scope children are not found
    if not _is_own_guardian(ctx, reg.student_id):
        raise Forbidden("Only the child's guardian can give permission", code="guardian_only")
    if reg.status != "awaiting_consent" or e.status != "open":
        raise Conflict("This registration is not waiting for permission", code="invalid_state")
    reg.consent_by, reg.consent_at = ctx.user_id, now()
    if body.decision == "give":
        reg.status, reg.consent_status = "registered", "given"
        _charge(ctx, e, reg)
    else:
        reg.status, reg.consent_status = "declined", "declined"
    ctx.audit(f"event.consent_{reg.consent_status}", "event_registration", reg.id, after={"event_id": str(e.id)})
    return {"id": str(reg.id), "status": reg.status, "consent_status": reg.consent_status}


@router.post("/events/{event_id}/cancel")
def cancel_event(event_id: uuid.UUID, body: CancelIn, ctx: Ctx = access("campus.events", "campus.event.administer")):
    e = get_or_404(ctx, CampusEvent, event_id, "Event", lock=True)
    if e.status == "cancelled":
        raise Conflict("Event already cancelled", code="already_cancelled")
    e.status = "cancelled"
    charged = 0
    for r in ctx.db.scalars(select(EventRegistration).where(EventRegistration.event_id == e.id,
                                                            EventRegistration.status.in_(HOLDS_SEAT))):
        if r.status == "registered" and r.charge_key:
            # Finance cancels what is still unpaid and opens a refund request for what was actually collected,
            # which then follows the normal refund approval (V4-17.04.01).
            emit(ctx.db, "finance.charge_cancelled", r.charge_key,
                 {"source_key": r.charge_key, "student_id": str(r.student_id),
                  "reason": f"Event cancelled: {clean_plain(body.reason)}",
                  "source": {"type": "event_registration", "id": str(r.id)}}, tenant_id=ctx.tenant_id)
            charged += 1
        r.status = "cancelled"
    ctx.audit("event.cancelled", "campus_event", e.id, reason=body.reason, after={"charges_cancelled": charged})
    return {"id": str(e.id), "status": e.status, "charges_cancelled": charged, "refunds_requested": charged}


# ---------------- Sports, houses, clubs ----------------

@router.post("/clubs", status_code=201)
def add_club(body: ClubIn, ctx: Ctx = access("campus.sports", "campus.event.administer")):
    c = insert_or_conflict(ctx, Club(kind=body.kind, name=clean_plain(body.name), coach_user_id=body.coach_user_id),
                           "club_exists", "Already exists")
    return {"id": str(c.id)}


@router.post("/clubs/{club_id}/members", status_code=201)
def add_member(club_id: uuid.UUID, body: MemberIn, ctx: Ctx = access("campus.sports", "campus.event.administer")):
    c = get_or_404(ctx, Club, club_id, "Club")
    s = get_student(ctx, body.student_id)
    if c.kind == "house":
        other = ctx.db.scalar(select(ClubMember.id).join(Club, Club.id == ClubMember.club_id).where(
            Club.kind == "house", ClubMember.student_id == s.id))
        if other:
            raise Conflict("Student already belongs to a house", code="already_in_house")
    m = insert_or_conflict(ctx, ClubMember(club_id=c.id, student_id=s.id, role=clean_plain(body.role)),
                           "already_member", "Already a member")
    return {"id": str(m.id)}


@router.post("/clubs/{club_id}/points")
def award_points(club_id: uuid.UUID, body: PointsIn, ctx: Ctx = access("campus.sports", "campus.event.administer")):
    c = get_or_404(ctx, Club, club_id, "Club", lock=True)
    c.points += body.points
    ctx.audit("club.points", "club", c.id, after={"delta": body.points, "total": c.points}, reason=body.reason)
    return {"id": str(c.id), "points": c.points}


@router.get("/clubs/{club_id}/members")
def club_members(club_id: uuid.UUID, ctx: Ctx = access("campus.sports", "campus.event.read")):
    from ..students.models import Student
    c = get_or_404(ctx, Club, club_id, "Club")
    rows = ctx.db.execute(select(ClubMember, Student).join(Student, Student.id == ClubMember.student_id)
                          .where(ClubMember.club_id == c.id, ClubMember.student_id.in_(student_scope(ctx)))
                          .order_by(Student.first_name)).all()
    return [{"student_id": str(s.id), "student": s.full_name, "admission_no": s.admission_no, "role": m.role}
            for m, s in rows]


@router.get("/clubs")
def list_clubs(ctx: Ctx = access("campus.sports", "campus.event.read")):
    return [{"id": str(c.id), "kind": c.kind, "name": c.name, "points": c.points}
            for c in ctx.db.scalars(select(Club).order_by(Club.kind, Club.points.desc()))]


# ---------------- Lost & found ----------------
# D-LOST-01: listings show only the item, place and date. Hidden marks, photos and claimant details are for the
# lost & found desk; the claimant sees only their own claim. Photos and proof must be uploads scanned clean.
LOST_UPLOAD = "lost_found_upload"


def _own_upload(ctx: Ctx, file_id) -> StoredFile:
    sf = ctx.db.scalar(select(StoredFile).where(StoredFile.id == file_id).with_for_update())
    if sf is None or sf.owner_type != LOST_UPLOAD or sf.owner_id != ctx.user_id:
        raise Unprocessable("Attach a file you uploaded here", code="file_invalid")
    return require_clean(sf)


@router.post("/lost-found/uploads", status_code=201)
async def lost_upload(file: UploadFile = File(...), ctx: Ctx = access("campus.lost_found", "campus.lost_found.create")):
    data = await file.read()
    sf = accept_upload(ctx.db, ctx.tenant_id, purpose="evidence", filename=file.filename, content_type=file.content_type,
                       data=data, owner_type=LOST_UPLOAD, owner_id=ctx.user_id)
    require_clean(sf)
    return {"file_id": str(sf.id), "scan_status": sf.scan_status}


@router.post("/lost-found", status_code=201)
def log_found(body: FoundIn, ctx: Ctx = access("campus.lost_found", "campus.lost_found.administer")):
    it = LostItem(description=clean_plain(body.description), location=clean_plain(body.location),
                  hidden_marks=clean_plain(body.hidden_marks) if body.hidden_marks else None)
    ctx.db.add(it)
    ctx.db.flush()
    if body.photo_file_id:
        sf = _own_upload(ctx, body.photo_file_id)
        sf.owner_type, sf.owner_id, it.photo_file_id = "lost_item", it.id, sf.id
    ctx.audit("lost_found.logged", "lost_item", it.id, after={"location": it.location})
    return {"id": str(it.id)}


@router.get("/lost-found")
def list_found(ctx: Ctx = access("campus.lost_found", "campus.lost_found.read")):
    desk = ctx.principal.has("campus.lost_found.administer")
    q = select(LostItem).where(LostItem.status.in_(("found", "claimed", "verified")) if desk else
                               (LostItem.status == "found") | (LostItem.claimed_by == ctx.user_id))
    out = []
    for i in ctx.db.scalars(q.order_by(LostItem.created_at.desc()).limit(300)):
        row = {"id": str(i.id), "description": i.description, "location": i.location, "status": i.status,
               "found_at": i.created_at.isoformat(), "my_claim": i.claimed_by == ctx.user_id}
        if desk:  # hidden marks stay on the verification view
            row |= {"has_photo": i.photo_file_id is not None, "claimant_name": i.claimant_name}
        out.append(row)
    return out


@router.post("/lost-found/{item_id}/claim")
def claim(item_id: uuid.UUID, body: ClaimIn, ctx: Ctx = access("campus.lost_found", "campus.lost_found.create")):
    it = get_or_404(ctx, LostItem, item_id, "Item", lock=True)
    if it.status != "found":
        raise Conflict("Item already claimed", code="already_claimed")
    it.status, it.claimant_name, it.claim_details = "claimed", clean_plain(body.claimant_name), clean_plain(body.claim_details)
    it.claimed_by = ctx.user_id
    if body.proof_file_id:
        sf = _own_upload(ctx, body.proof_file_id)
        sf.owner_type, sf.owner_id, it.claim_file_id = "lost_item_claim", it.id, sf.id
    ctx.audit("lost_found.claimed", "lost_item", it.id)
    return {"id": str(it.id), "status": it.status}


@router.get("/lost-found/{item_id}/verification")
def verification_view(item_id: uuid.UUID, ctx: Ctx = access("campus.lost_found", "campus.lost_found.administer")):
    it = get_or_404(ctx, LostItem, item_id, "Item")
    names = _names(ctx, [it.claimed_by])
    ctx.audit("lost_found.verification_viewed", "lost_item", it.id)
    return {"id": str(it.id), "description": it.description, "hidden_marks": it.hidden_marks,
            "claimant_name": it.claimant_name, "claim_details": it.claim_details, "status": it.status,
            "claimed_by": names.get(it.claimed_by), "has_photo": it.photo_file_id is not None,
            "has_proof": it.claim_file_id is not None}


@router.get("/lost-found/{item_id}/files/{which}")
def lost_file(item_id: uuid.UUID, which: str, ctx: Ctx = access("campus.lost_found", "campus.lost_found.administer")):
    it = get_or_404(ctx, LostItem, item_id, "Item")
    fid = {"photo": it.photo_file_id, "proof": it.claim_file_id}.get(which)
    if fid is None:
        raise NotFound("File not found")
    f = ctx.db.get(StoredFile, fid)
    ctx.audit("lost_found.file_viewed", "lost_item", it.id, after={"file": which})
    return {"url": storage().signed_url(f.object_key, 300, f.display_name, f.content_type)}


@router.post("/lost-found/{item_id}/verify")
def verify_claim(item_id: uuid.UUID, body: VerifyIn, ctx: Ctx = access("campus.lost_found", "campus.lost_found.administer")):
    it = get_or_404(ctx, LostItem, item_id, "Item", lock=True)
    if it.status != "claimed":
        raise Conflict("No pending claim", code="no_claim")
    if it.claimed_by == ctx.user_id:
        raise Forbidden("Someone else must check a claim you made", code="separation_of_duties")
    if body.verified:
        it.status, it.verified_by = "verified", ctx.user_id
    else:
        it.status, it.claimant_name, it.claim_details, it.claimed_by = "found", None, None, None
    ctx.audit("lost_found.claim_verified" if body.verified else "lost_found.claim_rejected", "lost_item", it.id,
              reason=clean_plain(body.note) if body.note else None)
    return {"id": str(it.id), "status": it.status}


@router.post("/lost-found/{item_id}/collect")
def collect(item_id: uuid.UUID, body: CollectIn, ctx: Ctx = access("campus.lost_found", "campus.lost_found.administer")):
    it = get_or_404(ctx, LostItem, item_id, "Item", lock=True)
    if it.status != "verified":
        raise Conflict("Claim must be verified before collection", code="claim_not_verified")
    it.status, it.collected_at = "collected", now()
    it.collected_by_name, it.handed_over_by = clean_plain(body.collected_by_name), ctx.user_id
    ctx.audit("lost_found.collected", "lost_item", it.id, after={"collected_by": it.collected_by_name,
                                                                 "id_checked": body.id_checked})
    return {"id": str(it.id), "status": it.status}


@router.post("/lost-found/{item_id}/dispose")
def dispose(item_id: uuid.UUID, body: DisposeIn, ctx: Ctx = access("campus.lost_found", "campus.lost_found.administer")):
    """Unclaimed items may be donated or discarded after 30 days, with a reason; the record is kept."""
    it = get_or_404(ctx, LostItem, item_id, "Item", lock=True)
    if it.status != "found":
        raise Conflict("Only unclaimed items can be disposed of", code="invalid_state")
    if aware(it.created_at) > now() - timedelta(days=30):
        raise Unprocessable("Keep unclaimed items for at least 30 days", code="too_early")
    it.status, it.disposed_reason = "disposed", clean_plain(body.reason)
    ctx.audit("lost_found.disposed", "lost_item", it.id, reason=it.disposed_reason)
    return {"id": str(it.id), "status": it.status}
