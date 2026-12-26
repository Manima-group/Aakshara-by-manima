"""Campus operations: transport, gate/visitors, medical, library, hostel/mess, canteen/inventory,
procurement, facilities/maintenance, events/sports/lost-and-found (V4-15, V4-16, V4-17)."""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from ...db import TenantModel

# ---------------- Transport ----------------


class Vehicle(TenantModel):
    __tablename__ = "vehicle"
    registration_no: Mapped[str] = mapped_column(String(20))
    capacity: Mapped[int]
    fitness_valid_until: Mapped[date | None] = mapped_column(Date)
    insurance_valid_until: Mapped[date | None] = mapped_column(Date)
    gps_device_ref: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20), default="active")
    __table_args__ = (UniqueConstraint("tenant_id", "registration_no"),)


class Driver(TenantModel):
    __tablename__ = "driver"
    full_name: Mapped[str] = mapped_column(String(200))
    licence_last4: Mapped[str | None] = mapped_column(String(4))
    licence_valid_until: Mapped[date | None] = mapped_column(Date)
    phone: Mapped[str | None] = mapped_column(String(32))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"), index=True)  # driver app login


class TransportRoute(TenantModel):
    __tablename__ = "transport_route"
    campus_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("campus.id"))
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("vehicle.id"))
    driver_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("driver.id"))
    attendant_name: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="active")
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class TransportStop(TenantModel):
    __tablename__ = "transport_stop"
    route_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("transport_route.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    sequence: Mapped[int]
    pickup_time: Mapped[str | None] = mapped_column(String(5))


class TransportAllocation(TenantModel):
    __tablename__ = "transport_allocation"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    route_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("transport_route.id"), index=True)
    stop_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("transport_stop.id"))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    ended_at: Mapped[datetime | None]
    __table_args__ = (Index("uq_transport_alloc_active", "tenant_id", "student_id", unique=True,
                            postgresql_where=text("active")),)


class Trip(TenantModel):
    __tablename__ = "transport_trip"
    route_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("transport_route.id"))
    day: Mapped[date] = mapped_column(Date)
    direction: Mapped[str] = mapped_column(String(10))  # pickup|drop
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("vehicle.id"))
    driver_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("driver.id"))
    status: Mapped[str] = mapped_column(String(20), default="scheduled")  # scheduled|running|completed|exception
    exception_note: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (UniqueConstraint("tenant_id", "route_id", "day", "direction"),)


class BoardingEvent(TenantModel):
    """Append-only; dedupe by device/client event id."""

    __tablename__ = "boarding_event"
    trip_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("transport_trip.id"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    kind: Mapped[str] = mapped_column(String(10))  # board|alight
    event_ref: Mapped[str] = mapped_column(String(80))
    occurred_at: Mapped[datetime]
    __table_args__ = (UniqueConstraint("tenant_id", "event_ref"),)


class GpsPing(TenantModel):
    __tablename__ = "gps_ping"
    vehicle_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vehicle.id"), index=True)
    lat_e6: Mapped[int]  # integer microdegrees
    lng_e6: Mapped[int]
    recorded_at: Mapped[datetime]
    source: Mapped[str] = mapped_column(String(20), default="sandbox")


# ---------------- Gate / visitors ----------------


class VisitorPass(TenantModel):
    __tablename__ = "visitor_pass"
    campus_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campus.id"))
    visitor_name: Mapped[str] = mapped_column(String(200))
    purpose: Mapped[str] = mapped_column(String(200))
    host_name: Mapped[str | None] = mapped_column(String(200))
    id_evidence_last4: Mapped[str | None] = mapped_column(String(4))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    valid_from: Mapped[datetime]
    valid_to: Mapped[datetime]
    status: Mapped[str] = mapped_column(String(20), default="approved")  # approved|checked_in|checked_out|revoked
    checked_in_at: Mapped[datetime | None]
    checked_out_at: Mapped[datetime | None]


class StudentGatePass(TenantModel):
    """A student leaving during the day (V4-15.02.02): asked for, approved by a different person, used once at the gate."""

    __tablename__ = "student_gate_pass"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    campus_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campus.id"))
    reason: Mapped[str] = mapped_column(String(300))
    leave_at: Mapped[datetime]
    return_by: Mapped[datetime | None]
    pickup_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("authorized_pickup.id"))
    status: Mapped[str] = mapped_column(String(20), default="requested")  # requested|approved|rejected|cancelled|used
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(String(300))
    used_at: Mapped[datetime | None]
    used_by_operator: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    __table_args__ = (Index("ix_gate_pass_status", "tenant_id", "status", "leave_at"),)


