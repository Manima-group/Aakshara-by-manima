"""Transport: routes, stops, vehicles, drivers, allocations, trips, boarding, GPS (V4-15)."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from aakshara.core.clock import institution_today

from ...core.access import Ctx, access
from ...core.errors import Conflict, NotFound, Unprocessable
from ...core.scope import STAFF_WIDE_ROLES, campus_allowed, get_student, student_scope
from ...core.text import clean_plain
from ..students.models import Student
from .common import aware, get_or_404, insert_or_conflict, now, sid, staff_only
from .models import (
    BoardingEvent,
    Driver,
    GpsPing,
    TransportAllocation,
    TransportRoute,
    TransportStop,
    Trip,
    Vehicle,
)

router = APIRouter(prefix="/api/v1/campus/transport", tags=["campus-transport"])
T = "campus.transport"
GPS_STALE_AFTER = timedelta(minutes=5)


class VehicleIn(BaseModel):
    registration_no: str = Field(min_length=3, max_length=20)
    capacity: int = Field(gt=0, le=120)
    fitness_valid_until: date | None = None
    insurance_valid_until: date | None = None
    gps_device_ref: str | None = Field(default=None, max_length=80)


class DriverIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    licence_last4: str | None = Field(default=None, pattern=r"^[0-9A-Za-z]{4}$")
    licence_valid_until: date | None = None
    phone: str | None = Field(default=None, max_length=32)
    user_id: uuid.UUID | None = None  # staff login with the driver role, for the driver app


class StopIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    sequence: int = Field(ge=1)
    pickup_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")


class RouteIn(BaseModel):
    campus_id: uuid.UUID
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=200)
    vehicle_id: uuid.UUID | None = None
    driver_id: uuid.UUID | None = None
    attendant_name: str | None = Field(default=None, max_length=200)
    stops: list[StopIn] = Field(default_factory=list, max_length=100)


class AllocationIn(BaseModel):
    student_id: uuid.UUID
    route_id: uuid.UUID
    stop_id: uuid.UUID


class TripIn(BaseModel):
    route_id: uuid.UUID
    day: date
    direction: str = Field(pattern="^(pickup|drop)$")


class BoardingIn(BaseModel):
    student_id: uuid.UUID
    kind: str = Field(pattern="^(board|alight)$")
    event_ref: str = Field(min_length=4, max_length=80)
    occurred_at: datetime


class TripStatusIn(BaseModel):
    status: str = Field(pattern="^(running|completed|exception)$")
    note: str | None = Field(default=None, max_length=500)


class PingIn(BaseModel):
    vehicle_id: uuid.UUID
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    recorded_at: datetime


def route_out(ctx: Ctx, r: TransportRoute, with_load: bool = True) -> dict:
    stops = ctx.db.scalars(select(TransportStop).where(TransportStop.route_id == r.id).order_by(TransportStop.sequence))
    out = {"id": str(r.id), "code": r.code, "name": r.name, "campus_id": str(r.campus_id), "status": r.status,
           "vehicle_id": sid(r.vehicle_id), "driver_id": sid(r.driver_id),
           "stops": [{"id": str(s.id), "name": s.name, "sequence": s.sequence, "pickup_time": s.pickup_time}
                     for s in stops]}
    if with_load:
        v0 = ctx.db.get(Vehicle, r.vehicle_id) if r.vehicle_id else None
        out["vehicle"] = v0.registration_no if v0 else None
        out["allocated"] = ctx.db.scalar(select(func.count()).select_from(TransportAllocation).where(
            TransportAllocation.route_id == r.id, TransportAllocation.active.is_(True)))
        v = ctx.db.get(Vehicle, r.vehicle_id) if r.vehicle_id else None
        out["capacity"] = v.capacity if v else 0
    return out


def driver_routes(ctx: Ctx) -> set[uuid.UUID] | None:
    """For a driver-only login, the routes they drive (None for everyone else). Drivers see and act on nothing else."""
    roles = set(ctx.principal.roles or [])
    if "driver" not in roles or roles & STAFF_WIDE_ROLES:
        return None
    return set(ctx.db.scalars(select(TransportRoute.id).join(Driver, Driver.id == TransportRoute.driver_id)
                              .where(Driver.user_id == ctx.user_id)))


def _own_route(ctx: Ctx, route_id) -> None:
    mine = driver_routes(ctx)
    if mine is not None and route_id not in mine:
        raise NotFound("Route not found")


@router.post("/vehicles", status_code=201)
def create_vehicle(body: VehicleIn, ctx: Ctx = access(T, "campus.transport.administer")):
    v = insert_or_conflict(ctx, Vehicle(registration_no=clean_plain(body.registration_no).upper(), capacity=body.capacity,
                                        fitness_valid_until=body.fitness_valid_until,
                                        insurance_valid_until=body.insurance_valid_until,
                                        gps_device_ref=body.gps_device_ref),
                           "vehicle_exists", "A vehicle with this registration already exists")
    ctx.audit("transport.vehicle.created", "vehicle", v.id, after={"registration_no": v.registration_no})
    return {"id": str(v.id), "registration_no": v.registration_no, "capacity": v.capacity}


@router.get("/vehicles")
def list_vehicles(ctx: Ctx = access(T, "campus.transport.administer")):
    today = institution_today()
    return [{"id": str(v.id), "registration_no": v.registration_no, "capacity": v.capacity, "status": v.status,
             "compliance_alerts": [k for k, d in (("fitness", v.fitness_valid_until), ("insurance", v.insurance_valid_until))
                                   if d is None or d < today + timedelta(days=30)]}
            for v in ctx.db.scalars(select(Vehicle).order_by(Vehicle.registration_no))]


@router.get("/drivers")
def list_drivers(ctx: Ctx = access(T, "campus.transport.administer")):
    today = institution_today()
    return [{"id": str(d.id), "full_name": d.full_name, "licence_last4": d.licence_last4, "has_login": d.user_id is not None,
             "licence_valid_until": d.licence_valid_until.isoformat() if d.licence_valid_until else None,
             "licence_alert": d.licence_valid_until is None or d.licence_valid_until < today + timedelta(days=30)}
            for d in ctx.db.scalars(select(Driver).order_by(Driver.full_name))]


@router.post("/drivers", status_code=201)
def create_driver(body: DriverIn, ctx: Ctx = access(T, "campus.transport.administer")):
    if body.user_id is not None:
        from ..tenancy.models import Membership

        m = ctx.db.scalar(select(Membership).where(Membership.user_id == body.user_id))
        if m is None or "driver" not in (m.roles or []):
            raise Unprocessable("The login must be a staff member with the Bus Driver role", code="driver_role_required")
    d = Driver(full_name=clean_plain(body.full_name), licence_last4=body.licence_last4,
               licence_valid_until=body.licence_valid_until, phone=body.phone, user_id=body.user_id)
    ctx.db.add(d)
    ctx.db.flush()
    ctx.audit("transport.driver.created", "driver", d.id)
    return {"id": str(d.id), "full_name": d.full_name}


@router.post("/routes", status_code=201)
def create_route(body: RouteIn, ctx: Ctx = access(T, "campus.transport.administer")):
    if not campus_allowed(ctx, body.campus_id):
        raise NotFound("Campus not found")
    if len({s.sequence for s in body.stops}) != len(body.stops):
        raise Unprocessable("Stop sequence numbers must be unique", code="stop_sequence_duplicate")
    if body.vehicle_id:
        get_or_404(ctx, Vehicle, body.vehicle_id, "Vehicle")
    if body.driver_id:
        get_or_404(ctx, Driver, body.driver_id, "Driver")
    r = insert_or_conflict(ctx, TransportRoute(campus_id=body.campus_id, code=clean_plain(body.code), name=clean_plain(body.name),
                                               vehicle_id=body.vehicle_id, driver_id=body.driver_id,
                                               attendant_name=body.attendant_name),
                           "route_exists", "A route with this code already exists")
    for s in body.stops:
        ctx.db.add(TransportStop(route_id=r.id, name=clean_plain(s.name), sequence=s.sequence, pickup_time=s.pickup_time))
    ctx.db.flush()
    ctx.audit("transport.route.created", "transport_route", r.id, after={"code": r.code})
    return route_out(ctx, r)


@router.get("/routes")
def list_routes(ctx: Ctx = access(T, "campus.transport.read", self_service_ok=False)):
    staff_only(ctx)
    rs = ctx.db.scalars(select(TransportRoute).order_by(TransportRoute.code))
    mine = driver_routes(ctx)
    return [route_out(ctx, r) for r in rs if campus_allowed(ctx, r.campus_id) and (mine is None or r.id in mine)]


@router.get("/routes/{route_id}/riders")
def route_riders(route_id: uuid.UUID, trip_id: uuid.UUID | None = None,
                 ctx: Ctx = access(T, "campus.transport.read", self_service_ok=False)):
    """Students on a route with their stop; with trip_id, each rider's latest boarding event on that trip."""
    staff_only(ctx)
    r = get_or_404(ctx, TransportRoute, route_id, "Route")
    if not campus_allowed(ctx, r.campus_id):
        raise NotFound("Route not found")
    _own_route(ctx, r.id)
    stops = {x.id: x for x in ctx.db.scalars(select(TransportStop).where(TransportStop.route_id == r.id))}
    rows = ctx.db.execute(select(TransportAllocation, Student).join(Student, Student.id == TransportAllocation.student_id)
                          .where(TransportAllocation.route_id == r.id, TransportAllocation.active.is_(True),
                                 TransportAllocation.student_id.in_(student_scope(ctx)))).all()
    last: dict = {}
    if trip_id:
        for e in ctx.db.scalars(select(BoardingEvent).where(BoardingEvent.trip_id == trip_id)
                                .order_by(BoardingEvent.occurred_at)):
            last[e.student_id] = e.kind
    out = [{"allocation_id": str(a.id), "student_id": str(st.id), "student": st.full_name,
            "admission_no": st.admission_no, "stop_id": str(a.stop_id),
            "stop": stops[a.stop_id].name if a.stop_id in stops else None,
            "sequence": stops[a.stop_id].sequence if a.stop_id in stops else 0,
            "pickup_time": stops[a.stop_id].pickup_time if a.stop_id in stops else None,
            "last_event": last.get(st.id)} for a, st in rows]
    return sorted(out, key=lambda x: (x["sequence"], x["student"]))


