"""SEC-09 object-level authorisation helpers.

Every lookup of a student-linked record goes through student_scope()/get_student(): tenant (RLS) +
campus membership + relationship (guardian link, own record, assigned class) are all verified.
Inaccessible records return 404 (not 403) so IDs cannot be probed.
"""
from __future__ import annotations

import uuid

from sqlalchemy import Select, exists, or_, select

from aakshara.core.clock import institution_today

from .access import Ctx
from .errors import NotFound

STAFF_WIDE_ROLES = {"institution_owner", "principal", "campus_admin", "accountant", "cashier", "auditor",
                    "exam_controller", "admission_counsellor", "migration_admin", "hod", "lms_coordinator",
                    "transport_manager", "librarian", "hostel_warden", "placement_officer", "clinic", "counsellor",
                    "gate_security", "hr", "studio_admin", "store_manager"}


def student_scope(ctx: Ctx) -> Select:
    """SELECT of student ids the current principal may see."""
    from ..modules.academics.models import Enrollment, Section, TeachingAssignment
    from ..modules.students.models import Guardian, GuardianStudent, Student

    p = ctx.principal
    roles = set(p.roles)
    conds = []
    if roles & STAFF_WIDE_ROLES:
        conds.append(Student.campus_id.in_(p.campus_ids) if p.campus_ids else Student.id.isnot(None))
    if "faculty" in roles:
        assigned_sections = select(TeachingAssignment.section_id).where(TeachingAssignment.user_id == p.user_id)
        class_teacher = select(Section.id).where(Section.class_teacher_user_id == p.user_id)
        conds.append(exists(select(Enrollment.id).where(
            Enrollment.student_id == Student.id, Enrollment.status == "active",
            or_(Enrollment.section_id.in_(assigned_sections), Enrollment.section_id.in_(class_teacher)))))
    if "guardian" in roles:
        today = institution_today()
        conds.append(exists(select(GuardianStudent.id).join(Guardian, Guardian.id == GuardianStudent.guardian_id).where(
            GuardianStudent.student_id == Student.id, Guardian.user_id == p.user_id, GuardianStudent.can_view.is_(True),
            GuardianStudent.verified.is_(True),
            or_(GuardianStudent.valid_to.is_(None), GuardianStudent.valid_to >= today),
            or_(Student.is_adult.is_(False), Student.guardian_visibility != "none"))))
    if "student" in roles:
        conds.append(Student.user_id == p.user_id)
    if "driver" in roles:
        from ..modules.campus.models import Driver, TransportAllocation, TransportRoute

        mine = select(TransportRoute.id).join(Driver, Driver.id == TransportRoute.driver_id).where(Driver.user_id == p.user_id)
        conds.append(exists(select(TransportAllocation.id).where(
            TransportAllocation.student_id == Student.id, TransportAllocation.active.is_(True),
            TransportAllocation.route_id.in_(mine))))
    if not conds:
        return select(Student.id).where(Student.id.is_(None))
    return select(Student.id).where(or_(*conds))


def can_see_student(ctx: Ctx, student_id: uuid.UUID) -> bool:
    from ..modules.students.models import Student

    return ctx.db.scalar(select(Student.id).where(Student.id == student_id, Student.id.in_(student_scope(ctx)))) is not None


def get_student(ctx: Ctx, student_id: uuid.UUID):
    from ..modules.students.models import Student

    s = ctx.db.scalar(select(Student).where(Student.id == student_id, Student.id.in_(student_scope(ctx))))
    if s is None:
        raise NotFound("Student not found")
    return s


def guardian_can_pay(ctx: Ctx, student_id: uuid.UUID) -> bool:
    from ..modules.students.models import Guardian, GuardianStudent

    p = ctx.principal
    if "guardian" not in p.roles:
        return False
    return ctx.db.scalar(select(GuardianStudent.id).join(Guardian, Guardian.id == GuardianStudent.guardian_id).where(
        GuardianStudent.student_id == student_id, Guardian.user_id == p.user_id, GuardianStudent.can_pay.is_(True),
        GuardianStudent.verified.is_(True))) is not None


def campus_allowed(ctx: Ctx, campus_id: uuid.UUID | None) -> bool:
    p = ctx.principal
    return not p.campus_ids or campus_id in p.campus_ids


SENSITIVE_STUDENT_FIELDS = {"blood_group", "address", "date_of_birth"}
SENSITIVE_READERS = {"institution_owner", "principal", "campus_admin", "clinic"}
# Minimum necessary (V4-30.11): clinic sees health-relevant fields but not the home address; operational roles never
# see institution-defined custom fields, which may hold anything.
FIELD_READERS = {"address": SENSITIVE_READERS - {"clinic"}}
OPERATIONAL_ROLES = {"clinic", "gate_security", "transport_manager", "librarian", "driver", "hostel_warden", "store_manager"}


def mask_student(ctx: Ctx, data: dict) -> dict:
    """Field-level masking: health/identity/address only for authorised roles or own guardians/self."""
    p = ctx.principal
    roles = set(p.roles)
    if "guardian" in roles or "student" in roles:
        return data
    out = {}
    for k, v in data.items():
        readers = FIELD_READERS.get(k, SENSITIVE_READERS) if k in SENSITIVE_STUDENT_FIELDS else None
        if readers is not None and v is not None and not roles & readers:
            v = "[restricted]"
        elif k == "custom" and v and roles and roles <= OPERATIONAL_ROLES:
            v = "[restricted]"
        out[k] = v
    return out