class GateLog(TenantModel):
    """Append-only gate audit trail."""

    __tablename__ = "gate_log"
    kind: Mapped[str] = mapped_column(String(30))  # pickup_verify|visitor_in|visitor_out|gate_pass
    subject_id: Mapped[uuid.UUID | None]
    outcome: Mapped[str] = mapped_column(String(20))  # allowed|denied|escalated
    reason: Mapped[str | None] = mapped_column(String(200))
    operator_user_id: Mapped[uuid.UUID | None]


# ---------------- Medical / counselling (restricted) ----------------


class ClinicVisit(TenantModel):
    __tablename__ = "clinic_visit"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    complaint: Mapped[str] = mapped_column(Text)
    first_aid: Mapped[str | None] = mapped_column(Text)
    referral: Mapped[str | None] = mapped_column(Text)
    guardian_notified: Mapped[bool] = mapped_column(Boolean, default=False)
    follow_up_on: Mapped[date | None] = mapped_column(Date)


class Allergy(TenantModel):
    __tablename__ = "student_allergy"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    allergen: Mapped[str] = mapped_column(String(120))
    severity: Mapped[str] = mapped_column(String(20))


class MedicationAuthorization(TenantModel):
    __tablename__ = "medication_authorization"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    medication: Mapped[str] = mapped_column(String(200))
    dosage: Mapped[str] = mapped_column(String(200))
    consent_by: Mapped[str] = mapped_column(String(200))
    consent_evidence_file_id: Mapped[uuid.UUID | None]
    valid_to: Mapped[date] = mapped_column(Date)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class CounsellingNote(TenantModel):
    __tablename__ = "counselling_note"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    counsellor_user_id: Mapped[uuid.UUID]
    note: Mapped[str] = mapped_column(Text)
    follow_up_on: Mapped[date | None] = mapped_column(Date)


# ---------------- Library ----------------


class Book(TenantModel):
    __tablename__ = "library_book"
    isbn: Mapped[str | None] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(300))
    author: Mapped[str | None] = mapped_column(String(200))
    publisher: Mapped[str | None] = mapped_column(String(200))
    subject: Mapped[str | None] = mapped_column(String(100))


class BookCopy(TenantModel):
    __tablename__ = "library_copy"
    book_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("library_book.id"), index=True)
    campus_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campus.id"))
    barcode: Mapped[str] = mapped_column(String(40))
    shelf: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="available")  # available|loaned|reserved|lost|damaged|withdrawn
    __table_args__ = (UniqueConstraint("tenant_id", "barcode"),)


class Loan(TenantModel):
    __tablename__ = "library_loan"
    copy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("library_copy.id"))
    borrower_type: Mapped[str] = mapped_column(String(10))  # student|employee
    borrower_id: Mapped[uuid.UUID]
    issued_at: Mapped[datetime]
    due_on: Mapped[date] = mapped_column(Date)
    renewals: Mapped[int] = mapped_column(default=0)
    returned_at: Mapped[datetime | None]
    fine_minor: Mapped[int] = mapped_column(default=0)
    fine_waived: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (Index("uq_library_loan_open", "tenant_id", "copy_id", unique=True,
                            postgresql_where=text("returned_at IS NULL")),
                      Index("ix_library_loan_borrower", "tenant_id", "borrower_type", "borrower_id"))


