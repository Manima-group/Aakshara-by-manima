"""Science and computer labs (gap build 2026-12-24).

A lab has an in-charge, equipment, consumables and chemicals, and a period booking diary.
- Teachers (campus.lab.operate) book a lab for a class, record what a practical used and report breakage.
- Lab staff (campus.lab.administer: store manager, campus admin) add items, restock and record stock counts.
- Stock never goes below zero: using or breaking more than is on the shelf is refused.
- Breakage can name the student. That is a record only: any charge goes through fee invoices, never from here.
- A lab cannot be double-booked: overlapping periods on the same day are refused.
"""
from __future__ import annotations

import uuid
from datetime import date, timedelta

from fastapi import APIRouter
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import or_, select, update

from aakshara.core.clock import institution_today

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.scope import campus_allowed, get_student
from ...core.text import clean_plain
from ..academics.models import Section
from .common import get_or_404, insert_or_conflict
from .models import Lab, LabBooking, LabItem, LabMovement

router = APIRouter(prefix="/api/v1/campus", tags=["campus-labs"])
FL = "campus.labs"
KINDS = "^(physics|chemistry|biology|computer|language|robotics|other)$"


def _c(v: str | None) -> str | None:
    return clean_plain(v) if v else None


class LabIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    kind: str = Field(pattern=KINDS)
    campus_id: uuid.UUID | None = None
    room: str | None = Field(default=None, max_length=60)
    capacity: int = Field(default=30, ge=1, le=500)
    in_charge: str | None = Field(default=None, max_length=200)
    safety_note: str | None = Field(default=None, max_length=1000)
    active: bool = True


class ItemIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    kind: str = Field(pattern="^(equipment|consumable|chemical)$")
    unit: str = Field(default="pcs", min_length=1, max_length=20)
    quantity: int = Field(default=0, ge=0, le=1_000_000)
    min_level: int = Field(default=0, ge=0, le=1_000_000)
    hazard: str | None = Field(default=None, max_length=120)
    asset_tag: str | None = Field(default=None, max_length=40)


class MoveIn(BaseModel):
    kind: str = Field(pattern="^(used|restocked|broken|counted)$")
    quantity: int = Field(ge=0, le=1_000_000)  # used/restocked/broken: how many; counted: what is on the shelf
    booking_id: uuid.UUID | None = None
    student_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=500)
    version: int | None = None

    @model_validator(mode="after")
    def _check(self):
        if self.kind != "counted" and self.quantity == 0:
            raise ValueError("quantity must be at least 1")
        if self.student_id and self.kind != "broken":
            raise ValueError("a student can only be named for a breakage")
        return self


class BookingIn(BaseModel):
    section_id: uuid.UUID | None = None
    on_date: date
    start_period: int = Field(ge=0, le=12)
    end_period: int = Field(ge=0, le=12)
    purpose: str = Field(min_length=3, max_length=300)

    @model_validator(mode="after")
    def _order(self):
        if self.end_period < self.start_period:
            raise ValueError("end period is before start period")
        return self


class CancelIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


def _lab_out(lab: Lab, low: int = 0) -> dict:
    return {"id": str(lab.id), "name": lab.name, "kind": lab.kind, "room": lab.room, "capacity": lab.capacity,
            "campus_id": str(lab.campus_id) if lab.campus_id else None, "in_charge": lab.in_charge,
            "safety_note": lab.safety_note, "active": lab.active, "low_stock": low}


def _item_out(i: LabItem) -> dict:
    return {"id": str(i.id), "lab_id": str(i.lab_id), "name": i.name, "kind": i.kind, "unit": i.unit,
            "quantity": i.quantity, "min_level": i.min_level, "hazard": i.hazard, "asset_tag": i.asset_tag,
            "low": i.quantity <= i.min_level and i.min_level > 0, "version": i.version}


