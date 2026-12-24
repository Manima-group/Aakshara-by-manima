"""Staff import from CSV (gap build 2026-12-24). Dry run first; the real run applies all rows or none.
Existing staff numbers are skipped, so a file can be re-run safely."""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import ValidationError
from sqlalchemy import select

from ...core.access import Ctx, access
from ...core.csvimport import CsvIn, parse_date, read_rows, result
from ...core.scope import campus_allowed
from ..academics.models import Department
from ..tenancy.models import Campus
from .models import Designation, Employee
from .routes import EmployeeIn, _create_employee

router = APIRouter(prefix="/api/v1/people", tags=["people-imports"])
HR = "people.hr"
COLUMNS = ["employee_no", "full_name", "join_date", "department", "designation", "campus", "annual_leave_days", "bank_account_last4",
           "date_of_birth"]


@router.get("/employees/import/template")
def staff_template(ctx: Ctx = access(HR, "people.employee.create")):
    return {"columns": COLUMNS, "required": ["employee_no", "full_name", "join_date"],
            "example": "employee_no,full_name,join_date,department,designation,campus\nT-104,Meena Rao,2026-06-01,SCI,TGT,MAIN"}


@router.post("/employees/import")
def import_staff(body: CsvIn, ctx: Ctx = access(HR, "people.employee.create")):
    rows = read_rows(body.csv, {"employee_no", "full_name", "join_date"})
    depts = {d.code.upper(): d for d in ctx.db.scalars(select(Department))}
    depts |= {d.name.upper(): d for d in depts.values()}
    desigs = {d.code.upper(): d for d in ctx.db.scalars(select(Designation))}
    desigs |= {d.name.upper(): d for d in desigs.values()}
    campuses = {c.code.upper(): c for c in ctx.db.scalars(select(Campus)) if campus_allowed(ctx, c.id)}
    existing = {e.upper() for e in ctx.db.scalars(select(Employee.employee_no))}
    errors, plans, seen, skipped = [], [], set(), []
    for line, r in rows:
        def err(field, msg, line=line):
            errors.append({"line": line, "field": field, "message": msg})
        no = r.get("employee_no", "").strip()
        if no.upper() in seen:
            err("employee_no", "appears twice in this file")
            continue
        seen.add(no.upper())
        if no.upper() in existing:
            skipped.append(no)
            continue
        try:
            jd = parse_date(r.get("join_date", ""))
        except ValueError as e:
            err("join_date", str(e))
            continue
        dob = None
        if r.get("date_of_birth", "").strip():
            try:
                dob = parse_date(r["date_of_birth"])
            except ValueError as e:
                err("date_of_birth", str(e))
                continue
        dep = r.get("department", "").strip().upper()
        des = r.get("designation", "").strip().upper()
        cam = r.get("campus", "").strip().upper()
        if dep and dep not in depts:
            err("department", f"unknown department '{r['department']}'")
        if des and des not in desigs:
            err("designation", f"unknown designation '{r['designation']}'")
        if cam and cam not in campuses:
            err("campus", f"unknown campus '{r['campus']}'")
        leave = r.get("annual_leave_days", "").strip()
        try:
            body_in = EmployeeIn(employee_no=no, full_name=r.get("full_name", ""), join_date=jd, date_of_birth=dob,
                                 department_id=depts[dep].id if dep in depts else None,
                                 designation_id=desigs[des].id if des in desigs else None,
                                 campus_id=campuses[cam].id if cam in campuses else None,
                                 bank_account_last4=r.get("bank_account_last4") or None,
                                 annual_leave_days=int(leave) if leave else 12)
        except ValidationError as exc:
            for m in exc.errors():
                err(str(m["loc"][0]) if m.get("loc") else "row", m["msg"])
            continue
        except ValueError as exc:
            err("annual_leave_days", str(exc))
            continue
        plans.append(body_in)
    apply = not body.dry_run and not errors
    if apply:
        for p in plans:
            _create_employee(ctx, p)
        ctx.audit("people.staff_imported", "employee", None, after={"created": len(plans), "skipped": len(skipped)})
    return result(len(rows), errors, apply, create=len(plans), skipped_existing=skipped[:200])