@router.get("/trips")
def list_trips(day: date, ctx: Ctx = access(T, "campus.transport.operate")):
    mine = driver_routes(ctx)
    routes = {r.id: r for r in ctx.db.scalars(select(TransportRoute))
              if campus_allowed(ctx, r.campus_id) and (mine is None or r.id in mine)}
    out = []
    for t in ctx.db.scalars(select(Trip).where(Trip.day == day, Trip.route_id.in_(list(routes)))):
        boarded = ctx.db.scalar(select(func.count(func.distinct(BoardingEvent.student_id))).where(
            BoardingEvent.trip_id == t.id, BoardingEvent.kind == "board")) or 0
        r = routes[t.route_id]
        out.append({"id": str(t.id), "route_id": str(r.id), "route": f"{r.code} · {r.name}", "direction": t.direction,
                    "status": t.status, "boarded": boarded, "exception_note": t.exception_note})
    return sorted(out, key=lambda x: (x["route"], x["direction"]))


@router.get("/my-trips")
def my_trips(day: date | None = None, ctx: Ctx = access(T, "campus.transport.operate")):
    """Driver app: today's routes for the signed-in driver, each with its stops, both trips (if started) and the
    riders with their latest boarding event on each trip. Riders' contact details are never included."""
    mine = driver_routes(ctx)
    if mine is None:
        raise NotFound("No driver profile is linked to this login", code="driver_not_linked")
    d = day or institution_today()
    out = []
    for r in ctx.db.scalars(select(TransportRoute).where(TransportRoute.id.in_(mine)).order_by(TransportRoute.code)):
        stops = list(ctx.db.scalars(select(TransportStop).where(TransportStop.route_id == r.id).order_by(TransportStop.sequence)))
        trips = {t.direction: t for t in ctx.db.scalars(select(Trip).where(Trip.route_id == r.id, Trip.day == d))}
        last: dict = {}
        for t in trips.values():
            for e in ctx.db.scalars(select(BoardingEvent).where(BoardingEvent.trip_id == t.id).order_by(BoardingEvent.occurred_at)):
                last[(t.id, e.student_id)] = e.kind
        sname = {x.id: x for x in stops}
        riders = ctx.db.execute(select(TransportAllocation, Student).join(Student, Student.id == TransportAllocation.student_id)
                                .where(TransportAllocation.route_id == r.id, TransportAllocation.active.is_(True))).all()
        out.append({"route_id": str(r.id), "code": r.code, "name": r.name, "attendant": r.attendant_name,
                    "stops": [{"id": str(x.id), "name": x.name, "sequence": x.sequence, "pickup_time": x.pickup_time} for x in stops],
                    "trips": {k: {"id": str(t.id), "status": t.status, "exception_note": t.exception_note} for k, t in trips.items()},
                    "riders": sorted(({"student_id": str(st.id), "name": st.full_name, "stop": sname[a.stop_id].name if a.stop_id in sname else None,
                                      "sequence": sname[a.stop_id].sequence if a.stop_id in sname else 0,
                                      "last": {k: last.get((t.id, st.id)) for k, t in trips.items()}} for a, st in riders),
                                     key=lambda x: (x["sequence"], x["name"]))})
    return {"day": d.isoformat(), "routes": out}


