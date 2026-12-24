"""Report Studio semantic catalog and safe query builder (V4-22).

Only registered datasets, fields, filters, sorts and aggregations are accepted. Tenant (RLS), campus and
object scope (core.scope.student_scope) are applied to the base query BEFORE filters/aggregation/export.
"""
from __future__ import annotations

import operator
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import Select, func, literal_column, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from ...core.access import Ctx
from ...core.errors import Forbidden, Unprocessable

ROW_CAP = 5000
STATEMENT_TIMEOUT_MS = 5000
OPS = {"eq", "ne", "lt", "le", "gt", "ge", "contains", "in"}
AGGS = {"count", "sum", "avg", "min", "max"}


@dataclass
class Field:
    expr: object
    type: str  # text|number|date|bool
    label: str
    permission: str | None = None  # field-level permission
    sensitive: bool = False


@dataclass
class Dataset:
    key: str
    label: str
    feature: str
    permission: str
    base: Callable[[Ctx], Select]
    fields: dict[str, Field]
    min_cohort: int = 0
    description: str = ""
    joins: list[str] = field(default_factory=list)


DATASETS: dict[str, Dataset] = {}


def register_dataset(ds: Dataset) -> None:
    if ds.key in DATASETS:
        raise ValueError(f"dataset {ds.key} already registered")
    DATASETS[ds.key] = ds


def _students_base(ctx: Ctx) -> Select:
    from ...core.scope import student_scope
    from ..students.models import Student

    return select().select_from(Student).where(Student.id.in_(student_scope(ctx)))


def _enrollment_base(ctx: Ctx) -> Select:
    from ...core.scope import student_scope
    from ..academics.models import AcademicYear, Enrollment, Section
    from ..students.models import Student

    return (select().select_from(Enrollment).join(Student, Student.id == Enrollment.student_id)
            .join(Section, Section.id == Enrollment.section_id).join(AcademicYear, AcademicYear.id == Enrollment.academic_year_id)
            .where(Student.id.in_(student_scope(ctx))))


def _guardian_base(ctx: Ctx) -> Select:
    from ...core.scope import student_scope
    from ..students.models import Guardian, GuardianStudent, Student

    return (select().select_from(GuardianStudent).join(Guardian, Guardian.id == GuardianStudent.guardian_id)
            .join(Student, Student.id == GuardianStudent.student_id).where(Student.id.in_(student_scope(ctx))))


def _sections_base(ctx: Ctx) -> Select:
    from ..academics.models import AcademicYear, Section

    q = select().select_from(Section).join(AcademicYear, AcademicYear.id == Section.academic_year_id)
    if ctx.principal.campus_ids:
        q = q.where(Section.campus_id.in_(ctx.principal.campus_ids))
    return q


def _register_builtin() -> None:
    from ..academics.models import AcademicYear, Enrollment, Section
    from ..students.models import Guardian, GuardianStudent, Student

    register_dataset(Dataset("students", "Students", "student.master", "students.student.read", _students_base, {
        "admission_no": Field(Student.admission_no, "text", "Admission no"),
        "first_name": Field(Student.first_name, "text", "First name"),
        "last_name": Field(Student.last_name, "text", "Last name"),
        "status": Field(Student.status, "text", "Status"),
        "gender": Field(Student.gender, "text", "Gender"),
        "is_adult": Field(Student.is_adult, "bool", "Adult learner"),
        "date_of_birth": Field(Student.date_of_birth, "date", "Date of birth", permission="students.sensitive.read",
                               sensitive=True),
        "house": Field(Student.house, "text", "House"),
    }, description="Authorised student records"))
    register_dataset(Dataset("enrollments", "Enrollments", "academics.structure", "academics.structure.read", _enrollment_base, {
        "admission_no": Field(Student.admission_no, "text", "Admission no"),
        "student_name": Field(Student.first_name + " " + Student.last_name, "text", "Student"),
        "section": Field(Section.name, "text", "Section"),
        "semester": Field(Section.semester, "number", "Semester"),
        "academic_year": Field(AcademicYear.code, "text", "Academic year"),
        "roll_no": Field(Enrollment.roll_no, "text", "Roll no"),
        "enrollment_status": Field(Enrollment.status, "text", "Enrollment status"),
    }, joins=["student", "section", "academic_year"], min_cohort=0))
    register_dataset(Dataset("guardians", "Guardian links", "guardian.access", "students.guardian.read", _guardian_base, {
        "admission_no": Field(Student.admission_no, "text", "Admission no"),
        "guardian_name": Field(Guardian.full_name, "text", "Guardian"),
        "relationship": Field(GuardianStudent.relationship, "text", "Relationship"),
        "verified": Field(GuardianStudent.verified, "bool", "Verified"),
        "phone": Field(Guardian.phone, "text", "Phone", permission="students.sensitive.read", sensitive=True),
    }))
    register_dataset(Dataset("sections", "Sections", "academics.structure", "academics.structure.read", _sections_base, {
        "section": Field(Section.name, "text", "Section"),
        "capacity": Field(Section.capacity, "number", "Capacity"),
        "semester": Field(Section.semester, "number", "Semester"),
        "academic_year": Field(AcademicYear.code, "text", "Academic year"),
    }))
    from . import reports_domain

    reports_domain.register()