class LibraryReservation(TenantModel):
    __tablename__ = "library_reservation"
    book_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("library_book.id"))
    borrower_type: Mapped[str] = mapped_column(String(10))
    borrower_id: Mapped[uuid.UUID]
    status: Mapped[str] = mapped_column(String(20), default="waiting")  # waiting|fulfilled|cancelled


# ---------------- Hostel / mess ----------------


class HostelRoom(TenantModel):
    __tablename__ = "hostel_room"
    building: Mapped[str] = mapped_column(String(60))
    code: Mapped[str] = mapped_column(String(20))
    gender_policy: Mapped[str] = mapped_column(String(10), default="any")  # any|female|male
    accessible: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (UniqueConstraint("tenant_id", "building", "code"),)


class HostelBed(TenantModel):
    __tablename__ = "hostel_bed"
    room_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("hostel_room.id"), index=True)
    code: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20), default="available")  # available|occupied|maintenance
    __table_args__ = (UniqueConstraint("tenant_id", "room_id", "code"),)


class BedAllocation(TenantModel):
    __tablename__ = "hostel_allocation"
    bed_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("hostel_bed.id"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    start_date: Mapped[date] = mapped_column(Date)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    checkout_at: Mapped[datetime | None]
    deposit_minor: Mapped[int] = mapped_column(default=0)
    damage_charges_minor: Mapped[int] = mapped_column(default=0)
    __table_args__ = (
        Index("uq_hostel_bed_active", "tenant_id", "bed_id", unique=True, postgresql_where=text("active")),
        Index("uq_hostel_student_active", "tenant_id", "student_id", unique=True, postgresql_where=text("active")),
    )


class HostelNightAttendance(TenantModel):
    __tablename__ = "hostel_night_attendance"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    day: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20))  # present|absent|on_leave
    __table_args__ = (UniqueConstraint("tenant_id", "student_id", "day"),)


class HostelLeave(TenantModel):
    __tablename__ = "hostel_leave"
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    from_date: Mapped[date] = mapped_column(Date)
    to_date: Mapped[date] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending")


class MessPlan(TenantModel):
    __tablename__ = "mess_plan"
    name: Mapped[str] = mapped_column(String(120))
    monthly_fee_minor: Mapped[int]
    meals: Mapped[list] = mapped_column(JSON, default=list)


class MessSubscription(TenantModel):
    __tablename__ = "mess_subscription"
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mess_plan.id"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (Index("uq_mess_sub_active", "tenant_id", "student_id", unique=True, postgresql_where=text("active")),)


# ---------------- Inventory / canteen / stores ----------------


class InventoryItem(TenantModel):
    __tablename__ = "inventory_item"
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(20))  # canteen|uniform|stationery|consumable|asset
    unit: Mapped[str] = mapped_column(String(10), default="pc")
    price_minor: Mapped[int] = mapped_column(default=0)
    stock_qty: Mapped[int] = mapped_column(default=0)
    reorder_level: Mapped[int] = mapped_column(default=0)
    allow_negative: Mapped[bool] = mapped_column(Boolean, default=False)
    allergens: Mapped[list] = mapped_column(JSON, default=list)
    serial_tracked: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class StockMovement(TenantModel):
    """Append-only stock ledger; reversals are new movements."""

    __tablename__ = "stock_movement"
    item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inventory_item.id"), index=True)
    qty: Mapped[int]
    kind: Mapped[str] = mapped_column(String(20))  # receipt|issue|sale|return|adjustment|transfer|reversal
    ref_type: Mapped[str | None] = mapped_column(String(30))
    ref_id: Mapped[uuid.UUID | None]
    reason: Mapped[str | None] = mapped_column(String(200))


class PosOrder(TenantModel):
    __tablename__ = "pos_order"
    campus_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campus.id"))
    lines: Mapped[list] = mapped_column(JSON)
    total_minor: Mapped[int]
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    payment_mode: Mapped[str] = mapped_column(String(20))  # cash|institution_account|online
    status: Mapped[str] = mapped_column(String(20))  # paid|pending|cancelled|refunded
    student_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("student.id"))
    idempotency_key: Mapped[str] = mapped_column(String(120))
    __table_args__ = (UniqueConstraint("tenant_id", "idempotency_key"),)