def _booking_out(ctx: Ctx, b: LabBooking) -> dict:
    sec = ctx.db.get(Section, b.section_id) if b.section_id else None
    return {"id": str(b.id), "lab_id": str(b.lab_id), "section_id": str(b.section_id) if b.section_id else None,
            "section": sec.name if sec else None, "on_date": b.on_date.isoformat(), "start_period": b.start_period,
            "end_period": b.end_period, "purpose": b.purpose, "status": b.status, "cancel_reason": b.cancel_reason,
            "mine": b.created_by == ctx.user_id}


def _lab(ctx: Ctx, lab_id: uuid.UUID) -> Lab:
    return get_or_404(ctx, Lab, lab_id, "Lab")


# ------------------------------------------------------------------------------------------------- labs
@router.get("/labs")
def list_labs(ctx: Ctx = access(FL, "campus.lab.read")):
    stmt = select(Lab)
    if ctx.principal.campus_ids:
        stmt = stmt.where(or_(Lab.campus_id.is_(None), Lab.campus_id.in_(ctx.principal.campus_ids)))
    labs = list(ctx.db.scalars(stmt.order_by(Lab.name)))
    low: dict = {}
    if labs:
        for i in ctx.db.scalars(select(LabItem).where(LabItem.lab_id.in_([x.id for x in labs]), LabItem.min_level > 0,
                                                      LabItem.quantity <= LabItem.min_level)):
            low[i.lab_id] = low.get(i.lab_id, 0) + 1
    return {"items": [_lab_out(x, low.get(x.id, 0)) for x in labs],
            "can_administer": ctx.principal.has("campus.lab.administer"),
            "can_operate": ctx.principal.has("campus.lab.operate")}


@router.post("/labs", status_code=201)
def create_lab(body: LabIn, ctx: Ctx = access(FL, "campus.lab.administer")):
    if body.campus_id and not campus_allowed(ctx, body.campus_id):
        raise NotFound("Campus not found")
    lab = Lab(tenant_id=ctx.tenant_id, name=clean_plain(body.name), kind=body.kind, campus_id=body.campus_id,
              room=_c(body.room), capacity=body.capacity, in_charge=_c(body.in_charge),
              safety_note=_c(body.safety_note), active=body.active, created_by=ctx.user_id)
    insert_or_conflict(ctx, lab, "lab_exists", "A lab with this name already exists")
    ctx.audit("lab.created", "lab", lab.id, after={"name": lab.name, "kind": lab.kind})
    return _lab_out(lab)


@router.put("/labs/{lab_id}")
def update_lab(lab_id: uuid.UUID, body: LabIn, ctx: Ctx = access(FL, "campus.lab.administer")):
    lab = _lab(ctx, lab_id)
    if body.campus_id and not campus_allowed(ctx, body.campus_id):
        raise NotFound("Campus not found")
    before = _lab_out(lab)
    lab.name, lab.kind, lab.campus_id = clean_plain(body.name), body.kind, body.campus_id
    lab.room, lab.capacity, lab.in_charge = _c(body.room), body.capacity, _c(body.in_charge)
    lab.safety_note, lab.active = _c(body.safety_note), body.active
    ctx.audit("lab.updated", "lab", lab.id, before=before, after=_lab_out(lab))
    return _lab_out(lab)


# ------------------------------------------------------------------------------------------------ items
@router.get("/labs/{lab_id}/items")
def list_items(lab_id: uuid.UUID, ctx: Ctx = access(FL, "campus.lab.read")):
    lab = _lab(ctx, lab_id)
    items = list(ctx.db.scalars(select(LabItem).where(LabItem.lab_id == lab.id).order_by(LabItem.kind, LabItem.name)))
    return {"lab": _lab_out(lab), "items": [_item_out(i) for i in items]}


