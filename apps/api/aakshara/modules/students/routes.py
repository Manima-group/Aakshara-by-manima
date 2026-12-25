"""Student records, guardians, pickup authorisation (V4-07) with object-level authorisation (SEC-09)."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Query
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import or_, select

from aakshara.core.clock import institution_today

from ...config import get_settings
from ...core.access import Ctx, access, new_token, token_hash
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.outbox import emit
from ...core.pagination import paginate
from ...core.scope import campus_allowed, get_student, mask_student, student_scope
from ...core.text import clean_plain
from ..academics.models import Enrollment, Grade, Program, Section
from ..identity.models import PasswordResetToken, User
from ..tenancy.models import Campus, Membership, Tenant
from .models import AuthorizedPickup, Guardian, GuardianStudent, Student, StudentEvent

router = APIRouter(prefix="/api/v1/students", tags=["students"])


def student_out(ctx: Ctx, s: Student, *, detail: bool = False) -> dict:
    d = {"id": str(s.id), "admission_no": s.admission_no, "first_name": s.first_name, "last_name": s.last_name,
         "full_name": s.full_name, "status": s.status, "campus_id": str(s.campus_id), "is_adult": s.is_adult,
         "version": s.version}
    if detail:
        d.update({"date_of_birth": s.date_of_birth.isoformat() if s.date_of_birth else None, "gender": s.gender,
                  "house": s.house, "blood_group": s.blood_group, "address": s.address,
                  "guardian_visibility": s.guardian_visibility, "custom": s.custom})
        enr = ctx.db.execute(select(Enrollment, Section).join(Section, Section.id == Enrollment.section_id)
                             .where(Enrollment.student_id == s.id).order_by(Enrollment.created_at.desc())).all()
        d["enrollments"] = [{"id": str(e.id), "academic_year_id": str(e.academic_year_id), "section": sec.name,
                             "section_id": str(sec.id), "semester": sec.semester, "roll_no": e.roll_no, "status": e.status}
                            for e, sec in enr]
    return mask_student(ctx, d)


@router.get("")
def list_students(q: str | None = Query(default=None, max_length=80), status: str | None = Query(default=None, max_length=20),
                  section_id: uuid.UUID | None = None, cursor: str | None = None, limit: int = 50,
                  sort: str | None = Query(default=None, max_length=30),
                  ctx: Ctx = access("student.master", "students.student.read")):
    stmt = select(Student).where(Student.id.in_(student_scope(ctx)))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Student.first_name.ilike(like), Student.last_name.ilike(like), Student.admission_no.ilike(like)))
    if status:
        stmt = stmt.where(Student.status == status)
    if section_id:
        stmt = stmt.where(Student.id.in_(select(Enrollment.student_id).where(Enrollment.section_id == section_id,
                                                                              Enrollment.status == "active")))
    page = paginate(ctx.db, stmt, cursor=cursor, limit=limit, sort=sort, default="admission_no",
                    allowed={"admission_no": Student.admission_no, "first_name": Student.first_name,
                             "created_at": Student.created_at}, tiebreak=Student.id)
    return {"items": [student_out(ctx, r[0]) for r in page["rows"]], "next_cursor": page["next_cursor"],
            "total": page["total"], "total_capped": page["total_capped"], "scope": "authorised records only"}


@router.get("/mine")
def my_students(ctx: Ctx = access("guardian.access", "students.student.read")):
    """Guardian child switcher / student self."""
    rows = ctx.db.scalars(select(Student).where(Student.id.in_(student_scope(ctx))).order_by(Student.first_name))
    return [student_out(ctx, s) for s in rows]


@router.get("/{student_id}")
def get_one(student_id: uuid.UUID, ctx: Ctx = access("student.master", "students.student.read")):
    s = get_student(ctx, student_id)
    return student_out(ctx, s, detail=True)


class StudentIn(BaseModel):
    campus_id: uuid.UUID
    admission_no: str = Field(pattern=r"^[A-Za-z0-9/_-]{1,40}$")
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(default="", max_length=100)
    date_of_birth: date | None = None
    gender: str | None = Field(default=None, max_length=20)
    is_adult: bool = False
    section_id: uuid.UUID | None = None
    roll_no: str | None = Field(default=None, max_length=20)

    @field_validator("first_name", "last_name")
    @classmethod
    def _c(cls, v):
        return clean_plain(v)


@router.post("", status_code=201)
def create_student(body: StudentIn, ctx: Ctx = access("student.master", "students.student.create")):
    if not campus_allowed(ctx, body.campus_id) or ctx.db.get(Campus, body.campus_id) is None:
        raise Unprocessable("Campus not available", code="campus_not_allowed")
    from ..entitlements.quota import reserve

    reserve(ctx.db, ctx.tenant_id, "student.master", 1, f"student:{body.admission_no}")
    s = Student(tenant_id=ctx.tenant_id, campus_id=body.campus_id, admission_no=body.admission_no,
                first_name=body.first_name, last_name=body.last_name, date_of_birth=body.date_of_birth,
                gender=body.gender, is_adult=body.is_adult, created_by=ctx.user_id)
    ctx.db.add(s)
    ctx.db.flush()
    if body.section_id:
        sec = ctx.db.get(Section, body.section_id)
        if sec is None or sec.campus_id != body.campus_id:
            raise Unprocessable("Section not in campus", code="section_invalid")
        ctx.db.add(Enrollment(tenant_id=ctx.tenant_id, student_id=s.id, academic_year_id=sec.academic_year_id,
                              section_id=sec.id, roll_no=body.roll_no, source="manual"))
    ctx.db.add(StudentEvent(tenant_id=ctx.tenant_id, student_id=s.id, kind="created", detail={"source": "manual"}))
    ctx.audit("student.created", "student", s.id, after={"admission_no": s.admission_no})
    return {"id": str(s.id)}


class StudentPatch(BaseModel):
    version: int
    first_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, max_length=100)
    house: str | None = Field(default=None, max_length=40)
    guardian_visibility: str | None = Field(default=None, pattern=r"^(full|summary|none)$")
    address: str | None = Field(default=None, max_length=500)
    blood_group: str | None = Field(default=None, pattern=r"^(A|B|AB|O)[+-]$")


class VisibilityIn(BaseModel):
    policy: str = Field(pattern=r"^(full|summary|none)$")


@router.put("/me/guardian-visibility")
def set_my_guardian_visibility(body: VisibilityIn, ctx: Ctx = access("student.master", "students.student.read")):
    """An adult student decides what linked guardians may see (V4-07.01.03): full, summary, or none. Minors cannot
    change it; staff keep their normal access."""
    s = ctx.db.scalar(select(Student).where(Student.user_id == ctx.user_id).with_for_update())
    if s is None:
        raise NotFound("No student record for this account")
    if not s.is_adult:
        raise Unprocessable("Guardian visibility can be changed only by adult students", code="not_adult")
    before = s.guardian_visibility
    s.guardian_visibility, s.version = body.policy, s.version + 1
    ctx.audit("student.guardian_visibility_changed", "student", s.id, before={"policy": before},
              after={"policy": body.policy})
    return {"guardian_visibility": s.guardian_visibility}


@router.patch("/{student_id}")
def update_student(student_id: uuid.UUID, body: StudentPatch, ctx: Ctx = access("student.master", "students.student.update")):
    s = get_student(ctx, student_id)
    if s.version != body.version:
        raise Conflict("Record changed by someone else", code="stale_version", details={"current_version": s.version})
    data = body.model_dump(exclude_unset=True, exclude={"version"})
    if ({"address", "blood_group"} & data.keys()) and "students.sensitive.update" not in ctx.principal.permissions:
        raise Unprocessable("Not permitted to edit restricted fields", code="field_not_permitted")
    if "guardian_visibility" in data and not s.is_adult:
        raise Unprocessable("Guardian visibility policy applies to adult students only", code="not_adult")
    before = {k: getattr(s, k) for k in data}
    for k, v in data.items():
        setattr(s, k, clean_plain(v) if isinstance(v, str) else v)
    s.version += 1
    ctx.audit("student.updated", "student", s.id, before=before, after=data)
    return {"id": str(s.id), "version": s.version}


class LifecycleIn(BaseModel):
    action: str = Field(pattern=r"^(withdraw|readmit|graduate|alumni|defer|transfer_out)$")
    reason: str = Field(min_length=5, max_length=1000)
    section_id: uuid.UUID | None = None  # readmit: the class/section to rejoin
    override_clearance: bool = False  # principal/owner only; reason is recorded
    issue_tc: bool = True  # transfer_out/withdraw: request a Transfer Certificate for approval


CLEARANCE_ACTIONS = {"graduate", "transfer_out", "withdraw"}
OVERRIDE_ROLES = {"principal", "institution_owner"}


def clearance_items(ctx: Ctx, s: Student, action: str) -> list[dict]:
    """No-dues check across departments. Each item: dept, label, status clear|pending, detail."""
    from ..campus.models import BedAllocation, Loan, TransportAllocation
    from ..finance.service import student_balance

    due = student_balance(ctx.db, s.id)["due_minor"]
    items = [{"dept": "fees", "label": "Fees", "status": "pending" if due > 0 else "clear",
              "detail": f"\u20b9{due / 100:,.2f} due" if due > 0 else "No dues", "amount_minor": due}]
    loans = ctx.db.scalars(select(Loan).where(Loan.borrower_type == "student", Loan.borrower_id == s.id,
                                              Loan.returned_at.is_(None))).all()
    fines = sum(x.fine_minor for x in ctx.db.scalars(select(Loan).where(
        Loan.borrower_type == "student", Loan.borrower_id == s.id, Loan.fine_waived.is_(False))))
    lib = ([f"{len(loans)} book(s) not returned"] if loans else []) + (["fines due"] if fines else [])
    items.append({"dept": "library", "label": "Library", "status": "pending" if lib else "clear",
                  "detail": " · ".join(lib) or "No books out"})
    bed = ctx.db.scalar(select(BedAllocation.id).where(BedAllocation.student_id == s.id, BedAllocation.active.is_(True)))
    items.append({"dept": "hostel", "label": "Hostel", "status": "pending" if bed else "clear",
                  "detail": "Room not vacated" if bed else "No room"})
    bus = ctx.db.scalar(select(TransportAllocation.id).where(TransportAllocation.student_id == s.id,
                                                             TransportAllocation.active.is_(True)))
    items.append({"dept": "transport", "label": "Transport", "status": "pending" if bus else "clear",
                  "detail": "Bus seat still allotted" if bus else "No bus seat"})
    if action == "graduate":
        prog = ctx.db.scalar(select(Program).join(Section, Section.program_id == Program.id).join(
            Enrollment, Enrollment.section_id == Section.id).where(Enrollment.student_id == s.id))
        if prog is not None:  # college: credits and backlogs from the transcript
            from ..exams.routes import graduation_audit

            au = graduation_audit(s.id, ctx)
            bl = f", backlogs: {', '.join(au['open_backlogs'])}" if au["open_backlogs"] else ""
            items.append({"dept": "academics", "label": "Credits & backlogs",
                          "status": "clear" if au["eligible"] else "pending",
                          "detail": f"{au['credits_earned']} of {au['credits_required']} credits{bl}"})
    return items


@router.get("/{student_id}/clearance")
def clearance(student_id: uuid.UUID, action: str = Query(default="graduate", pattern=r"^(graduate|transfer_out|withdraw)$"),
              ctx: Ctx = access("student.master", "students.student.transfer")):
    s = get_student(ctx, student_id)
    items = clearance_items(ctx, s, action)
    return {"student_id": str(s.id), "action": action, "clear": all(i["status"] != "pending" for i in items),
            "items": items, "can_override": bool(set(ctx.principal.roles) & OVERRIDE_ROLES)}


class CampusTransferIn(BaseModel):
    to_section_id: uuid.UUID
    reason: str = Field(min_length=5, max_length=1000)


class TransferDecisionIn(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=500)


def _ctr_out(r) -> dict:
    return {"id": str(r.id), "student_id": str(r.student_id), "from_campus_id": str(r.from_campus_id),
            "to_campus_id": str(r.to_campus_id), "to_section_id": str(r.to_section_id), "reason": r.reason,
            "status": r.status, "requested_by": str(r.created_by) if r.created_by else None,
            "decided_by": str(r.decided_by) if r.decided_by else None}


def _transfer_target(ctx: Ctx, s: Student, section_id: uuid.UUID) -> tuple[Section, Enrollment]:
    from ..academics.models import AcademicYear
    from ..academics.routes import assert_year_editable

    if s.status != "active":
        raise Conflict("Only active students can change campus", code="invalid_transition")
    target = ctx.db.get(Section, section_id)
    if target is None or not campus_allowed(ctx, target.campus_id):
        raise NotFound("Section not found")
    if target.campus_id == s.campus_id:
        raise Unprocessable("The class is on the student's current campus", code="same_campus")
    cur = ctx.db.scalar(select(Enrollment).where(Enrollment.student_id == s.id, Enrollment.status == "active",
                                                 Enrollment.academic_year_id == target.academic_year_id)
                        .with_for_update())
    if cur is None:
        raise Conflict("No active enrollment in that academic year", code="no_active_enrollment")
    assert_year_editable(ctx.db.get(AcademicYear, target.academic_year_id), "enrollment")
    return target, cur


@router.post("/{student_id}/campus-transfer", status_code=201)
def campus_transfer(student_id: uuid.UUID, body: CampusTransferIn,
                    ctx: Ctx = access("student.master", "students.student.transfer")):
    """Ask to move a student to a class on another campus in the same year (V4-07.03.05, V4-07.05.04). Nothing moves
    until a different person who can act for the destination campus approves."""
    from .models import CampusTransferRequest

    s = get_student(ctx, student_id)  # origin scope: the requester must be able to see the student
    target, _ = _transfer_target(ctx, s, body.to_section_id)
    if ctx.db.scalar(select(CampusTransferRequest.id).where(CampusTransferRequest.student_id == s.id,
                                                           CampusTransferRequest.status == "pending")):
        raise Conflict("A campus transfer is already waiting", code="transfer_pending")
    r = CampusTransferRequest(tenant_id=ctx.tenant_id, student_id=s.id, from_campus_id=s.campus_id,
                              to_campus_id=target.campus_id, to_section_id=target.id, reason=clean_plain(body.reason),
                              created_by=ctx.user_id)
    ctx.db.add(r)
    ctx.db.flush()
    ctx.audit("student.campus_transfer_requested", "student", s.id, after=_ctr_out(r), reason=body.reason)
    return _ctr_out(r)


@router.get("/campus-transfers/pending")
def pending_transfers(ctx: Ctx = access("student.master", "students.student.transfer")):
    from .models import CampusTransferRequest

    rows = ctx.db.execute(select(CampusTransferRequest, Student).join(Student, Student.id == CampusTransferRequest.student_id)
                          .where(CampusTransferRequest.status == "pending")).all()
    return [{**_ctr_out(r), "full_name": st.full_name, "admission_no": st.admission_no,
             "can_decide": r.created_by != ctx.user_id and campus_allowed(ctx, r.to_campus_id)}
            for r, st in rows if campus_allowed(ctx, r.from_campus_id) or campus_allowed(ctx, r.to_campus_id)]


@router.post("/campus-transfers/{request_id}/decide")
def decide_transfer(request_id: uuid.UUID, body: TransferDecisionIn,
                    ctx: Ctx = access("student.master", "students.student.transfer")):
    from .models import CampusTransferRequest

    r = ctx.db.scalar(select(CampusTransferRequest).where(CampusTransferRequest.id == request_id).with_for_update())
    if r is None or not campus_allowed(ctx, r.to_campus_id):
        raise NotFound("Request not found")
    if r.created_by == ctx.user_id:
        raise Forbidden("A different person must approve the transfer", code="separation_of_duties")
    if r.status != "pending":
        raise Conflict("Already decided", code="invalid_state")
    s = ctx.db.get(Student, r.student_id)
    r.status, r.decided_by, r.decided_at, r.decision_note = ("approved" if body.approve else "rejected"), ctx.user_id, \
        datetime.now(UTC), body.note
    if not body.approve:
        ctx.audit("student.campus_transfer_rejected", "student", s.id, after=_ctr_out(r), reason=body.note)
        return {**_ctr_out(r), "student": None}
    if s.campus_id != r.from_campus_id:
        raise Conflict("The student has moved since this was asked", code="stale_request")
    target, cur = _transfer_target(ctx, s, r.to_section_id)
    before = {"campus_id": str(s.campus_id), "section_id": str(cur.section_id)}
    cur.status = "transferred"
    ctx.db.flush()
    ctx.db.add(Enrollment(tenant_id=ctx.tenant_id, student_id=s.id, academic_year_id=target.academic_year_id,
                          section_id=target.id, status="active", source="campus_transfer", created_by=ctx.user_id))
    s.campus_id = target.campus_id
    s.version += 1
    after = {"campus_id": str(target.campus_id), "section_id": str(target.id)}
    ctx.db.add(StudentEvent(tenant_id=ctx.tenant_id, student_id=s.id, kind="campus_transfer",
                            detail={**after, "from": before, "approved_by": str(ctx.user_id)}, reason=r.reason,
                            created_by=ctx.user_id))
    ctx.audit("student.campus_transferred", "student", s.id, before=before, after=after, reason=body.note or r.reason)
    ctx.db.flush()
    return {**_ctr_out(r), "student": student_out(ctx, s, detail=True)}


@router.post("/{student_id}/lifecycle")
def lifecycle(student_id: uuid.UUID, body: LifecycleIn, ctx: Ctx = access("student.master", "students.student.transfer")):
    s = get_student(ctx, student_id)
    new = {"withdraw": "withdrawn", "readmit": "active", "graduate": "graduated", "alumni": "alumni",
           "defer": "deferred", "transfer_out": "transferred"}[body.action]
    allowed = {"withdraw": {"active", "deferred"}, "readmit": {"withdrawn", "deferred", "transferred"},
               "graduate": {"active"}, "alumni": {"graduated"}, "defer": {"active"}, "transfer_out": {"active"}}
    if s.status not in allowed[body.action]:
        raise Conflict(f"Cannot {body.action} a student with status {s.status}", code="invalid_transition")
    detail: dict = {}
    if body.action in CLEARANCE_ACTIONS:
        pending = [i for i in clearance_items(ctx, s, body.action) if i["status"] == "pending"]
        if pending and not body.override_clearance:
            raise Conflict("Departments have not cleared this student yet", code="clearance_pending", details=pending)
        if pending:
            if not set(ctx.principal.roles) & OVERRIDE_ROLES:
                raise Forbidden("Only the principal or owner can override clearance", code="override_not_allowed")
            detail["clearance_overridden"] = [i["dept"] for i in pending]
    target = None
    if body.action == "readmit":
        if body.section_id is None:
            raise Unprocessable("Choose the class to rejoin", code="section_required")
        target = ctx.db.get(Section, body.section_id)
        if target is None or not campus_allowed(ctx, target.campus_id):
            raise NotFound("Section not found")
    before = s.status
    s.status = new
    s.version += 1
    if new in ("withdrawn", "transferred", "deferred", "graduated"):
        for e in ctx.db.scalars(select(Enrollment).where(Enrollment.student_id == s.id, Enrollment.status == "active")):
            e.status = {"transferred": "transferred", "graduated": "completed"}.get(new, "withdrawn")
    if target is not None:
        existing = ctx.db.scalar(select(Enrollment).where(Enrollment.student_id == s.id,
                                                          Enrollment.academic_year_id == target.academic_year_id))
        if existing is None:
            ctx.db.add(Enrollment(tenant_id=ctx.tenant_id, student_id=s.id, academic_year_id=target.academic_year_id,
                                  section_id=target.id, status="active", source="readmission", created_by=ctx.user_id))
        else:
            existing.section_id, existing.status = target.id, "active"
        detail["section"] = target.name
    if body.action in ("transfer_out", "withdraw") and body.issue_tc:
        emit(ctx.db, "documents.issue_requested", f"tc:{s.id}:{s.version}",
             {"doc_type": "transfer_certificate", "subject_type": "student", "subject_id": str(s.id),
              "source_key": f"tc:{s.id}:{s.version}", "requested_by": str(ctx.user_id),
              "data": {"reason": body.reason, "leaving_date": institution_today().isoformat(), "admission_no": s.admission_no}},
             tenant_id=ctx.tenant_id)
        detail["tc_requested"] = True
    ctx.db.add(StudentEvent(tenant_id=ctx.tenant_id, student_id=s.id, kind=body.action, reason=body.reason,
                            detail={"from": before, "to": new, **detail}))
    ctx.audit("student.lifecycle", "student", s.id, before={"status": before}, after={"status": new, **detail},
              reason=body.reason)
    return {"status": new, **detail}


@router.get("/{student_id}/timeline")
def timeline(student_id: uuid.UUID, ctx: Ctx = access("student.master", "students.student.read")):
    s = get_student(ctx, student_id)
    return [{"kind": e.kind, "detail": e.detail, "reason": e.reason, "at": e.created_at.isoformat()}
            for e in ctx.db.scalars(select(StudentEvent).where(StudentEvent.student_id == s.id).order_by(StudentEvent.created_at))]


class GuardianIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    relationship: str = Field(pattern=r"^(mother|father|guardian|grandparent|sibling|other)$")
    phone: str | None = Field(default=None, pattern=r"^\+?[0-9 ]{7,20}$")
    email: EmailStr | None = None
    can_pay: bool = True
    is_primary: bool = False


@router.get("/{student_id}/guardians")
def guardians(student_id: uuid.UUID, ctx: Ctx = access("student.master", "students.guardian.read")):
    s = get_student(ctx, student_id)
    rows = ctx.db.execute(select(GuardianStudent, Guardian).join(Guardian, Guardian.id == GuardianStudent.guardian_id)
                          .where(GuardianStudent.student_id == s.id))
    out = []
    for gs, g in rows:
        out.append({"id": str(g.id), "full_name": g.full_name, "relationship": gs.relationship,
                    "phone": (g.phone[:2] + "******" + g.phone[-2:]) if g.phone else None,  # masked
                    "can_view": gs.can_view, "can_pay": gs.can_pay, "is_primary": gs.is_primary, "verified": gs.verified,
                    "valid_to": gs.valid_to.isoformat() if gs.valid_to else None,
                    "has_email": bool(g.email), "account": _account_state(ctx, g)})
    return out


def _account_state(ctx: Ctx, g: Guardian) -> str:
    """none: no login yet; invited: activation link sent, not used; active: guardian can sign in."""
    if g.user_id is None:
        return "none"
    u = ctx.db.get(User, g.user_id)
    return "active" if u and u.status == "active" and u.password_hash else "invited"


INVITE_DAYS = 7


@router.post("/{student_id}/guardians/{guardian_id}/invite")
def invite_guardian(student_id: uuid.UUID, guardian_id: uuid.UUID,
                    ctx: Ctx = access("student.master", "students.guardian.create")):
    """Send the guardian a one-time activation link (to the email on record). Using it sets a password and verifies
    every link this guardian has in this institution: possession of the link proves the contact belongs to them."""
    s = get_student(ctx, student_id)
    link = ctx.db.scalar(select(GuardianStudent).where(GuardianStudent.student_id == s.id,
                                                       GuardianStudent.guardian_id == guardian_id))
    g = ctx.db.get(Guardian, guardian_id)
    if link is None or g is None:
        raise NotFound("Guardian not linked to this student")
    if not g.email:
        raise Unprocessable("Add an email address for this guardian before sending an activation link",
                            code="guardian_email_required")
    user = ctx.db.get(User, g.user_id) if g.user_id else ctx.db.scalar(select(User).where(User.email == g.email.lower()))
    if user is None:
        user = User(email=g.email.lower(), full_name=g.full_name, status="invited")
        ctx.db.add(user)
        ctx.db.flush()
    if user.status == "active" and user.password_hash and link.verified:
        raise Conflict("This guardian already has an active, verified account", code="guardian_already_active")
    g.user_id = user.id
    m = ctx.db.scalar(select(Membership).where(Membership.tenant_id == ctx.tenant_id, Membership.user_id == user.id))
    if m is None:
        ctx.db.add(Membership(tenant_id=ctx.tenant_id, user_id=user.id, roles=["guardian"]))
    elif "guardian" not in (m.roles or []):
        m.roles = [*(m.roles or []), "guardian"]
    raw = new_token()
    expires = datetime.now(UTC) + timedelta(days=INVITE_DAYS)
    ctx.db.add(PasswordResetToken(user_id=user.id, token_hash=token_hash(raw), expires_at=expires))
    tenant = ctx.db.get(Tenant, ctx.tenant_id)
    url = f"{get_settings().public_base_url}/activate?t={tenant.slug}&token={raw}"
    emit(ctx.db, "identity.guardian_invite", f"guardian-invite:{g.id}:{expires.isoformat()}",
         {"user_id": str(user.id), "guardian_id": str(g.id), "student_id": str(s.id), "activation_url": url})
    ctx.audit("guardian.invited", "student", s.id, after={"guardian_id": str(g.id), "expires_at": expires.isoformat()})
    out = {"status": "invited", "email": g.email[:2] + "***" + g.email[g.email.index("@"):], "expires_at": expires.isoformat()}
    if get_settings().env != "production":
        out["activation_url"] = url  # sandbox delivery: shown to staff so the demo works without a mail provider
    return out


@router.post("/{student_id}/guardians", status_code=201)
def add_guardian(student_id: uuid.UUID, body: GuardianIn, ctx: Ctx = access("student.master", "students.guardian.create")):
    s = get_student(ctx, student_id)
    g = Guardian(tenant_id=ctx.tenant_id, full_name=clean_plain(body.full_name), phone=body.phone,
                 email=body.email.lower() if body.email else None)
    ctx.db.add(g)
    ctx.db.flush()
    ctx.db.add(GuardianStudent(tenant_id=ctx.tenant_id, guardian_id=g.id, student_id=s.id, relationship=body.relationship,
                               can_pay=body.can_pay, is_primary=body.is_primary, verified=False))
    ctx.audit("guardian.linked", "student", s.id, after={"guardian_id": str(g.id), "relationship": body.relationship})
    return {"guardian_id": str(g.id), "verified": False, "note": "Link is unverified until contact verification completes"}


class PickupIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    relation: str = Field(max_length=40)
    phone_last4: str | None = Field(default=None, pattern=r"^\d{4}$")
    valid_to: date | None = None
    guardian_id: uuid.UUID | None = None  # set when the pickup person is one of the child's guardians


@router.get("/{student_id}/pickups")
def pickups(student_id: uuid.UUID, ctx: Ctx = access("campus.gate", "campus.gate.read")):
    s = get_student(ctx, student_id)
    today = institution_today()
    return [{"id": str(p.id), "full_name": p.full_name, "relation": p.relation,
             "active": p.revoked_at is None and (p.valid_to is None or p.valid_to >= today)}
            for p in ctx.db.scalars(select(AuthorizedPickup).where(AuthorizedPickup.student_id == s.id))]


@router.post("/{student_id}/pickups", status_code=201)
def add_pickup(student_id: uuid.UUID, body: PickupIn, ctx: Ctx = access("campus.gate", "students.guardian.update")):
    s = get_student(ctx, student_id)
    if body.guardian_id is not None and ctx.db.scalar(select(GuardianStudent.id).where(
            GuardianStudent.guardian_id == body.guardian_id, GuardianStudent.student_id == s.id)) is None:
        raise Unprocessable("That person is not a guardian of this student", code="guardian_not_linked")
    p = AuthorizedPickup(tenant_id=ctx.tenant_id, student_id=s.id, full_name=clean_plain(body.full_name), relation=body.relation,
                         phone_last4=body.phone_last4, valid_to=body.valid_to, guardian_id=body.guardian_id)
    ctx.db.add(p)
    ctx.db.flush()  # the id is generated on insert; without this the response carried "None"
    ctx.audit("pickup.added", "student", s.id, after={"name": body.full_name, "pickup_id": str(p.id),
                                                       "guardian_id": str(body.guardian_id) if body.guardian_id else None})
    return {"id": str(p.id)}


class RevokeIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


@router.post("/{student_id}/pickups/{pickup_id}/revoke")
def revoke_pickup(student_id: uuid.UUID, pickup_id: uuid.UUID, body: RevokeIn,
                  ctx: Ctx = access("campus.gate", "students.guardian.update")):
    from datetime import UTC, datetime

    s = get_student(ctx, student_id)
    p = ctx.db.get(AuthorizedPickup, pickup_id)
    if p is None or p.student_id != s.id:
        raise NotFound("Pickup authorisation not found")
    p.revoked_at, p.revoked_reason = datetime.now(UTC), body.reason
    ctx.audit("pickup.revoked", "student", s.id, after={"pickup_id": str(p.id)}, reason=body.reason)
    return {"revoked": True}


_ = (Grade, Program)
