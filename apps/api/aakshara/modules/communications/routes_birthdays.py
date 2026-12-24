"""Birthday wishes (gap build 2026-12-24, D-BDAY-01).

- Teachers see birthdays of students in the classes they teach; HR and the office see staff birthdays.
- Only the day and month are shown, never the year or age: date of birth stays a sensitive field.
- A wish is an in-app message only (to the student and their guardians, or to the staff member). It goes through
  Connect, so preferences and migration mode apply. No SMS, WhatsApp or email is sent from here.
- One wish per sender per person per year; wishes can only be sent on the day.
- Someone born on 29 February is shown on 28 February in other years.
"""
from __future__ import annotations

import calendar
import uuid
from datetime import date, timedelta

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import extract, or_, select

from aakshara.core.clock import institution_today

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound
from ...core.scope import student_scope
from ...core.text import clean_plain
from ..academics.models import Enrollment, Section
from ..identity.models import User
from ..people.models import Employee
from ..students.models import GuardianStudent, Student
from . import service as connect
from .models import MessageDelivery

router = APIRouter(prefix="/api/v1/connect", tags=["connect-birthdays"])
FB = "connect.birthdays"
STAFF_READERS = {"institution_owner", "principal", "campus_admin", "hr", "hod"}


class WishIn(BaseModel):
    kind: str = Field(pattern="^(student|staff)$")
    id: uuid.UUID
    message: str | None = Field(default=None, max_length=300)


def _this_year(dob: date, year: int) -> date:
    if dob.month == 2 and dob.day == 29 and not calendar.isleap(year):
        return date(year, 2, 28)
    return date(year, dob.month, dob.day)


def _next(dob: date, today: date) -> date:
    d = _this_year(dob, today.year)
    return d if d >= today else _this_year(dob, today.year + 1)


def _window_filter(col, today: date, days: int):
    """(month, day) pairs in the window, plus 29 Feb when 28 Feb is in it in a non-leap year."""
    pairs = set()
    for k in range(days + 1):
        d = today + timedelta(days=k)
        pairs.add((d.month, d.day))
        if d.month == 2 and d.day == 28 and not calendar.isleap(d.year):
            pairs.add((2, 29))
    return or_(*[(extract("month", col) == m) & (extract("day", col) == dd) for m, dd in pairs])


def _sees_staff(ctx: Ctx) -> bool:
    return bool(set(ctx.principal.roles) & STAFF_READERS) or ctx.principal.has("people.employee.read")


def _wished(ctx: Ctx, kind: str, oid: uuid.UUID, year: int) -> bool:
    key = f"birthday:{year}:{kind}:{oid}:{ctx.user_id}"
    return ctx.db.scalar(select(MessageDelivery.id).where(MessageDelivery.dedupe_key.startswith(key)).limit(1)) is not None


@router.get("/birthdays")
def birthdays(days: int = 7, ctx: Ctx = access(FB, "connect.birthday.read")):
    days = max(0, min(days, 31))
    today = institution_today()
    out = []
    rows = ctx.db.execute(select(Student, Section.name).join(Enrollment, Enrollment.student_id == Student.id)
                          .join(Section, Section.id == Enrollment.section_id)
                          .where(Student.id.in_(student_scope(ctx)), Student.status == "active",
                                 Enrollment.status == "active", Student.date_of_birth.isnot(None),
                                 _window_filter(Student.date_of_birth, today, days))).all()
    seen = set()
    for st, sec in rows:
        if st.id in seen:
            continue
        seen.add(st.id)
        nxt = _next(st.date_of_birth, today)
        out.append({"kind": "student", "id": str(st.id), "name": st.full_name, "detail": sec,
                    "admission_no": st.admission_no, "on": nxt.strftime("%d %b"), "days_away": (nxt - today).days,
                    "wished_by_me": nxt == today and _wished(ctx, "student", st.id, today.year)})
    if _sees_staff(ctx):
        q = select(Employee).where(Employee.status.in_(("active", "notice")), Employee.date_of_birth.isnot(None),
                                   _window_filter(Employee.date_of_birth, today, days))
        if ctx.principal.campus_ids:
            q = q.where(or_(Employee.campus_id.is_(None), Employee.campus_id.in_(ctx.principal.campus_ids)))
        for e in ctx.db.scalars(q):
            nxt = _next(e.date_of_birth, today)
            out.append({"kind": "staff", "id": str(e.id), "name": e.full_name, "detail": e.employee_no,
                        "admission_no": None, "on": nxt.strftime("%d %b"), "days_away": (nxt - today).days,
                        "can_wish": e.user_id is not None,
                        "wished_by_me": nxt == today and _wished(ctx, "staff", e.id, today.year)})
    out.sort(key=lambda x: (x["days_away"], x["name"]))
    return {"today": today.isoformat(), "days": days, "items": out, "sees_staff": _sees_staff(ctx),
            "can_send": ctx.principal.has("connect.birthday.send")}


@router.post("/birthdays/wish", status_code=201)
def wish(body: WishIn, ctx: Ctx = access(FB, "connect.birthday.send")):
    today = institution_today()
    sender = ctx.db.get(User, ctx.user_id)
    note = clean_plain(body.message) if body.message else ""
    data = {"sender": sender.full_name if sender else "Your school", "message": note}
    recipients: list[tuple[str, uuid.UUID]] = []
    if body.kind == "student":
        st = ctx.db.scalar(select(Student).where(Student.id == body.id, Student.id.in_(student_scope(ctx))))
        if st is None:
            raise NotFound("Student not found")
        dob, name = st.date_of_birth, st.first_name
        recipients.append(("student", st.id))
        recipients += [("guardian", gid) for gid in ctx.db.scalars(
            select(GuardianStudent.guardian_id).where(GuardianStudent.student_id == st.id,
                                                      GuardianStudent.can_view.is_(True)))]
    else:
        if not _sees_staff(ctx):
            raise Forbidden("You cannot see staff birthdays", code="staff_birthdays_hidden")
        e = ctx.db.get(Employee, body.id)
        if e is None or (ctx.principal.campus_ids and e.campus_id and e.campus_id not in ctx.principal.campus_ids):
            raise NotFound("Staff member not found")
        if e.user_id is None:
            raise Conflict("This staff member has no login to receive the wish", code="no_login")
        dob, name = e.date_of_birth, e.full_name.split(" ")[0]
        recipients.append(("user", e.user_id))
    if dob is None or _this_year(dob, today.year) != today:
        raise Conflict("Wishes can only be sent on the birthday", code="not_birthday_today")
    if _wished(ctx, body.kind, body.id, today.year):
        raise Conflict("You have already sent a wish this year", code="already_wished")
    data["name"] = name
    sent = 0
    for rtype, rid in recipients:
        d = connect.send_notification(ctx.db, ctx.tenant_id, event="birthday_wish", recipient_type=rtype,
                                      recipient_id=rid, channel="inapp", template_key="birthday_wish", data=data,
                                      dedupe_key=f"birthday:{today.year}:{body.kind}:{body.id}:{ctx.user_id}:{rid}")
        sent += d.status != "suppressed"
    ctx.audit("birthday.wished", body.kind, body.id, after={"recipients": len(recipients)})
    return {"recipients": len(recipients), "delivered": sent}