@router.post("/labs/{lab_id}/items", status_code=201)
def add_item(lab_id: uuid.UUID, body: ItemIn, ctx: Ctx = access(FL, "campus.lab.administer")):
    lab = _lab(ctx, lab_id)
    i = LabItem(tenant_id=ctx.tenant_id, lab_id=lab.id, name=clean_plain(body.name), kind=body.kind,
                unit=clean_plain(body.unit), quantity=body.quantity, min_level=body.min_level, hazard=_c(body.hazard),
                asset_tag=_c(body.asset_tag), created_by=ctx.user_id)
    insert_or_conflict(ctx, i, "lab_item_exists", "This lab already has an item with this name")
    if body.quantity:
        ctx.db.add(LabMovement(tenant_id=ctx.tenant_id, item_id=i.id, kind="restocked", delta=body.quantity,
                               balance=body.quantity, note="Opening stock", created_by=ctx.user_id))
    ctx.audit("lab.item_added", "lab_item", i.id, after={"lab": lab.name, "name": i.name, "quantity": i.quantity})
    return _item_out(i)


@router.post("/labs/items/{item_id}/movements", status_code=201)
def move_item(item_id: uuid.UUID, body: MoveIn, ctx: Ctx = access(FL, "campus.lab.operate")):
    i = ctx.db.scalar(select(LabItem).where(LabItem.id == item_id).with_for_update())
    if i is None:
        raise NotFound("Item not found")
    _lab(ctx, i.lab_id)  # campus scope
    if body.kind in ("restocked", "counted") and not ctx.principal.has("campus.lab.administer"):
        raise Forbidden("Only lab staff restock or record stock counts", code="lab_staff_only")
    if body.version is not None and body.version != i.version:
        raise Conflict("Stock changed since you looked", code="version_conflict", details={"current_version": i.version})
    if body.booking_id:
        b = ctx.db.get(LabBooking, body.booking_id)
        if b is None or b.lab_id != i.lab_id:
            raise Unprocessable("That booking is not for this lab", code="booking_other_lab")
    if body.student_id:
        get_student(ctx, body.student_id)  # must be a student the caller may see
    delta = {"used": -body.quantity, "broken": -body.quantity, "restocked": body.quantity,
             "counted": body.quantity - i.quantity}[body.kind]
    if i.quantity + delta < 0:
        raise Conflict("Not enough on the shelf", code="insufficient_stock",
                       details={"on_hand": i.quantity, "requested": body.quantity})
    if body.kind == "counted" and delta != 0 and not body.note:
        raise Unprocessable("Say why the count differs", code="count_reason_required")
    n = ctx.db.execute(update(LabItem).where(LabItem.id == i.id, LabItem.version == i.version)
                       .values(quantity=LabItem.quantity + delta, version=LabItem.version + 1)).rowcount
    if n != 1:
        raise Conflict("Stock changed since you looked", code="version_conflict")
    ctx.db.refresh(i)
    m = LabMovement(tenant_id=ctx.tenant_id, item_id=i.id, kind=body.kind, delta=delta, balance=i.quantity,
                    booking_id=body.booking_id, student_id=body.student_id, note=_c(body.note), created_by=ctx.user_id)
    ctx.db.add(m)
    ctx.db.flush()
    ctx.audit(f"lab.item_{body.kind}", "lab_item", i.id, after={"delta": delta, "balance": i.quantity,
                                                                "student_id": str(body.student_id) if body.student_id else None})
    return {"item": _item_out(i), "movement_id": str(m.id)}


@router.get("/labs/{lab_id}/movements")
def movements(lab_id: uuid.UUID, kind: str | None = None, ctx: Ctx = access(FL, "campus.lab.read")):
    from ..students.models import Student

    lab = _lab(ctx, lab_id)
    stmt = (select(LabMovement, LabItem).join(LabItem, LabItem.id == LabMovement.item_id)
            .where(LabItem.lab_id == lab.id))
    if kind:
        stmt = stmt.where(LabMovement.kind == kind)
    out = []
    for m, i in ctx.db.execute(stmt.order_by(LabMovement.created_at.desc()).limit(300)):
        st = ctx.db.get(Student, m.student_id) if m.student_id else None
        out.append({"id": str(m.id), "item": i.name, "unit": i.unit, "kind": m.kind, "delta": m.delta,
                    "balance": m.balance, "note": m.note, "student": st.full_name if st else None,
                    "admission_no": st.admission_no if st else None, "at": m.created_at.isoformat()})
    return {"items": out}