class MealPlan(TenantModel):
    """A canteen meal plan sold for a period (V4-16.03.01): e.g. "Lunch, Term 1"."""

    __tablename__ = "meal_plan"
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(120))
    meal: Mapped[str] = mapped_column(String(20))  # breakfast|lunch|snack|dinner
    campus_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campus.id"))
    price_minor: Mapped[int]
    valid_from: Mapped[date] = mapped_column(Date)
    valid_to: Mapped[date] = mapped_column(Date)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (UniqueConstraint("tenant_id", "code"), CheckConstraint("price_minor >= 0", name="meal_price_nonneg"))


class MealSubscription(TenantModel):
    __tablename__ = "meal_subscription"
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("meal_plan.id"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active|cancelled
    charge_key: Mapped[str] = mapped_column(String(120))
    cancelled_at: Mapped[datetime | None]
    __table_args__ = (Index("uq_meal_subscription_active", "tenant_id", "plan_id", "student_id", unique=True,
                            postgresql_where=text("status = 'active'")),)


class MealToken(TenantModel):
    """One meal served: at most one per student, meal and institution day."""

    __tablename__ = "meal_token"
    subscription_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("meal_subscription.id"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    meal: Mapped[str] = mapped_column(String(20))
    served_on: Mapped[date] = mapped_column(Date)
    token_no: Mapped[int]
    campus_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campus.id"))
    __table_args__ = (UniqueConstraint("tenant_id", "student_id", "meal", "served_on"),)


class CanteenDayClose(TenantModel):
    """Counter close for one institution day and campus: expected cash vs counted, tokens served."""

    __tablename__ = "canteen_day_close"
    day: Mapped[date] = mapped_column(Date)
    campus_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campus.id"))
    totals: Mapped[dict] = mapped_column(JSON)
    cash_expected_minor: Mapped[int]
    cash_counted_minor: Mapped[int]
    variance_minor: Mapped[int]
    tokens_served: Mapped[int]
    note: Mapped[str | None] = mapped_column(String(300))
    scope: Mapped[str] = mapped_column(String(40))  # campus id, or "all" for counters without a campus
    __table_args__ = (UniqueConstraint("tenant_id", "day", "scope"),)


class Vendor(TenantModel):
    __tablename__ = "vendor"
    name: Mapped[str] = mapped_column(String(200))
    gstin: Mapped[str | None] = mapped_column(String(20))
    bank_account_last4: Mapped[str | None] = mapped_column(String(4))
    status: Mapped[str] = mapped_column(String(20), default="active")


class PurchaseRequest(TenantModel):
    __tablename__ = "purchase_request"
    title: Mapped[str] = mapped_column(String(200))
    lines: Mapped[list] = mapped_column(JSON)  # [{item_id, qty, est_unit_minor}]
    estimate_minor: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default="submitted")  # submitted|approved|rejected|ordered
    approved_by: Mapped[uuid.UUID | None]
    budget_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("budget.id"))
    over_budget: Mapped[bool] = mapped_column(Boolean, default=False)  # approved as a budget exception


class Quotation(TenantModel):
    __tablename__ = "purchase_quotation"
    request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("purchase_request.id"), index=True)
    vendor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vendor.id"))
    amount_minor: Mapped[int]
    lines: Mapped[list] = mapped_column(JSON)  # [{item_id, qty, unit_minor}]


class PurchaseOrder(TenantModel):
    __tablename__ = "purchase_order"
    number: Mapped[str] = mapped_column(String(30))
    request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("purchase_request.id"))
    quotation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("purchase_quotation.id"))
    vendor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vendor.id"))
    lines: Mapped[list] = mapped_column(JSON)
    amount_minor: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default="issued")  # issued|received|billed|closed
    __table_args__ = (UniqueConstraint("tenant_id", "number"), UniqueConstraint("tenant_id", "request_id"))


