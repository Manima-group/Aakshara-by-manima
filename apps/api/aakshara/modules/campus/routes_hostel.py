"""Hostel rooms/beds (no double allocation), night attendance, leave, checkout; mess plans (V4-16)."""
from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select

from ...core.access import Ctx, access
from ...core.errors import Conflict, NotFound, Unprocessable
from ...core.outbox import emit
from ...core.scope import get_student, student_scope
from ...core.text import clean_plain
from ..students.models import Student
from .common import get_or_404, insert_or_conflict, now, staff_only
from .models import (
    BedAllocation,
    HostelBed,
    HostelLeave,
    HostelNightAttendance,
    HostelRoom,
    MessPlan,
    MessSubscription,
)

router = APIRouter(prefix="/api/v1/campus/hostel", tags=["campus-hostel"])
H = "campus.hostel"
MESS = "campus.mess"


class RoomIn(BaseModel):
    building: str = Field(min_length=1, max_length=60)
    code: str = Field(min_length=1, max_length=20)
    gender_policy: str = Field(default="any", pattern="^(any|female|male)$")
    accessible: bool = False
    beds: list[str] = Field(min_length=1, max_length=12)


class AllocIn(BaseModel):
    bed_id: uuid.UUID
    student_id: uuid.UUID
    start_date: date
    deposit_minor: int = Field(default=0, ge=0)


class CheckoutIn(BaseModel):
    damage_charges_minor: int = Field(default=0, ge=0)
    note: str | None = Field(default=None, max_length=300)


class NightIn(BaseModel):
    day: date
    entries: list[dict] = Field(min_length=1, max_length=2000)


class LeaveIn(BaseModel):
    student_id: uuid.UUID
    from_date: date
    to_date: date
    reason: str = Field(min_length=2, max_length=1000)

    @model_validator(mode="after")
    def _range(self):
        if self.to_date < self.from_date:
            raise ValueError("to_date before from_date")
        return self


class DecideIn(BaseModel):
    approve: bool


class PlanIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    monthly_fee_minor: int = Field(ge=0)
    meals: list[str] = Field(default_factory=list, max_length=6)


class SubIn(BaseModel):
    plan_id: uuid.UUID
    student_id: uuid.UUID


@router.post("/rooms", status_code=201)
def add_room(body: RoomIn, ctx: Ctx = access(H, "campus.hostel.administer")):
    room = insert_or_conflict(ctx, HostelRoom(building=clean_plain(body.building), code=clean_plain(body.code),
                                              gender_policy=body.gender_policy, accessible=body.accessible),
                              "room_exists", "Room already exists")
    for b in body.beds:
        insert_or_conflict(ctx, HostelBed(room_id=room.id, code=clean_plain(b)), "bed_exists", "Duplicate bed code")
    ctx.audit("hostel.room.created", "hostel_room", room.id)
    return {"id": str(room.id), "beds": len(body.beds)}


@router.get("/occupancy")
def occupancy(ctx: Ctx = access(H, "campus.hostel.read", self_service_ok=False)):
    staff_only(ctx)
    rows = ctx.db.execute(select(HostelRoom, HostelBed).join(HostelBed, HostelBed.room_id == HostelRoom.id)
                          .order_by(HostelRoom.building, HostelRoom.code, HostelBed.code)).all()
    occ = {a.bed_id: (a, st) for a, st in ctx.db.execute(
        select(BedAllocation, Student).join(Student, Student.id == BedAllocation.student_id)
        .where(BedAllocation.active.is_(True), BedAllocation.student_id.in_(student_scope(ctx))))}
    out = []
    for r, b in rows:
        a, st = occ.get(b.id, (None, None))
        out.append({"bed_id": str(b.id), "building": r.building, "room": r.code, "bed": b.code, "status": b.status,
                    "gender_policy": r.gender_policy, "accessible": r.accessible,
                    "allocation_id": str(a.id) if a else None, "student_id": str(st.id) if st else None,
                    "student": st.full_name if st else None, "admission_no": st.admission_no if st else None,
                    "since": a.start_date.isoformat() if a else None})
    return out


def _residents(ctx: Ctx) -> list[tuple[BedAllocation, Student, HostelBed, HostelRoom]]:
    return list(ctx.db.execute(
        select(BedAllocation, Student, HostelBed, HostelRoom).join(Student, Student.id == BedAllocation.student_id)
        .join(HostelBed, HostelBed.id == BedAllocation.bed_id).join(HostelRoom, HostelRoom.id == HostelBed.room_id)
        .where(BedAllocation.active.is_(True), BedAllocation.student_id.in_(student_scope(ctx)))
        .order_by(HostelRoom.building, HostelRoom.code, HostelBed.code)).all())


