"""Synthetic campus data: transport for School A; hostel, mess and library for College C. Idempotent; owner role."""
from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..identity.models import User
from ..students.models import Guardian, GuardianStudent
from ..tenancy.models import Campus
from .models import (
    Book,
    BookCopy,
    Driver,
    HostelBed,
    HostelRoom,
    MessPlan,
    TransportAllocation,
    TransportRoute,
    TransportStop,
    Vehicle,
)


def _link_driver(db: Session, tid: uuid.UUID, slug: str) -> None:
    """The demo driver record signs in to the driver app as driver@<tenant> (synthetic)."""
    u = db.scalar(select(User).where(User.email == f"driver@{slug}.example"))
    d = db.scalar(select(Driver).where(Driver.tenant_id == tid, Driver.full_name == "Demo Driver (synthetic)"))
    if u is not None and d is not None and d.user_id is None:
        d.user_id = u.id


def _transport(db: Session, tid: uuid.UUID) -> None:
    if db.scalar(select(Vehicle.id).where(Vehicle.tenant_id == tid).limit(1)):
        return
    campus = db.scalar(select(Campus).where(Campus.tenant_id == tid, Campus.code == "MAIN"))
    v = Vehicle(tenant_id=tid, registration_no="AP39DEMO0001", capacity=40, fitness_valid_until=date(2027, 3, 31),
                insurance_valid_until=date(2027, 3, 31), gps_device_ref="sandbox-gps-1")
    d = Driver(tenant_id=tid, full_name="Demo Driver (synthetic)", licence_last4="0001", licence_valid_until=date(2028, 1, 1))
    db.add_all([v, d])
    db.flush()
    r = TransportRoute(tenant_id=tid, campus_id=campus.id, code="R1", name="Route 1 - Benz Circle", vehicle_id=v.id,
                       driver_id=d.id, attendant_name="Demo Attendant")
    db.add(r)
    db.flush()
    stops = [TransportStop(tenant_id=tid, route_id=r.id, name=n, sequence=i + 1, pickup_time=t)
             for i, (n, t) in enumerate((("Benz Circle", "07:20"), ("Patamata", "07:35"), ("School Gate", "07:55")))]
    db.add_all(stops)
    db.flush()
    parent = db.scalar(select(User).where(User.email == "parent@school-a.example"))
    g = db.scalar(select(Guardian).where(Guardian.tenant_id == tid, Guardian.user_id == parent.id)) if parent else None
    if g:
        first = db.scalar(select(GuardianStudent).where(GuardianStudent.guardian_id == g.id, GuardianStudent.is_primary.is_(True)))
        if first:
            db.add(TransportAllocation(tenant_id=tid, student_id=first.student_id, route_id=r.id, stop_id=stops[0].id))


def _college(db: Session, tid: uuid.UUID) -> None:
    if not db.scalar(select(HostelRoom.id).where(HostelRoom.tenant_id == tid).limit(1)):
        for code, policy in (("101", "male"), ("102", "female"), ("103", "any")):
            room = HostelRoom(tenant_id=tid, building="Krishna Block", code=code, gender_policy=policy)
            db.add(room)
            db.flush()
            db.add_all([HostelBed(tenant_id=tid, room_id=room.id, code=b) for b in ("A", "B", "C")])
        db.add(MessPlan(tenant_id=tid, name="Standard veg (3 meals)", monthly_fee_minor=350_000,
                        meals=["breakfast", "lunch", "dinner"]))
    if not db.scalar(select(Book.id).where(Book.tenant_id == tid).limit(1)):
        campus = db.scalar(select(Campus).where(Campus.tenant_id == tid, Campus.code == "MAIN"))
        for i, (title, author, subject) in enumerate((("Introduction to Algorithms (demo record)", "Synthetic Author A", "CS"),
                                                      ("Database System Concepts (demo record)", "Synthetic Author B", "CS"),
                                                      ("Financial Accounting Basics (demo record)", "Synthetic Author C", "COM"))):
            b = Book(tenant_id=tid, title=title, author=author, subject=subject)
            db.add(b)
            db.flush()
            db.add_all([BookCopy(tenant_id=tid, book_id=b.id, campus_id=campus.id, barcode=f"GDC-LIB-{i + 1:03d}-{c}")
                        for c in range(1, 4)])
    db.flush()


def _school_library(db: Session, tid: uuid.UUID) -> None:
    if db.scalar(select(Book.id).where(Book.tenant_id == tid).limit(1)):
        return
    campus = db.scalar(select(Campus).where(Campus.tenant_id == tid).order_by(Campus.code).limit(1))
    for i, (title, author, subject) in enumerate((("Panchatantra Stories (demo record)", "Synthetic Author D", "Reading"),
                                                  ("Junior Science Explorer (demo record)", "Synthetic Author E", "Science"),
                                                  ("Telugu Vachakam (demo record)", "Synthetic Author F", "Telugu"))):
        b = Book(tenant_id=tid, title=title, author=author, subject=subject)
        db.add(b)
        db.flush()
        db.add_all([BookCopy(tenant_id=tid, book_id=b.id, campus_id=campus.id if campus else None,
                             barcode=f"SCH-LIB-{i + 1:03d}-{c}") for c in range(1, 4)])


def seed(db: Session, tenants: dict[str, uuid.UUID]) -> None:
    if "school-a" in tenants:
        _transport(db, tenants["school-a"])
        db.flush()
        _link_driver(db, tenants["school-a"], "school-a")
        _school_library(db, tenants["school-a"])
    if "college-c" in tenants:
        _college(db, tenants["college-c"])
    db.flush()