class GoodsReceipt(TenantModel):
    __tablename__ = "goods_receipt"
    po_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("purchase_order.id"), index=True)
    lines: Mapped[list] = mapped_column(JSON)  # [{item_id, qty}]
    received_by: Mapped[uuid.UUID | None]


class SupplierBill(TenantModel):
    __tablename__ = "supplier_bill"
    po_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("purchase_order.id"), index=True)
    bill_no: Mapped[str] = mapped_column(String(40))
    amount_minor: Mapped[int]
    match_status: Mapped[str] = mapped_column(String(20))  # matched|mismatch
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|approved|on_hold
    approved_by: Mapped[uuid.UUID | None]
    __table_args__ = (UniqueConstraint("tenant_id", "po_id", "bill_no"),)


# ---------------- Facilities / maintenance ----------------


class FacilityResource(TenantModel):
    __tablename__ = "facility_resource"
    campus_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campus.id"))
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(30))  # classroom|auditorium|lab|field|equipment
    capacity: Mapped[int] = mapped_column(default=0)
    buffer_minutes: Mapped[int] = mapped_column(default=0)
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False)
    hourly_fee_minor: Mapped[int] = mapped_column(default=0, server_default="0")  # hire charge, INR minor units


class FacilityBooking(TenantModel):
    """Exclusion constraint (in migration) forbids overlapping confirmed bookings per resource."""

    __tablename__ = "facility_booking"
    resource_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("facility_resource.id"), index=True)
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]
    purpose: Mapped[str] = mapped_column(String(200))
    attendees: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(20), default="confirmed")  # requested|confirmed|cancelled
    series_id: Mapped[uuid.UUID | None]
    fee_minor: Mapped[int] = mapped_column(default=0, server_default="0")  # hire charge for this slot (recorded)


class MaintenanceTicket(TenantModel):
    __tablename__ = "maintenance_ticket"
    campus_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campus.id"))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(String(200))
    priority: Mapped[str] = mapped_column(String(5), default="p3")  # p1..p4
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|assigned|in_progress|resolved|closed
    assigned_to: Mapped[uuid.UUID | None]
    sla_due_at: Mapped[datetime]
    escalated: Mapped[bool] = mapped_column(Boolean, default=False)
    safety_incident: Mapped[bool] = mapped_column(Boolean, default=False)
    resolved_at: Mapped[datetime | None]
    kind: Mapped[str] = mapped_column(String(20), default="repair", server_default="repair")  # repair|preventive|inspection
    asset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("fixed_asset.id"), index=True)
    plan_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("maintenance_plan.id"))
    vendor_name: Mapped[str | None] = mapped_column(String(200))
    parts: Mapped[list | None] = mapped_column(JSON)  # [{item, qty, cost_minor}]
    parts_cost_minor: Mapped[int] = mapped_column(default=0, server_default="0")
    resolution_note: Mapped[str | None] = mapped_column(String(1000))
    inspection_result: Mapped[str | None] = mapped_column(String(10))  # pass|fail (inspections only)


class MaintenancePlan(TenantModel):
    """Preventive maintenance or inspection that repeats: a job is opened automatically when it falls due."""

    __tablename__ = "maintenance_plan"
    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20))  # preventive|inspection
    asset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("fixed_asset.id"))
    campus_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campus.id"))
    location: Mapped[str | None] = mapped_column(String(200))
    every_days: Mapped[int]
    next_due_on: Mapped[date] = mapped_column(Date)
    priority: Mapped[str] = mapped_column(String(5), default="p3")
    active: Mapped[bool] = mapped_column(Boolean, default=True)


# ---------------- Events, sports, lost & found ----------------


class CampusEvent(TenantModel):
    __tablename__ = "campus_event"
    title: Mapped[str] = mapped_column(String(200))
    starts_at: Mapped[datetime]
    capacity: Mapped[int]
    fee_minor: Mapped[int] = mapped_column(default=0)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|closed|cancelled|completed
    requires_permission: Mapped[bool] = mapped_column(Boolean, default=False)


