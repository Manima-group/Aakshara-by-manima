"""Library: catalogue, copies, loans with row locks, reservations, overdue fines (V4-16)."""
from __future__ import annotations

import uuid
from datetime import timedelta

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from aakshara.core.clock import institution_today

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.outbox import emit
from ...core.scope import get_student
from ...core.text import clean_plain
from ..people.models import Employee
from ..students.models import Student
from .common import get_or_404, insert_or_conflict, now
from .models import Book, BookCopy, LibraryReservation, Loan

router = APIRouter(prefix="/api/v1/campus/library", tags=["campus-library"])
LIB = "campus.library"
MAX_OPEN_LOANS = 5
FINE_PER_DAY_MINOR = 200  # policy default (INR 2/day); institution policy configuration is a pending item
LIBRARY_FINE_HEAD = "LIBRARY_FINE"


class BookIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    isbn: str | None = Field(default=None, max_length=20)
    author: str | None = Field(default=None, max_length=200)
    publisher: str | None = Field(default=None, max_length=200)
    subject: str | None = Field(default=None, max_length=100)
    copies: list[str] = Field(default_factory=list, max_length=200, description="barcodes")
    campus_id: uuid.UUID | None = None


class IssueIn(BaseModel):
    barcode: str = Field(min_length=1, max_length=40)
    borrower_type: str = Field(pattern="^(student|employee)$")
    borrower_id: uuid.UUID
    days: int = Field(default=14, ge=1, le=120)


class ReserveIn(BaseModel):
    book_id: uuid.UUID
    borrower_type: str = Field(pattern="^(student|employee)$")
    borrower_id: uuid.UUID


class ReturnIn(BaseModel):
    waive_fine: bool = False
    waive_reason: str | None = Field(default=None, max_length=300)
    condition: str = Field(default="ok", pattern="^(ok|damaged|lost)$")


def _check_borrower(ctx: Ctx, btype: str, bid: uuid.UUID) -> None:
    if btype == "student":
        s = get_student(ctx, bid)
        if s.status != "active":
            raise Unprocessable("Borrower is not an active student", code="borrower_inactive")
    else:
        e = ctx.db.get(Employee, bid)
        if e is None or e.status not in ("active", "notice"):
            raise NotFound("Borrower not found")


@router.post("/books", status_code=201)
def add_book(body: BookIn, ctx: Ctx = access(LIB, "campus.library.administer")):
    b = Book(title=clean_plain(body.title), isbn=body.isbn, author=body.author, publisher=body.publisher,
             subject=body.subject)
    ctx.db.add(b)
    ctx.db.flush()
    for code in body.copies:
        insert_or_conflict(ctx, BookCopy(book_id=b.id, barcode=clean_plain(code), campus_id=body.campus_id),
                           "barcode_exists", f"Barcode {code} already exists")
    ctx.audit("library.book.added", "library_book", b.id, after={"title": b.title, "copies": len(body.copies)})
    return {"id": str(b.id), "copies": len(body.copies)}


@router.get("/books")
def catalogue(q: str | None = None, ctx: Ctx = access(LIB, "campus.library.read")):
    stmt = select(Book).order_by(Book.title).limit(200)
    if q:
        stmt = stmt.where(Book.title.ilike(f"%{q[:100]}%"))
    out = []
    for b in ctx.db.scalars(stmt):
        avail = ctx.db.scalar(select(func.count()).select_from(BookCopy).where(BookCopy.book_id == b.id,
                                                                               BookCopy.status == "available"))
        total = ctx.db.scalar(select(func.count()).select_from(BookCopy).where(BookCopy.book_id == b.id))
        out.append({"id": str(b.id), "title": b.title, "author": b.author, "isbn": b.isbn, "subject": b.subject,
                    "available": avail, "copies": total})
    return out