# --------------------------------------------------------------------------------------------- bookings
@router.get("/labs/{lab_id}/bookings")
def bookings(lab_id: uuid.UUID, from_date: date | None = None, days: int = 7, ctx: Ctx = access(FL, "campus.lab.read")):
    lab = _lab(ctx, lab_id)
    start = from_date or institution_today()
    end = start + timedelta(days=max(1, min(days, 62)))
    rows = ctx.db.scalars(select(LabBooking).where(LabBooking.lab_id == lab.id, LabBooking.on_date >= start,
                                                   LabBooking.on_date < end)
                          .order_by(LabBooking.on_date, LabBooking.start_period))
    return {"lab": _lab_out(lab), "from": start.isoformat(), "to": end.isoformat(),
            "items": [_booking_out(ctx, b) for b in rows]}


@router.post("/labs/{lab_id}/bookings", status_code=201)
def book(lab_id: uuid.UUID, body: BookingIn, ctx: Ctx = access(FL, "campus.lab.operate")):
    lab = ctx.db.scalar(select(Lab).where(Lab.id == lab_id).with_for_update())  # serialise bookings per lab
    if lab is None or (lab.campus_id and not campus_allowed(ctx, lab.campus_id)):
        raise NotFound("Lab not found")
    if not lab.active:
        raise Conflict("This lab is closed for bookings", code="lab_inactive")
    if body.on_date < institution_today():
        raise Unprocessable("Cannot book a day that has passed", code="date_in_past")
    if body.section_id and ctx.db.get(Section, body.section_id) is None:
        raise NotFound("Class not found")
    clash = ctx.db.scalar(select(LabBooking).where(LabBooking.lab_id == lab.id, LabBooking.on_date == body.on_date,
                                                   LabBooking.status == "booked",
                                                   LabBooking.start_period <= body.end_period,
                                                   LabBooking.end_period >= body.start_period))
    if clash:
        raise Conflict("The lab is already booked for those periods", code="lab_booked",
                       details=_booking_out(ctx, clash))
    b = LabBooking(tenant_id=ctx.tenant_id, lab_id=lab.id, section_id=body.section_id, on_date=body.on_date,
                   start_period=body.start_period, end_period=body.end_period, purpose=clean_plain(body.purpose),
                   created_by=ctx.user_id)
    ctx.db.add(b)
    ctx.db.flush()
    ctx.audit("lab.booked", "lab_booking", b.id, after={"lab": lab.name, "on_date": body.on_date.isoformat()})
    return _booking_out(ctx, b)


@router.post("/lab-bookings/{booking_id}/cancel")
def cancel_booking(booking_id: uuid.UUID, body: CancelIn, ctx: Ctx = access(FL, "campus.lab.operate")):
    b = ctx.db.get(LabBooking, booking_id)
    if b is None:
        raise NotFound("Booking not found")
    _lab(ctx, b.lab_id)
    if b.created_by != ctx.user_id and not ctx.principal.has("campus.lab.administer"):
        raise Forbidden("Only the person who booked or lab staff can cancel", code="not_your_booking")
    if b.status != "booked":
        raise Conflict("This booking is not active", code="invalid_state")
    b.status, b.cancel_reason = "cancelled", clean_plain(body.reason)
    ctx.audit("lab.booking_cancelled", "lab_booking", b.id, reason=b.cancel_reason)
    return _booking_out(ctx, b)


@router.get("/labs/sections")
def lab_sections(ctx: Ctx = access(FL, "campus.lab.operate")):
    """Classes the caller may book a lab for (this year's taught or class-teacher classes; all for staff-wide roles)."""
    from ..academics.routes_ops import _my_sections

    return [{"id": s["id"], "name": s["name"], "year": s["year"]} for s in _my_sections(ctx) if s["year_status"] == "active"]