class EventRegistration(TenantModel):
    __tablename__ = "event_registration"
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("campus_event.id"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    status: Mapped[str] = mapped_column(String(20), default="registered")  # registered|awaiting_consent|declined|cancelled
    paid_minor: Mapped[int] = mapped_column(default=0)  # the fee charged for this registration (finance holds payments)
    consent_status: Mapped[str] = mapped_column(String(20), default="not_needed")  # not_needed|pending|given|declined
    consent_by: Mapped[uuid.UUID | None]
    consent_at: Mapped[datetime | None]
    charge_key: Mapped[str | None] = mapped_column(String(100))  # finance charge source_key for this registration
    __table_args__ = (UniqueConstraint("tenant_id", "event_id", "student_id"),)


class Club(TenantModel):
    __tablename__ = "club"
    kind: Mapped[str] = mapped_column(String(20))  # house|club|team
    name: Mapped[str] = mapped_column(String(120))
    coach_user_id: Mapped[uuid.UUID | None]
    points: Mapped[int] = mapped_column(default=0)
    __table_args__ = (UniqueConstraint("tenant_id", "kind", "name"),)


class ClubMember(TenantModel):
    __tablename__ = "club_member"
    club_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("club.id"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    role: Mapped[str] = mapped_column(String(30), default="member")
    __table_args__ = (UniqueConstraint("tenant_id", "club_id", "student_id"),)


class TeamSession(TenantModel):
    """A training session or fixture for a team/club (V4-17.02.01). Away fixtures need guardian travel consent."""

    __tablename__ = "team_session"
    club_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("club.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # training|fixture
    title: Mapped[str] = mapped_column(String(200))
    starts_at: Mapped[datetime]
    venue: Mapped[str] = mapped_column(String(200))
    opponent: Mapped[str | None] = mapped_column(String(200))
    competition: Mapped[str | None] = mapped_column(String(200))
    away: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="scheduled")  # scheduled|completed|cancelled
    result: Mapped[str | None] = mapped_column(String(300))


class TeamSessionMember(TenantModel):
    """Per-student attendance and (for away fixtures) the guardian's travel decision."""

    __tablename__ = "team_session_member"
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("team_session.id"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"))
    attendance: Mapped[str | None] = mapped_column(String(20))  # present|absent|excused
    travel_consent: Mapped[str] = mapped_column(String(20), default="not_needed")  # not_needed|pending|given|declined
    consent_by: Mapped[uuid.UUID | None]
    consent_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("tenant_id", "session_id", "student_id"),)


class LostItem(TenantModel):
    __tablename__ = "lost_item"
    description: Mapped[str] = mapped_column(String(300))
    location: Mapped[str] = mapped_column(String(200))
    photo_file_id: Mapped[uuid.UUID | None]
    hidden_marks: Mapped[str | None] = mapped_column(String(300))  # used to verify claims; never listed publicly
    status: Mapped[str] = mapped_column(String(20), default="found")  # found|claimed|verified|collected|disposed
    claimant_name: Mapped[str | None] = mapped_column(String(200))
    claim_details: Mapped[str | None] = mapped_column(Text)
    verified_by: Mapped[uuid.UUID | None]
    collected_at: Mapped[datetime | None]
    claimed_by: Mapped[uuid.UUID | None]  # the signed-in person who made the claim
    claim_file_id: Mapped[uuid.UUID | None]  # optional proof (receipt, photo) attached by the claimant
    collected_by_name: Mapped[str | None] = mapped_column(String(200))  # who took it away, checked at the counter
    handed_over_by: Mapped[uuid.UUID | None]
    disposed_reason: Mapped[str | None] = mapped_column(String(300))


# ---------------- Actor stamping ----------------
# Campus rows are created without an explicit created_by; maker-checker rules (procurement approval,
# bill approval, hostel leave, booking cancellation) depend on it, so stamp it from the request context.
from sqlalchemy import event as _event  # noqa: E402
from sqlalchemy.orm import Session as _Session  # noqa: E402


@_event.listens_for(_Session, "before_flush")
def _stamp_campus_created_by(session, _flush_ctx, _instances):
    uid = session.info.get("user_id")
    if uid is None:
        return
    for obj in session.new:
        if type(obj).__module__ == __name__ and getattr(obj, "created_by", None) is None:
            obj.created_by = uid


# ---------------- Fixed assets, post register, health checkups (gap build 2026-12-24) ----------------


class FixedAsset(TenantModel):
    """Tagged equipment and furniture with a custodian and straight-line depreciation."""

    __tablename__ = "fixed_asset"
    tag: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(40))
    campus_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campus.id"))
    location: Mapped[str | None] = mapped_column(String(120))
    custodian: Mapped[str | None] = mapped_column(String(200))
    serial_no: Mapped[str | None] = mapped_column(String(80))
    vendor: Mapped[str | None] = mapped_column(String(200))
    purchase_date: Mapped[date | None] = mapped_column(Date)
    cost_minor: Mapped[int] = mapped_column(default=0)
    salvage_minor: Mapped[int] = mapped_column(default=0)
    useful_life_months: Mapped[int] = mapped_column(default=60)
    warranty_until: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="in_use")  # in_use|in_store|repair|lost|disposed
    disposed_on: Mapped[date | None] = mapped_column(Date)
    disposal_note: Mapped[str | None] = mapped_column(String(500))
    disposal_requested_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    disposal_requested_at: Mapped[datetime | None]
    version: Mapped[int] = mapped_column(default=1)
    __table_args__ = (UniqueConstraint("tenant_id", "tag"),)