def catalog_for(ctx: Ctx) -> list[dict]:
    if not DATASETS:
        _register_builtin()
    out = []
    for ds in DATASETS.values():
        eff = ctx.feature(ds.feature)
        if not (eff and eff.enabled) or not ctx.principal.has(ds.permission):
            continue
        from .reports_domain import STARTERS

        out.append({"key": ds.key, "label": ds.label, "description": ds.description, "joins": ds.joins,
                    "starters": STARTERS.get(ds.key, []),
                    "fields": [{"name": k, "type": f.type, "label": f.label, "sensitive": f.sensitive}
                               for k, f in ds.fields.items() if f.permission is None or ctx.principal.has(f.permission)]})
    return out


def _coerce(f: Field, v):
    if f.type == "number":
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise Unprocessable("Filter value must be a number", code="filter_invalid")
    elif f.type == "bool":
        if not isinstance(v, bool):
            raise Unprocessable("Filter value must be true/false", code="filter_invalid")
    elif not isinstance(v, str) or len(v) > 200:
        raise Unprocessable("Filter value must be short text", code="filter_invalid")
    return v


def build(ctx: Ctx, spec: dict) -> tuple[Select, list[str], Dataset]:
    if not DATASETS:
        _register_builtin()
    ds = DATASETS.get(spec.get("dataset"))
    if ds is None:
        raise Unprocessable("Unknown dataset", code="dataset_unknown")
    eff = ctx.feature(ds.feature)
    if not (eff and eff.enabled):
        raise Forbidden("Dataset feature not enabled", code="feature_not_enabled")
    if not ctx.principal.has(ds.permission):
        raise Forbidden("Not permitted to report on this dataset", code="permission_denied")

    def fld(name: str) -> Field:
        if not isinstance(name, str) or name not in ds.fields:
            raise Unprocessable("Field not in approved catalog", code="field_not_allowed", details={"field": name})
        f = ds.fields[name]
        if f.permission and not ctx.principal.has(f.permission):
            raise Forbidden("Not permitted to use this field", code="field_not_permitted", details={"field": name})
        return f

    fields = spec.get("fields") or []
    group_by = spec.get("group_by") or []
    aggs = spec.get("aggregations") or []
    if not isinstance(fields, list) or not fields and not aggs or len(fields) > 30:
        raise Unprocessable("Select 1-30 fields", code="fields_invalid")
    q = ds.base(ctx)
    cols, names = [], []
    if aggs:
        for g in group_by:
            q = q.add_columns(fld(g).expr.label(g))
            names.append(g)
        for a in aggs:
            fn = a.get("fn") if isinstance(a, dict) else None
            if fn not in AGGS:
                raise Unprocessable("Aggregation not allowed", code="aggregation_not_allowed")
            if fn == "count":
                col = func.count()
                label = "count"
            else:
                f = fld(a.get("field"))
                if f.type != "number":
                    raise Unprocessable("Aggregation requires numeric field", code="aggregation_not_allowed")
                col = getattr(func, fn)(f.expr)
                label = f"{fn}_{a['field']}"
            q = q.add_columns(col.label(label))
            names.append(label)
        if group_by:
            q = q.group_by(*[fld(g).expr for g in group_by])
    else:
        for name in fields:
            cols.append(fld(name).expr.label(name))
            names.append(name)
        q = q.add_columns(*cols)
    for flt in spec.get("filters") or []:
        if not isinstance(flt, dict) or flt.get("op") not in OPS:
            raise Unprocessable("Filter operator not allowed", code="filter_invalid")
        f = fld(flt.get("field"))
        op, v = flt["op"], flt.get("value")
        if op == "in":
            if not isinstance(v, list) or len(v) > 100:
                raise Unprocessable("'in' needs a list", code="filter_invalid")
            q = q.where(f.expr.in_([_coerce(f, x) for x in v]))
        elif op == "contains":
            q = q.where(f.expr.ilike("%" + str(_coerce(f, v)).replace("%", r"\%").replace("_", r"\_") + "%"))
        else:
            v = _coerce(f, v)
            if f.type == "bool" and op not in ("eq", "ne"):
                raise Unprocessable("Yes/no fields support only 'is' and 'is not'", code="filter_invalid")
            # Build only the chosen comparison: SQLAlchemy refuses </> against True/False, so an eager dict of all six
            # made every yes/no filter fail with a server error.
            cmp = {"eq": operator.eq, "ne": operator.ne, "lt": operator.lt, "le": operator.le, "gt": operator.gt,
                   "ge": operator.ge}[op]
            q = q.where(cmp(f.expr, v))
    for s in spec.get("sort") or []:
        name = s.get("field") if isinstance(s, dict) else None
        if name not in names:
            raise Unprocessable("Sort must use a selected column", code="sort_not_allowed")
        col = literal_column(f'"{name}"')  # name validated against allowlisted labels above
        q = q.order_by(col.desc() if s.get("dir") == "desc" else col.asc())
    limit = spec.get("limit", 500)
    if not isinstance(limit, int) or limit < 1:
        raise Unprocessable("Invalid limit", code="limit_invalid")
    q = q.limit(min(limit, ROW_CAP))
    return q, names, ds