@router.get("/night-attendance")
def night_roll(day: date, ctx: Ctx = access(H, "campus.hostel.operate")):
    """Night roll for one date: every current resident with any status already recorded and approved leave."""
    res = _residents(ctx)
    ids = [st.id for _, st, _, _ in res]
    marks = {x.student_id: x.status for x in ctx.db.scalars(select(HostelNightAttendance).where(
        HostelNightAttendance.day == day, HostelNightAttendance.student_id.in_(ids)))}
    on_leave = set(ctx.db.scalars(select(HostelLeave.student_id).where(
        HostelLeave.student_id.in_(ids), HostelLeave.status == "approved",
        HostelLeave.from_date <= day, HostelLeave.to_date >= day)))
    return {"day": day.isoformat(), "taken": bool(marks),
            "residents": [{"student_id": str(st.id), "student": st.full_name, "admission_no": st.admission_no,
                           "room": f"{r.building} {r.code}-{b.code}", "status": marks.get(st.id),
                           "on_leave": st.id in on_leave} for _, st, b, r in res]}


@router.get("/leaves")
def list_leaves(status: str | None = "pending", ctx: Ctx = access(H, "campus.hostel.read")):
    q = select(HostelLeave, Student).join(Student, Student.id == HostelLeave.student_id).where(
        HostelLeave.student_id.in_(student_scope(ctx)))
    if status:
        q = q.where(HostelLeave.status == status)
    return [{"id": str(lv.id), "student_id": str(st.id), "student": st.full_name, "admission_no": st.admission_no,
             "from_date": lv.from_date.isoformat(), "to_date": lv.to_date.isoformat(), "reason": lv.reason,
             "status": lv.status, "requested_by_me": lv.created_by == ctx.user_id}
            for lv, st in ctx.db.execute(q.order_by(HostelLeave.from_date.desc()).limit(200))]


@router.post("/allocations", status_code=201)
def allocate(body: AllocIn, ctx: Ctx = access(H, "campus.hostel.administer")):
    s = get_student(ctx, body.student_id)
    bed = get_or_404(ctx, HostelBed, body.bed_id, "Bed", lock=True)  # serialise concurrent allocation of this bed
    if bed.status != "available":
        raise Conflict("Bed is not available", code="bed_unavailable", details={"status": bed.status})
    room = ctx.db.get(HostelRoom, bed.room_id)
    if room.gender_policy != "any" and s.gender and s.gender.lower() != room.gender_policy:
        raise Unprocessable("Room policy does not match", code="room_policy_mismatch")
    a = insert_or_conflict(ctx, BedAllocation(bed_id=bed.id, student_id=s.id, start_date=body.start_date,
                                              deposit_minor=body.deposit_minor),
                           "allocation_conflict", "Bed or student already has an active allocation")
    bed.status = "occupied"
    ctx.audit("hostel.allocated", "student", s.id, after={"bed": f"{room.building}/{room.code}/{bed.code}"})
    return {"id": str(a.id), "bed_id": str(bed.id), "student_id": str(s.id)}


@router.post("/allocations/{allocation_id}/checkout")
def checkout(allocation_id: uuid.UUID, body: CheckoutIn, ctx: Ctx = access(H, "campus.hostel.administer")):
    a = ctx.db.scalar(select(BedAllocation).where(BedAllocation.id == allocation_id).with_for_update())
    if a is None:
        raise NotFound("Allocation not found")
    get_student(ctx, a.student_id)
    if not a.active:
        raise Conflict("Already checked out", code="already_checked_out")
    bed = get_or_404(ctx, HostelBed, a.bed_id, "Bed", lock=True)
    a.active, a.checkout_at, a.damage_charges_minor = False, now(), body.damage_charges_minor
    bed.status = "available"
    if body.damage_charges_minor:
        emit(ctx.db, "finance.charge_requested", f"hostel-damage:{a.id}",
             {"source_key": f"hostel-damage:{a.id}", "student_id": str(a.student_id), "fee_head_code": "HOSTEL_DAMAGE", "amount_minor": body.damage_charges_minor,
              "currency": "INR", "reason": clean_plain(body.note or "Hostel checkout damage"),
              "source": {"type": "hostel_allocation", "id": str(a.id)}})
    ctx.audit("hostel.checkout", "student", a.student_id, after={"damage_charges_minor": body.damage_charges_minor})
    return {"id": str(a.id), "active": False, "deposit_minor": a.deposit_minor,
            "damage_charges_minor": a.damage_charges_minor}


