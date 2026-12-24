"""Domain report datasets (gap build 2026-12-24): fees, payments, attendance, transport, staff and marks.

Same rules as the built-in datasets: tenant RLS, then campus and object scope (student_scope / campus_ids) in the
base query before any filter or aggregation. Money is shown in rupees (minor units / 100). Salary and bank fields are
never registered. Each dataset carries ready-made "starter" specs that the Reports screen opens in the builder."""
from __future__ import annotations

from sqlalchemy import Select, select

from ...core.access import Ctx
from .reports import Dataset, Field, register_dataset

STARTERS: dict[str, list[dict]] = {}


def _scoped_students():
    from ...core.scope import student_scope

    return student_scope


def _fee_lines_base(ctx: Ctx) -> Select:
    from ..finance.models import Invoice, InvoiceLine
    from ..students.models import Student

    return (select().select_from(InvoiceLine).join(Invoice, Invoice.id == InvoiceLine.invoice_id)
            .join(Student, Student.id == InvoiceLine.student_id)
            .where(Student.id.in_(_scoped_students()(ctx)), InvoiceLine.status != "cancelled"))


def _payments_base(ctx: Ctx) -> Select:
    from ..finance.models import Payment
    from ..students.models import Student

    return (select().select_from(Payment).join(Student, Student.id == Payment.student_id)
            .where(Student.id.in_(_scoped_students()(ctx))))


def _attendance_base(ctx: Ctx) -> Select:
    from ..academics.models import Section
    from ..academics.ops_models import AttendanceRecord, AttendanceSession
    from ..students.models import Student

    return (select().select_from(AttendanceRecord).join(AttendanceSession, AttendanceSession.id == AttendanceRecord.session_id)
            .join(Section, Section.id == AttendanceSession.section_id).join(Student, Student.id == AttendanceRecord.student_id)
            .where(Student.id.in_(_scoped_students()(ctx)), AttendanceSession.status == "published"))


def _transport_base(ctx: Ctx) -> Select:
    from ..campus.models import TransportAllocation, TransportRoute, TransportStop
    from ..students.models import Student

    q = (select().select_from(TransportAllocation).join(TransportRoute, TransportRoute.id == TransportAllocation.route_id)
         .join(TransportStop, TransportStop.id == TransportAllocation.stop_id).join(Student, Student.id == TransportAllocation.student_id)
         .where(Student.id.in_(_scoped_students()(ctx))))
    if ctx.principal.campus_ids:
        q = q.where(TransportRoute.campus_id.in_(ctx.principal.campus_ids))
    return q


def _staff_base(ctx: Ctx) -> Select:
    from ..academics.models import Department
    from ..people.models import Designation, Employee

    q = (select().select_from(Employee).outerjoin(Department, Department.id == Employee.department_id)
         .outerjoin(Designation, Designation.id == Employee.designation_id))
    if ctx.principal.campus_ids:
        q = q.where(Employee.campus_id.in_(ctx.principal.campus_ids))
    return q


def _marks_base(ctx: Ctx) -> Select:
    from ..academics.models import Subject
    from ..exams.models import ExamSession, MarkEntry
    from ..students.models import Student

    # Published sessions only: marks still in entry or moderation never reach a report.
    return (select().select_from(MarkEntry).join(ExamSession, ExamSession.id == MarkEntry.session_id)
            .join(Subject, Subject.id == MarkEntry.subject_id).join(Student, Student.id == MarkEntry.student_id)
            .where(Student.id.in_(_scoped_students()(ctx)), ExamSession.status == "published"))