@router.post("/allocations", status_code=201)
def allocate(body: AllocationIn, ctx: Ctx = access(T, "campus.transport.administer")):
    s = get_student(ctx, body.student_id)
    # Lock the route row so concurrent allocations serialise on the capacity check.
    r = get_or_404(ctx, TransportRoute, body.route_id, "Route", lock=True)
    stop = ctx.db.get(TransportStop, body.stop_id)
    if stop is None or stop.route_id != r.id:
        raise Unprocessable("Stop does not belong to this route", code="stop_not_on_route")
    if r.vehicle_id is None:
        raise Unprocessable("Route has no vehicle assigned", code="route_without_vehicle")
    v = ctx.db.get(Vehicle, r.vehicle_id)
    used = ctx.db.scalar(select(func.count()).select_from(TransportAllocation).where(
        TransportAllocation.route_id == r.id, TransportAllocation.active.is_(True)))
    if used >= v.capacity:
        raise Conflict("Route is at vehicle capacity", code="route_capacity_full",
                       details={"capacity": v.capacity, "allocated": used})
    a = insert_or_conflict(ctx, TransportAllocation(student_id=s.id, route_id=r.id, stop_id=stop.id),
                           "already_allocated", "Student already has an active transport allocation")
    ctx.audit("transport.allocated", "student", s.id, after={"route": r.code, "stop": stop.name})
    return {"id": str(a.id), "student_id": str(s.id), "route_id": str(r.id), "stop_id": str(stop.id)}