@router.post("/night-attendance")
def night_attendance(body: NightIn, ctx: Ctx = access(H, "campus.hostel.operate")):
    saved = 0
    for e in body.entries:
        try:
            sid, st = uuid.UUID(str(e["student_id"])), str(e["status"])
        except (KeyError, ValueError) as exc:
            raise Unprocessable("Each entry needs student_id and status", code="invalid_entry") from exc
        if st not in ("present", "absent", "on_leave"):
            raise Unprocessable("Invalid status", code="invalid_status")
        get_student(ctx, sid)
        row = ctx.db.scalar(select(HostelNightAttendance).where(HostelNightAttendance.student_id == sid,
                                                                HostelNightAttendance.day == body.day))
        if row:
            row.status = st
        else:
            ctx.db.add(HostelNightAttendance(student_id=sid, day=body.day, status=st))
        saved += 1
    ctx.db.flush()
    absentees = ctx.db.scalars(select(HostelNightAttendance.student_id).where(
        HostelNightAttendance.day == body.day, HostelNightAttendance.status == "absent")).all()
    for sid in absentees:
        emit(ctx.db, "connect.notification_requested", f"hostel-absent:{sid}:{body.day}",
             {"template": "hostel_night_absent", "student_id": str(sid), "audience": "guardians",
              "day": body.day.isoformat()})
    return {"saved": saved, "absent": len(absentees)}


@router.post("/leaves", status_code=201)
def request_leave(body: LeaveIn, ctx: Ctx = access(H, "campus.hostel.read")):
    s = get_student(ctx, body.student_id)  # student self / guardian own child / warden
    lv = HostelLeave(student_id=s.id, from_date=body.from_date, to_date=body.to_date, reason=clean_plain(body.reason))
    ctx.db.add(lv)
    ctx.db.flush()
    return {"id": str(lv.id), "status": lv.status}


@router.post("/leaves/{leave_id}/decide")
def decide_leave(leave_id: uuid.UUID, body: DecideIn, ctx: Ctx = access(H, "campus.hostel.operate")):
    lv = get_or_404(ctx, HostelLeave, leave_id, "Leave")
    get_student(ctx, lv.student_id)
    if lv.status != "pending":
        raise Conflict("Leave already decided", code="already_decided")
    if lv.created_by == ctx.user_id:
        raise Conflict("Cannot decide your own request", code="self_approval_forbidden")
    lv.status = "approved" if body.approve else "rejected"
    ctx.audit("hostel.leave.decided", "student", lv.student_id, after={"status": lv.status})
    return {"id": str(lv.id), "status": lv.status}


@router.get("/my")
def my_hostel(ctx: Ctx = access(H, "campus.hostel.read")):
    out = []
    for s in ctx.db.scalars(select(Student).where(Student.id.in_(student_scope(ctx))).limit(20)):
        a = ctx.db.scalar(select(BedAllocation).where(BedAllocation.student_id == s.id, BedAllocation.active.is_(True)))
        if a:
            bed = ctx.db.get(HostelBed, a.bed_id)
            room = ctx.db.get(HostelRoom, bed.room_id)
            out.append({"student_id": str(s.id), "building": room.building, "room": room.code, "bed": bed.code})
    return out


@router.get("/mess/plans")
def list_plans(ctx: Ctx = access(MESS, "campus.hostel.read", self_service_ok=False)):
    staff_only(ctx)
    return [{"id": str(p.id), "name": p.name, "monthly_fee_minor": p.monthly_fee_minor, "meals": p.meals,
             "subscribers": ctx.db.scalar(select(func.count()).select_from(MessSubscription)
                                          .where(MessSubscription.plan_id == p.id, MessSubscription.active.is_(True)))}
            for p in ctx.db.scalars(select(MessPlan).order_by(MessPlan.name))]


@router.post("/mess/plans", status_code=201)
def add_plan(body: PlanIn, ctx: Ctx = access(MESS, "campus.hostel.administer")):
    p = MessPlan(name=clean_plain(body.name), monthly_fee_minor=body.monthly_fee_minor, meals=body.meals)
    ctx.db.add(p)
    ctx.db.flush()
    return {"id": str(p.id)}


@router.post("/mess/subscriptions", status_code=201)
def subscribe(body: SubIn, ctx: Ctx = access(MESS, "campus.hostel.administer")):
    s = get_student(ctx, body.student_id)
    get_or_404(ctx, MessPlan, body.plan_id, "Plan")
    sub = insert_or_conflict(ctx, MessSubscription(plan_id=body.plan_id, student_id=s.id), "already_subscribed",
                             "Student already has an active mess plan")
    return {"id": str(sub.id)}