class AssetMovement(TenantModel):
    """Append-only history of where an asset went and who holds it."""

    __tablename__ = "asset_movement"
    asset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fixed_asset.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # registered|moved|repair|returned|lost|disposed|verified
    from_location: Mapped[str | None] = mapped_column(String(120))
    to_location: Mapped[str | None] = mapped_column(String(120))
    custodian: Mapped[str | None] = mapped_column(String(200))
    note: Mapped[str | None] = mapped_column(String(500))


class PostalEntry(TenantModel):
    """Front-office register of letters, parcels and couriers coming in or going out."""

    __tablename__ = "postal_entry"
    ref_no: Mapped[str] = mapped_column(String(30))
    direction: Mapped[str] = mapped_column(String(10))  # inward|outward
    kind: Mapped[str] = mapped_column(String(20))  # letter|parcel|courier|legal|cheque
    campus_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campus.id"))
    party: Mapped[str] = mapped_column(String(200))  # sender for inward, recipient for outward
    addressee: Mapped[str | None] = mapped_column(String(200))  # person/department inside the institution
    carrier: Mapped[str | None] = mapped_column(String(120))
    tracking_no: Mapped[str | None] = mapped_column(String(80))
    note: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20), default="received")  # received|handed_over|dispatched|returned
    handed_to: Mapped[str | None] = mapped_column(String(200))
    handed_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("tenant_id", "ref_no"),)


class HealthCheckup(TenantModel):
    """A school health checkup campaign (e.g. annual medical, dental or eye camp) for some or all sections."""

    __tablename__ = "health_checkup"
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20))  # general|dental|vision|hearing
    held_on: Mapped[date] = mapped_column(Date)
    conducted_by: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|published
    published_at: Mapped[datetime | None]


class CheckupResult(TenantModel):
    __tablename__ = "checkup_result"
    checkup_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("health_checkup.id"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("student.id"), index=True)
    height_mm: Mapped[int | None]
    weight_g: Mapped[int | None]
    vision_left: Mapped[str | None] = mapped_column(String(10))
    vision_right: Mapped[str | None] = mapped_column(String(10))
    dental: Mapped[str | None] = mapped_column(String(200))
    hearing: Mapped[str | None] = mapped_column(String(40))
    findings: Mapped[str | None] = mapped_column(String(1000))
    referral: Mapped[str | None] = mapped_column(String(500))
    __table_args__ = (UniqueConstraint("tenant_id", "checkup_id", "student_id"),)