@router.post("/loans", status_code=201)
def issue(body: IssueIn, ctx: Ctx = access(LIB, "campus.library.operate")):
    _check_borrower(ctx, body.borrower_type, body.borrower_id)
    # Row lock on the copy: concurrent issues of the same copy serialise; the loser sees it unavailable.
    copy = ctx.db.scalar(select(BookCopy).where(BookCopy.barcode == body.barcode).with_for_update())
    if copy is None:
        raise NotFound("Copy not found")
    reserved_for_other = False
    if copy.status == "reserved":
        r = ctx.db.scalar(select(LibraryReservation).where(
            LibraryReservation.book_id == copy.book_id, LibraryReservation.status == "fulfilled")
            .order_by(LibraryReservation.created_at).limit(1))
        reserved_for_other = r is None or r.borrower_id != body.borrower_id
        if not reserved_for_other:
            r.status = "collected"
    if copy.status not in ("available", "reserved") or reserved_for_other:
        raise Conflict("This copy is not available", code="copy_unavailable", details={"status": copy.status})
    open_loans = ctx.db.scalar(select(func.count()).select_from(Loan).where(
        Loan.borrower_type == body.borrower_type, Loan.borrower_id == body.borrower_id, Loan.returned_at.is_(None)))
    if open_loans >= MAX_OPEN_LOANS:
        raise Conflict("Borrower has reached the loan limit", code="loan_limit_reached")
    loan = insert_or_conflict(ctx, Loan(copy_id=copy.id, borrower_type=body.borrower_type, borrower_id=body.borrower_id,
                                        issued_at=now(), due_on=institution_today() + timedelta(days=body.days)),
                              "copy_unavailable", "This copy is already on loan")
    copy.status = "loaned"
    ctx.audit("library.issued", "library_copy", copy.id, after={"loan_id": str(loan.id)})
    return {"id": str(loan.id), "due_on": loan.due_on.isoformat()}


@router.post("/loans/{loan_id}/return")
def return_loan(loan_id: uuid.UUID, body: ReturnIn, ctx: Ctx = access(LIB, "campus.library.operate")):
    loan = ctx.db.scalar(select(Loan).where(Loan.id == loan_id).with_for_update())
    if loan is None:
        raise NotFound("Loan not found")
    if loan.returned_at is not None:
        raise Conflict("Loan already returned", code="already_returned")
    if body.waive_fine and not body.waive_reason:
        raise Unprocessable("A reason is required to waive a fine", code="reason_required")
    if body.waive_fine and "campus.library.administer" not in ctx.principal.permissions:
        raise Forbidden("Fine waiver needs library administrator permission", code="permission_denied")
    copy = ctx.db.scalar(select(BookCopy).where(BookCopy.id == loan.copy_id).with_for_update())
    today = institution_today()
    late_days = max(0, (today - loan.due_on).days)
    loan.fine_minor = late_days * FINE_PER_DAY_MINOR
    loan.fine_waived = body.waive_fine
    loan.returned_at = now()
    if body.condition != "ok":
        copy.status = body.condition
    else:
        waiting = ctx.db.scalar(select(LibraryReservation).where(
            LibraryReservation.book_id == copy.book_id, LibraryReservation.status == "waiting")
            .order_by(LibraryReservation.created_at).limit(1).with_for_update())
        if waiting:
            waiting.status = "fulfilled"
            copy.status = "reserved"
        else:
            copy.status = "available"
    if loan.fine_minor and not loan.fine_waived and loan.borrower_type == "student":
        emit(ctx.db, "finance.charge_requested", f"library-fine:{loan.id}",
             {"source_key": f"library-fine:{loan.id}", "student_id": str(loan.borrower_id), "fee_head_code": LIBRARY_FINE_HEAD, "amount_minor": loan.fine_minor,
              "currency": "INR", "reason": f"Library overdue fine ({late_days} days)",
              "source": {"type": "library_loan", "id": str(loan.id)}})
    ctx.audit("library.returned", "library_loan", loan.id,
              after={"fine_minor": loan.fine_minor, "waived": loan.fine_waived, "condition": body.condition},
              reason=body.waive_reason)
    return {"id": str(loan.id), "late_days": late_days, "fine_minor": loan.fine_minor, "fine_waived": loan.fine_waived,
            "copy_status": copy.status}


@router.post("/reservations", status_code=201)
def reserve(body: ReserveIn, ctx: Ctx = access(LIB, "campus.library.operate")):
    _check_borrower(ctx, body.borrower_type, body.borrower_id)
    get_or_404(ctx, Book, body.book_id, "Book")
    dup = ctx.db.scalar(select(LibraryReservation.id).where(
        LibraryReservation.book_id == body.book_id, LibraryReservation.borrower_id == body.borrower_id,
        LibraryReservation.status.in_(("waiting", "fulfilled"))))
    if dup:
        raise Conflict("Already reserved", code="already_reserved")
    r = LibraryReservation(book_id=body.book_id, borrower_type=body.borrower_type, borrower_id=body.borrower_id)
    ctx.db.add(r)
    ctx.db.flush()
    position = ctx.db.scalar(select(func.count()).select_from(LibraryReservation).where(
        LibraryReservation.book_id == body.book_id, LibraryReservation.status == "waiting"))
    return {"id": str(r.id), "queue_position": position}