def run(ctx: Ctx, spec: dict) -> dict:
    q, names, ds = build(ctx, spec)
    db: Session = ctx.db
    # The query runs in a savepoint under a statement timeout: a report that is too heavy is cancelled by Postgres,
    # rolled back to the savepoint (the request transaction stays usable) and reported as a fixable 422.
    try:
        with db.begin_nested():
            db.execute(text(f"SET LOCAL statement_timeout = {int(STATEMENT_TIMEOUT_MS)}"))
            raw = db.execute(q).all()
    except OperationalError as exc:
        if getattr(getattr(exc, "orig", None), "sqlstate", None) != "57014":  # query_canceled
            raise
        raise Unprocessable("This report takes too long to run. Add filters or choose fewer fields.",
                            code="report_too_heavy") from None
    rows = [dict(zip(names, [v.isoformat() if hasattr(v, "isoformat") else v for v in r], strict=True)) for r in raw]
    suppressed = 0
    if ds.min_cohort and "count" in names:
        for r in rows:
            if r["count"] < ds.min_cohort:
                r["count"] = None
                suppressed += 1
    return {"columns": names, "rows": rows, "row_count": len(rows), "capped": len(rows) >= ROW_CAP,
            "suppressed_small_cohorts": suppressed, "scope": "tenant + campus + authorised records"}


def to_csv(result: dict) -> bytes:
    import csv
    import io

    from ...core.text import csv_safe

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([csv_safe(c) for c in result["columns"]])
    for r in result["rows"]:
        w.writerow([csv_safe(r[c]) for c in result["columns"]])
    return buf.getvalue().encode("utf-8")


# ---------------- Dashboard metrics ----------------

@dataclass
class Metric:
    key: str
    label: str
    definition: str
    permission: str
    feature: str
    compute: Callable[[Ctx], int]


def _count(stmt):
    return lambda ctx: ctx.db.scalar(select(func.count()).select_from(stmt(ctx).subquery()))


def _active_students(ctx: Ctx):
    from ...core.scope import student_scope
    from ..students.models import Student

    return ctx.db.scalar(select(func.count()).select_from(Student).where(Student.status == "active",
                                                                         Student.id.in_(student_scope(ctx))))


def _sections(ctx: Ctx):
    from ..academics.models import AcademicYear, Section

    return ctx.db.scalar(select(func.count()).select_from(Section).join(AcademicYear, AcademicYear.id == Section.academic_year_id)
                         .where(AcademicYear.status == "active"))


def _pending_tasks(ctx: Ctx):
    from .models import WorkflowTask

    return ctx.db.scalar(select(func.count()).select_from(WorkflowTask).where(
        WorkflowTask.status.in_(["open", "escalated"]), WorkflowTask.assignee_role.in_(ctx.principal.roles)))


def _unverified_guardians(ctx: Ctx):
    from ...core.scope import student_scope
    from ..students.models import GuardianStudent

    return ctx.db.scalar(select(func.count()).select_from(GuardianStudent).where(
        GuardianStudent.verified.is_(False), GuardianStudent.student_id.in_(student_scope(ctx))))


METRICS: dict[str, Metric] = {m.key: m for m in [
    Metric("active_students", "Active students", "Students with status active within your authorised scope",
           "students.student.read", "student.master", _active_students),
    Metric("active_sections", "Sections this year", "Sections in the active academic year", "academics.structure.read",
           "academics.structure", _sections),
    Metric("my_pending_approvals", "Approvals waiting", "Open or escalated workflow tasks assigned to your roles",
           "studio.workflow.decide", "studio.workflow", _pending_tasks),
    Metric("unverified_guardian_links", "Unverified guardian links", "Guardian-student links awaiting verification",
           "students.guardian.read", "guardian.access", _unverified_guardians),
]}


def register_metric(m: Metric) -> None:
    METRICS[m.key] = m
