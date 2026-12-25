"""Admissions domain commands: seat reservation (transactional capacity lock), offers, conversion."""
from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ...core.errors import Conflict, NotFound, Unprocessable
from ..academics.models import Enrollment, Section
from ..students.models import Guardian, GuardianStudent, Student, StudentEvent
from .models import Application, ApplicationVersion, Offer, SeatPool, SeatReservation

HOLD_HOURS = 72


def now() -> datetime:
    return datetime.now(UTC)


def token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def new_public_token() -> tuple[str, str]:
    raw = secrets.token_urlsafe(32)
    return raw, token_hash(raw)


def next_application_no(db: Session, tenant_id: uuid.UUID) -> str:
    from ...core.models import NumberingSequence

    seq = db.scalar(select(NumberingSequence).where(NumberingSequence.series == "application",
                                                    NumberingSequence.period == "all").with_for_update())
    if seq is None:
        seq = NumberingSequence(tenant_id=tenant_id, series="application", period="all", prefix="APP-", next_value=1)
        db.add(seq)
        db.flush()
        seq = db.scalar(select(NumberingSequence).where(NumberingSequence.id == seq.id).with_for_update())
    n = seq.next_value
    seq.next_value += 1
    return f"{seq.prefix}{n:06d}"


def snapshot(db: Session, app: Application) -> None:
    db.add(ApplicationVersion(tenant_id=app.tenant_id, application_id=app.id, version_no=app.version, snapshot={
        "status": app.status, "student_first_name": app.student_first_name, "student_last_name": app.student_last_name,
        "student_dob": app.student_dob, "contact_email": app.contact_email, "contact_phone": app.contact_phone,
        "guardian_name": app.guardian_name, "data": app.data, "seat_pool_id": str(app.seat_pool_id)}))


def expire_holds(db: Session, pool_id: uuid.UUID) -> int:
    """Release expired holds. Caller holds the pool row lock."""
    n = 0
    for r in db.scalars(select(SeatReservation).where(SeatReservation.seat_pool_id == pool_id, SeatReservation.status == "held",
                                                      SeatReservation.expires_at < now())):
        r.status = "expired"
        n += 1
        for o in db.scalars(select(Offer).where(Offer.reservation_id == r.id, Offer.status.in_(["pending_approval", "issued"]))):
            o.status = "expired"
    if n:
        db.execute(update(SeatPool).where(SeatPool.id == pool_id).values(reserved=SeatPool.reserved - n))
    return n


def reserve_seat(db: Session, app: Application) -> SeatReservation:
    """SELECT ... FOR UPDATE on the pool row serialises concurrent reservations; CHECK constraint is the backstop."""
    pool = db.scalar(select(SeatPool).where(SeatPool.id == app.seat_pool_id).with_for_update())
    if pool is None:
        raise NotFound("Seat pool not found")
    existing = db.scalar(select(SeatReservation).where(SeatReservation.application_id == app.id,
                                                       SeatReservation.status.in_(["held", "confirmed"])))
    if existing:
        return existing
    expire_holds(db, pool.id)
    db.refresh(pool)
    if pool.reserved + pool.filled >= pool.capacity:
        raise Conflict("No seats available in this pool", code="seats_exhausted")
    pool.reserved += 1
    r = SeatReservation(tenant_id=app.tenant_id, seat_pool_id=pool.id, application_id=app.id,
                        expires_at=now() + timedelta(hours=HOLD_HOURS))
    db.add(r)
    db.flush()
    return r


def release_seat(db: Session, reservation: SeatReservation, status: str = "released") -> None:
    if reservation.status not in ("held", "confirmed"):
        return
    pool = db.scalar(select(SeatPool).where(SeatPool.id == reservation.seat_pool_id).with_for_update())
    if reservation.status == "held":
        pool.reserved -= 1
    else:
        pool.filled -= 1
    reservation.status = status