# ---------------- Science and computer labs (gap build 2026-12-24) ----------------


class Lab(TenantModel):
    """A practical lab room with an in-charge, its equipment and consumables, and a period booking diary."""

    __tablename__ = "lab"
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20))  # physics|chemistry|biology|computer|language|robotics|other
    campus_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campus.id"))
    room: Mapped[str | None] = mapped_column(String(60))
    capacity: Mapped[int] = mapped_column(default=30)
    in_charge: Mapped[str | None] = mapped_column(String(200))
    safety_note: Mapped[str | None] = mapped_column(String(1000))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (UniqueConstraint("tenant_id", "name"),)


class LabItem(TenantModel):
    """Equipment (counted pieces), consumables and chemicals held in one lab. quantity never goes below zero."""

    __tablename__ = "lab_item"
    lab_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lab.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20))  # equipment|consumable|chemical
    unit: Mapped[str] = mapped_column(String(20), default="pcs")
    quantity: Mapped[int] = mapped_column(default=0)
    min_level: Mapped[int] = mapped_column(default=0)
    hazard: Mapped[str | None] = mapped_column(String(120))  # e.g. "corrosive", "flammable"
    asset_tag: Mapped[str | None] = mapped_column(String(40))
    version: Mapped[int] = mapped_column(default=1)
    __table_args__ = (UniqueConstraint("tenant_id", "lab_id", "name"), CheckConstraint("quantity >= 0", name="lab_item_quantity_nonnegative"))


class LabMovement(TenantModel):
    """Append-only stock history: practical use, restock, breakage (optionally by a student) and stock counts."""

    __tablename__ = "lab_movement"
    item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lab_item.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # used|restocked|broken|counted
    delta: Mapped[int]
    balance: Mapped[int]
    booking_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lab_booking.id"))
    student_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("student.id"))
    note: Mapped[str | None] = mapped_column(String(500))


class LabBooking(TenantModel):
    """A lab booked for a class for one or more periods on a day. Overlapping bookings are refused."""

    __tablename__ = "lab_booking"
    lab_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lab.id"), index=True)
    section_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("section.id"))
    on_date: Mapped[date] = mapped_column(Date)
    start_period: Mapped[int]
    end_period: Mapped[int]
    purpose: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(20), default="booked")  # booked|cancelled|done
    cancel_reason: Mapped[str | None] = mapped_column(String(300))


# ---------------- CCTV camera register (gap build 2026-12-24; no live video in the app) ----------------


class Camera(TenantModel):
    """A CCTV camera on the register. Video stays on the institution's recorder; the app holds no stream URL."""

    __tablename__ = "cctv_camera"
    code: Mapped[str] = mapped_column(String(30))
    location: Mapped[str] = mapped_column(String(200))
    campus_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("campus.id"))
    area: Mapped[str] = mapped_column(String(20))  # gate|corridor|classroom|playground|parking|office|lab|hostel|other
    recorder: Mapped[str | None] = mapped_column(String(120))
    channel: Mapped[int | None]
    retention_days: Mapped[int] = mapped_column(default=30)
    status: Mapped[str] = mapped_column(String(20), default="working")  # working|faulty|offline|removed
    last_checked_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)


class CameraCheck(TenantModel):
    """Append-only daily checks of whether a camera is recording."""

    __tablename__ = "cctv_check"
    camera_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cctv_camera.id"), index=True)
    status: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(String(500))


class FootageRequest(TenantModel):
    """A request to view or copy recorded footage. Needs a reason and a different person's approval."""

    __tablename__ = "cctv_footage_request"
    camera_ids: Mapped[list] = mapped_column(JSON)
    from_at: Mapped[datetime]
    to_at: Mapped[datetime]
    purpose: Mapped[str] = mapped_column(String(20))  # incident|safety|lost_property|complaint|police
    reason: Mapped[str] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|approved|rejected|closed
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(String(500))
    outcome: Mapped[str | None] = mapped_column(String(500))