def register() -> None:
    from ..academics.models import Department, Section, Subject
    from ..academics.ops_models import AttendanceRecord, AttendanceSession
    from ..campus.models import TransportAllocation, TransportRoute, TransportStop
    from ..exams.models import ExamSession, MarkEntry
    from ..finance.models import Invoice, InvoiceLine, Payment
    from ..people.models import Designation, Employee
    from ..students.models import Student

    name = Student.first_name + " " + Student.last_name
    due = (InvoiceLine.amount_minor - InvoiceLine.concession_minor - InvoiceLine.paid_minor) / 100.0
    register_dataset(Dataset("fee_dues", "Fees and dues", "finance.fees", "finance.invoice.read", _fee_lines_base, {
        "admission_no": Field(Student.admission_no, "text", "Admission no"),
        "student_name": Field(name, "text", "Student"),
        "invoice_no": Field(Invoice.number, "text", "Invoice"),
        "fee_head": Field(InvoiceLine.fee_head, "text", "Fee head"),
        "due_date": Field(InvoiceLine.due_date, "date", "Due date"),
        "amount": Field(InvoiceLine.amount_minor / 100.0, "number", "Amount (₹)"),
        "concession": Field(InvoiceLine.concession_minor / 100.0, "number", "Concession (₹)"),
        "paid": Field(InvoiceLine.paid_minor / 100.0, "number", "Paid (₹)"),
        "balance": Field(due, "number", "Balance (₹)"),
        "line_status": Field(InvoiceLine.status, "text", "Status"),
    }, description="Fee lines with what is paid and still due (cancelled lines left out)", joins=["invoice", "student"]))
    STARTERS["fee_dues"] = [
        {"name": "Dues by fee head", "spec": {"dataset": "fee_dues", "group_by": ["fee_head"], "aggregations": [
            {"fn": "sum", "field": "amount"}, {"fn": "sum", "field": "paid"}, {"fn": "sum", "field": "balance"}]}},
        {"name": "Students with unpaid fees", "spec": {"dataset": "fee_dues", "fields": [
            "admission_no", "student_name", "fee_head", "due_date", "balance"], "filters": [
            {"field": "balance", "op": "gt", "value": 0}], "sort": [{"field": "due_date", "dir": "asc"}]}},
    ]
    register_dataset(Dataset("fee_payments", "Fee payments", "finance.fees", "finance.payment.read", _payments_base, {
        "admission_no": Field(Student.admission_no, "text", "Admission no"),
        "student_name": Field(name, "text", "Student"),
        "mode": Field(Payment.mode, "text", "Mode"),
        "status": Field(Payment.status, "text", "Status"),
        "amount": Field(Payment.amount_minor / 100.0, "number", "Amount (₹)"),
        "captured_at": Field(Payment.captured_at, "date", "Received on"),
    }, description="Payments received from students"))
    STARTERS["fee_payments"] = [
        {"name": "Collections by mode", "spec": {"dataset": "fee_payments", "group_by": ["mode"], "aggregations": [
            {"fn": "count"}, {"fn": "sum", "field": "amount"}], "filters": [{"field": "status", "op": "eq", "value": "captured"}]}},
    ]
    register_dataset(Dataset("attendance", "Attendance", "academics.attendance", "academics.attendance.read", _attendance_base, {
        "on_date": Field(AttendanceSession.on_date, "date", "Date"),
        "section": Field(Section.name, "text", "Class"),
        "admission_no": Field(Student.admission_no, "text", "Admission no"),
        "student_name": Field(name, "text", "Student"),
        "status": Field(AttendanceRecord.status, "text", "Mark"),
        "period": Field(AttendanceSession.period, "number", "Period"),
    }, description="Published attendance marks"))
    STARTERS["attendance"] = [
        {"name": "Absences by class", "spec": {"dataset": "attendance", "group_by": ["section"], "aggregations": [{"fn": "count"}],
                                               "filters": [{"field": "status", "op": "eq", "value": "absent"}]}},
        {"name": "Marks by status", "spec": {"dataset": "attendance", "group_by": ["status"], "aggregations": [{"fn": "count"}]}},
    ]
    register_dataset(Dataset("transport", "Transport riders", "campus.transport", "campus.transport.administer", _transport_base, {
        "route": Field(TransportRoute.code, "text", "Route"),
        "route_name": Field(TransportRoute.name, "text", "Route name"),
        "stop": Field(TransportStop.name, "text", "Stop"),
        "pickup_time": Field(TransportStop.pickup_time, "text", "Pickup"),
        "admission_no": Field(Student.admission_no, "text", "Admission no"),
        "student_name": Field(name, "text", "Student"),
        "active": Field(TransportAllocation.active, "bool", "Active"),
    }, description="Students on each route and stop"))
    STARTERS["transport"] = [
        {"name": "Riders per route", "spec": {"dataset": "transport", "group_by": ["route"], "aggregations": [{"fn": "count"}],
                                              "filters": [{"field": "active", "op": "eq", "value": True}]}},
    ]
    register_dataset(Dataset("staff", "Staff", "people.hr", "people.employee.read", _staff_base, {
        "employee_no": Field(Employee.employee_no, "text", "Employee no"),
        "full_name": Field(Employee.full_name, "text", "Name"),
        "department": Field(Department.name, "text", "Department"),
        "designation": Field(Designation.name, "text", "Designation"),
        "status": Field(Employee.status, "text", "Status"),
        "join_date": Field(Employee.join_date, "date", "Joined"),
    }, description="Staff records (no salary or bank details)"))
    STARTERS["staff"] = [
        {"name": "Staff by department", "spec": {"dataset": "staff", "group_by": ["department"], "aggregations": [{"fn": "count"}]}},
    ]
    register_dataset(Dataset("marks", "Exam marks", "academics.exams", "exams.result.read", _marks_base, {
        "exam": Field(ExamSession.name, "text", "Exam"),
        "subject": Field(Subject.code, "text", "Subject"),
        "component": Field(MarkEntry.component, "text", "Component"),
        "admission_no": Field(Student.admission_no, "text", "Admission no"),
        "student_name": Field(name, "text", "Student"),
        "marks": Field(MarkEntry.marks + MarkEntry.moderation_delta, "number", "Marks"),
    }, description="Marks from published exams only"))
    STARTERS["marks"] = [
        {"name": "Average marks by subject", "spec": {"dataset": "marks", "group_by": ["subject"], "aggregations": [
            {"fn": "avg", "field": "marks"}, {"fn": "min", "field": "marks"}, {"fn": "max", "field": "marks"}]}},
        {"name": "Marksheet", "spec": {"dataset": "marks", "fields": ["exam", "admission_no", "student_name", "subject",
                                                                     "component", "marks"],
                                       "sort": [{"field": "admission_no", "dir": "asc"}]}},
    ]