@router.get("/overdue")
def overdue(ctx: Ctx = access(LIB, "campus.library.operate")):
    today = institution_today()
    rows = ctx.db.scalars(select(Loan).where(Loan.returned_at.is_(None), Loan.due_on < today).order_by(Loan.due_on))
    return [{"loan_id": str(x.id), "borrower_type": x.borrower_type, "borrower_id": str(x.borrower_id),
             "due_on": x.due_on.isoformat(), "late_days": (today - x.due_on).days,
             "accrued_fine_minor": (today - x.due_on).days * FINE_PER_DAY_MINOR} for x in rows]


@router.get("/my/loans")
def my_loans(ctx: Ctx = access(LIB, "campus.library.read")):
    sid = ctx.db.scalar(select(Student.id).where(Student.user_id == ctx.user_id))
    eid = ctx.db.scalar(select(Employee.id).where(Employee.user_id == ctx.user_id))
    ids = [i for i in (sid, eid) if i]
    if not ids:
        return []
    rows = ctx.db.execute(select(Loan, BookCopy, Book).join(BookCopy, BookCopy.id == Loan.copy_id)
                          .join(Book, Book.id == BookCopy.book_id)
                          .where(Loan.borrower_id.in_(ids), Loan.returned_at.is_(None)))
    return [{"loan_id": str(loan.id), "title": book.title, "barcode": copy.barcode, "due_on": loan.due_on.isoformat()}
            for loan, copy, book in rows]


def _borrowers(ctx: Ctx, loans: list[Loan]) -> dict[uuid.UUID, dict]:
    sids = [x.borrower_id for x in loans if x.borrower_type == "student"]
    eids = [x.borrower_id for x in loans if x.borrower_type == "employee"]
    out = {s.id: {"name": s.full_name, "ref": s.admission_no} for s in ctx.db.scalars(select(Student).where(Student.id.in_(sids)))}
    out |= {e.id: {"name": e.full_name, "ref": e.employee_no} for e in ctx.db.scalars(select(Employee).where(Employee.id.in_(eids)))}
    return out


@router.get("/loans")
def list_loans(status: str = "open", borrower_id: uuid.UUID | None = None,
               ctx: Ctx = access(LIB, "campus.library.operate")):
    """Issue desk list: open (or recently returned) loans with book, copy and borrower names."""
    q = (select(Loan, BookCopy, Book).join(BookCopy, BookCopy.id == Loan.copy_id).join(Book, Book.id == BookCopy.book_id))
    q = q.where(Loan.returned_at.is_(None)) if status == "open" else q.where(Loan.returned_at.is_not(None))
    if borrower_id:
        q = q.where(Loan.borrower_id == borrower_id)
    rows = ctx.db.execute(q.order_by(Loan.due_on if status == "open" else Loan.returned_at.desc()).limit(200)).all()
    names = _borrowers(ctx, [r[0] for r in rows])
    today = institution_today()
    out = []
    for loan, copy, book in rows:
        late = max(0, (today - loan.due_on).days) if loan.returned_at is None else 0
        b = names.get(loan.borrower_id, {})
        out.append({"id": str(loan.id), "title": book.title, "barcode": copy.barcode, "borrower_type": loan.borrower_type,
                    "borrower_id": str(loan.borrower_id), "borrower": b.get("name"), "borrower_ref": b.get("ref"),
                    "issued_at": loan.issued_at.isoformat(), "due_on": loan.due_on.isoformat(), "late_days": late,
                    "accrued_fine_minor": late * FINE_PER_DAY_MINOR, "returned_at": loan.returned_at.isoformat() if loan.returned_at else None,
                    "fine_minor": loan.fine_minor, "fine_waived": loan.fine_waived})
    return out


@router.get("/books/{book_id}/copies")
def book_copies(book_id: uuid.UUID, ctx: Ctx = access(LIB, "campus.library.read")):
    get_or_404(ctx, Book, book_id, "Book")
    waiting = ctx.db.scalar(select(func.count()).select_from(LibraryReservation).where(
        LibraryReservation.book_id == book_id, LibraryReservation.status == "waiting"))
    copies = ctx.db.scalars(select(BookCopy).where(BookCopy.book_id == book_id).order_by(BookCopy.barcode))
    return {"reservations_waiting": waiting,
            "copies": [{"id": str(c.id), "barcode": c.barcode, "shelf": c.shelf, "status": c.status} for c in copies]}