def convert(db: Session, app: Application, *, section_id: uuid.UUID, admission_no: str, actor: uuid.UUID | None) -> tuple[Student, bool]:
    """Accepted applicant -> single student identity + enrollment. Idempotent: returns (student, created)."""
    app = db.scalar(select(Application).where(Application.id == app.id).with_for_update())
    if app.student_id:
        return db.get(Student, app.student_id), False
    existing = db.scalar(select(Student).where(Student.source_application_id == app.id))
    if existing:
        app.student_id = existing.id
        return existing, False
    offer = db.scalar(select(Offer).where(Offer.application_id == app.id, Offer.status == "accepted"))
    if offer is None:
        raise Conflict("Application has no accepted offer", code="offer_not_accepted")
    pool = db.get(SeatPool, app.seat_pool_id)
    sec = db.get(Section, section_id)
    if sec is None or sec.academic_year_id != pool.academic_year_id or sec.campus_id != pool.campus_id \
            or (pool.grade_id and sec.grade_id != pool.grade_id) or (pool.program_id and sec.program_id != pool.program_id):
        raise Unprocessable("Section does not match the seat pool", code="section_mismatch")
    st = Student(tenant_id=app.tenant_id, campus_id=pool.campus_id, admission_no=admission_no,
                 first_name=app.student_first_name, last_name=app.student_last_name, source_application_id=app.id,
                 date_of_birth=date.fromisoformat(app.student_dob) if app.student_dob else None,
                 is_adult=app.applicant_type == "adult", created_by=actor)
    db.add(st)
    db.flush()
    if app.guardian_name and app.applicant_type != "adult":
        g = Guardian(tenant_id=app.tenant_id, full_name=app.guardian_name, phone=app.contact_phone, email=app.contact_email)
        db.add(g)
        db.flush()
        db.add(GuardianStudent(tenant_id=app.tenant_id, guardian_id=g.id, student_id=st.id, relationship="guardian",
                               is_primary=True, verified=False))
    n = db.scalar(select(func.count()).select_from(Enrollment).where(Enrollment.section_id == sec.id, Enrollment.status == "active"))
    if n >= sec.capacity:
        raise Conflict("Section is at capacity", code="capacity_full")
    db.add(Enrollment(tenant_id=app.tenant_id, student_id=st.id, academic_year_id=sec.academic_year_id, section_id=sec.id,
                      source="admission"))
    res = db.scalar(select(SeatReservation).where(SeatReservation.id == offer.reservation_id))
    pool = db.scalar(select(SeatPool).where(SeatPool.id == pool.id).with_for_update())
    if res.status == "held":
        res.status = "confirmed"
        pool.reserved -= 1
        pool.filled += 1
    offer.status = "converted"
    app.status = "enrolled"
    app.student_id = st.id
    db.add(StudentEvent(tenant_id=app.tenant_id, student_id=st.id, kind="admitted",
                        detail={"application_id": str(app.id), "application_no": app.application_no}))
    # Fees raised before admission (application fee, deposit) now belong to the student's account.
    from ..finance.models import Invoice, InvoiceLine

    inv_ids = list(db.scalars(select(Invoice.id).where(Invoice.applicant_ref == app.application_no,
                                                       Invoice.student_id.is_(None))))
    if inv_ids:
        db.execute(update(Invoice).where(Invoice.id.in_(inv_ids)).values(student_id=st.id, campus_id=st.campus_id))
        db.execute(update(InvoiceLine).where(InvoiceLine.invoice_id.in_(inv_ids)).values(student_id=st.id))
    return st, True


def admission_fees(db: Session, app: Application) -> list[dict]:
    """Admission-stage invoices for this application, with what was paid and what is still unpaid."""
    from ..finance.models import Invoice, InvoiceLine

    out = []
    for inv in db.scalars(select(Invoice).where(Invoice.applicant_ref == app.application_no, Invoice.status != "cancelled")
                          .order_by(Invoice.number)):
        lines = list(db.scalars(select(InvoiceLine).where(InvoiceLine.invoice_id == inv.id)))
        out.append({"invoice_id": str(inv.id), "number": inv.number,
                    "paid_minor": sum(ln.paid_minor - ln.refunded_minor for ln in lines),
                    "unpaid_minor": sum(ln.collectible_minor for ln in lines if ln.status != "cancelled")})
    return out