@router.post("/allocations/{allocation_id}/end")
def end_allocation(allocation_id: uuid.UUID, ctx: Ctx = access(T, "campus.transport.administer")):
    a = get_or_404(ctx, TransportAllocation, allocation_id, "Allocation")
    get_student(ctx, a.student_id)
    if not a.active:
        raise Conflict("Allocation already ended", code="allocation_ended")
    a.active, a.ended_at = False, now()
    ctx.audit("transport.allocation.ended", "student", a.student_id)
    return {"id": str(a.id), "active": False}


@router.post("/trips", status_code=201)
def create_trip(body: TripIn, ctx: Ctx = access(T, "campus.transport.operate")):
    r = get_or_404(ctx, TransportRoute, body.route_id, "Route")
    _own_route(ctx, r.id)
    t = insert_or_conflict(ctx, Trip(route_id=r.id, day=body.day, direction=body.direction, vehicle_id=r.vehicle_id,
                                     driver_id=r.driver_id), "trip_exists", "Trip already exists for this route/day/direction")
    return {"id": str(t.id), "status": t.status}


@router.post("/trips/{trip_id}/status")
def trip_status(trip_id: uuid.UUID, body: TripStatusIn, ctx: Ctx = access(T, "campus.transport.operate")):
    t = get_or_404(ctx, Trip, trip_id, "Trip")
    _own_route(ctx, t.route_id)
    if t.status == "completed":
        raise Conflict("Trip already completed", code="trip_completed")
    if body.status == "exception" and not body.note:
        raise Unprocessable("An exception note is required", code="note_required")
    before = t.status
    t.status, t.exception_note = body.status, (clean_plain(body.note) if body.note else t.exception_note)
    ctx.audit("transport.trip.status", "transport_trip", t.id, before={"status": before}, after={"status": t.status})
    return {"id": str(t.id), "status": t.status}


@router.post("/trips/{trip_id}/boarding")
def boarding(trip_id: uuid.UUID, body: BoardingIn, ctx: Ctx = access(T, "campus.transport.operate")):
    t = get_or_404(ctx, Trip, trip_id, "Trip")
    _own_route(ctx, t.route_id)
    existing = ctx.db.scalar(select(BoardingEvent).where(BoardingEvent.event_ref == body.event_ref))
    if existing is not None:
        if existing.trip_id != t.id or existing.student_id != body.student_id or existing.kind != body.kind:
            raise Conflict("Event reference reused for a different event", code="event_ref_conflict")
        return {"id": str(existing.id), "duplicate": True}
    s = get_student(ctx, body.student_id)
    allocated = ctx.db.scalar(select(TransportAllocation.id).where(
        TransportAllocation.student_id == s.id, TransportAllocation.route_id == t.route_id,
        TransportAllocation.active.is_(True)))
    if allocated is None:
        raise Unprocessable("Student is not allocated to this route", code="not_allocated")
    e = insert_or_conflict(ctx, BoardingEvent(trip_id=t.id, student_id=s.id, kind=body.kind, event_ref=body.event_ref,
                                              occurred_at=aware(body.occurred_at)), "event_ref_conflict", "Duplicate event")
    if t.status == "scheduled":
        t.status = "running"
    return {"id": str(e.id), "duplicate": False}


@router.post("/gps/pings", status_code=202)
def gps_ping(body: PingIn, ctx: Ctx = access("campus.gps", "campus.transport.operate")):
    """Sandbox GPS ingestion (device gateway posts here). Requires campus.gps which depends on campus.transport."""
    get_or_404(ctx, Vehicle, body.vehicle_id, "Vehicle")
    at = aware(body.recorded_at)
    if at > now() + timedelta(minutes=2):
        raise Unprocessable("Ping timestamp is in the future", code="ping_in_future")
    ctx.db.add(GpsPing(vehicle_id=body.vehicle_id, lat_e6=round(body.lat * 1_000_000), lng_e6=round(body.lng * 1_000_000),
                       recorded_at=at))
    return {"accepted": True}


def _status_for(ctx: Ctx, student: Student, gps_on: bool) -> dict:
    a = ctx.db.scalar(select(TransportAllocation).where(TransportAllocation.student_id == student.id,
                                                        TransportAllocation.active.is_(True)))
    base = {"student_id": str(student.id), "student_name": f"{student.first_name} {student.last_name}".strip()}
    if a is None:
        return base | {"allocated": False}
    r = ctx.db.get(TransportRoute, a.route_id)
    stop = ctx.db.get(TransportStop, a.stop_id)
    today = institution_today()
    trips = ctx.db.scalars(select(Trip).where(Trip.route_id == r.id, Trip.day == today)).all()
    last = ctx.db.scalar(select(BoardingEvent).where(BoardingEvent.student_id == student.id)
                         .order_by(BoardingEvent.occurred_at.desc()).limit(1))
    out = base | {"allocated": True, "route": {"code": r.code, "name": r.name}, "stop": {"name": stop.name,
                  "pickup_time": stop.pickup_time},
                  "trips_today": [{"direction": t.direction, "status": t.status} for t in trips],
                  "last_boarding": ({"kind": last.kind, "at": last.occurred_at.isoformat()} if last else None)}
    if gps_on and r.vehicle_id:
        ping = ctx.db.scalar(select(GpsPing).where(GpsPing.vehicle_id == r.vehicle_id)
                             .order_by(GpsPing.recorded_at.desc()).limit(1))
        if ping is None:
            out["location"] = {"state": "unavailable"}
        else:
            stale = now() - ping.recorded_at > GPS_STALE_AFTER
            out["location"] = {"state": "stale" if stale else "live", "last_seen": ping.recorded_at.isoformat(),
                               "lat": ping.lat_e6 / 1_000_000, "lng": ping.lng_e6 / 1_000_000}
    else:
        out["location"] = {"state": "not_enabled"}
    return out


def _gps_on(ctx: Ctx) -> bool:
    eff = ctx.feature("campus.gps")
    return bool(eff and eff.enabled)


@router.get("/my-children/status")
def my_children_status(ctx: Ctx = access(T, "campus.transport.read")):
    """Guardian/student view: only students in the caller's relationship scope (SEC-09)."""
    gps_on = _gps_on(ctx)
    students = ctx.db.scalars(select(Student).where(Student.id.in_(student_scope(ctx))).order_by(Student.first_name)
                              .limit(20))
    return [_status_for(ctx, s, gps_on) for s in students]


@router.get("/students/{student_id}/status")
def student_status(student_id: uuid.UUID, ctx: Ctx = access(T, "campus.transport.read")):
    s = get_student(ctx, student_id)  # 404 for a child that is not the caller's
    return _status_for(ctx, s, _gps_on(ctx))
