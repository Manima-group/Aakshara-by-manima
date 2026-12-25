"""Aakshara Studio APIs: Form Studio, Custom Fields, Report/Dashboard Studio, Website Studio (V4-20, V4-22)."""
from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, File, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ...core import idempotency
from ...core.access import Ctx, access, client_ip, public
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.models import StoredFile
from ...core.storage import storage
from ...core.tenant_switch import as_tenant
from ...core.text import clean_plain, clean_rich
from ...core.uploads import accept_upload, require_clean
from ...registry.permissions import permissions_for
from ...security import ratelimit
from ...security.captcha import verify_captcha
from ..entitlements.resolver import resolve
from ..tenancy.models import Membership, Tenant
from . import forms as formlib
from . import reports as rep
from .models import (
    CustomFieldDefinition,
    DashboardLayout,
    FormDefinition,
    FormSubmission,
    FormVersion,
    ReportDefinition,
    ReportExport,
    ReportSchedule,
    ReportVersion,
    SitePage,
    SiteVersion,
)

router = APIRouter(prefix="/api/v1", tags=["studio"])
STAFF_ROLES_EXCLUDED = {"guardian", "student"}


def _is_staff(ctx: Ctx | None) -> bool:
    return bool(ctx and ctx.principal and set(ctx.principal.roles) - STAFF_ROLES_EXCLUDED)


# ============================ Form Studio ============================

class FormIn(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,59}$")
    name: str = Field(min_length=2, max_length=200)
    purpose: Literal["admission", "survey", "leave", "feedback", "complaint", "event", "internship", "general"]
    is_public: bool = False
    action: dict = Field(default_factory=lambda: {"type": "none"})


def _form(ctx: Ctx, form_id: uuid.UUID) -> FormDefinition:
    f = ctx.db.get(FormDefinition, form_id)
    if f is None:
        raise NotFound("Form not found")
    return f


def _check_action(action: dict) -> dict:
    if action.get("type") not in ("none", "start_workflow"):
        raise Unprocessable("Form action must be an approved domain action", code="action_not_allowed")
    if action["type"] == "start_workflow" and not isinstance(action.get("workflow_key"), str):
        raise Unprocessable("workflow_key required", code="action_not_allowed")
    return {"type": action["type"], "workflow_key": action.get("workflow_key")}


@router.get("/studio/forms")
def list_forms(ctx: Ctx = access("studio.forms", "studio.form.read")):
    out = []
    counts = dict(ctx.db.execute(select(FormSubmission.form_id, func.count()).group_by(FormSubmission.form_id)).all())
    for f in ctx.db.scalars(select(FormDefinition).order_by(FormDefinition.key)):
        vers = list(ctx.db.scalars(select(FormVersion).where(FormVersion.form_id == f.id).order_by(FormVersion.version_no)))
        out.append({"id": str(f.id), "key": f.key, "name": f.name, "purpose": f.purpose, "is_public": f.is_public,
                    "action": f.action, "submissions": int(counts.get(f.id, 0)),
                    "live_version": next((v.version_no for v in vers if v.status == "published"), None),
                    "versions": [{"version_no": v.version_no, "status": v.status, "schema": v.schema,
                                  "created_at": v.created_at.isoformat() if v.created_at else None} for v in vers]})
    return out


@router.post("/studio/forms", status_code=201)
def create_form(body: FormIn, ctx: Ctx = access("studio.forms", "studio.form.author")):
    f = FormDefinition(tenant_id=ctx.tenant_id, key=body.key, name=clean_plain(body.name), purpose=body.purpose,
                       is_public=body.is_public, action=_check_action(body.action), created_by=ctx.user_id)
    ctx.db.add(f)
    ctx.db.flush()
    ctx.audit("form.created", "form_definition", f.id, after=body.model_dump())
    return {"id": str(f.id)}


class FormVersionIn(BaseModel):
    schema_: dict = Field(alias="schema")


@router.post("/studio/forms/{form_id}/versions", status_code=201)
def create_form_version(form_id: uuid.UUID, body: FormVersionIn, ctx: Ctx = access("studio.forms", "studio.form.author")):
    f = _form(ctx, form_id)
    schema = formlib.validate_schema(body.schema_)
    n = (ctx.db.scalar(select(func.max(FormVersion.version_no)).where(FormVersion.form_id == f.id)) or 0) + 1
    v = FormVersion(tenant_id=ctx.tenant_id, form_id=f.id, version_no=n, schema=schema, created_by=ctx.user_id)
    ctx.db.add(v)
    ctx.audit("form.version_drafted", "form_definition", f.id, after={"version_no": n})
    return {"version_no": n, "status": "draft"}


class PreviewIn(BaseModel):
    data: dict
    as_staff: bool = False


@router.post("/studio/forms/{form_id}/versions/{n}/preview")
def preview_form(form_id: uuid.UUID, n: int, body: PreviewIn, ctx: Ctx = access("studio.forms", "studio.form.author")):
    v = ctx.db.scalar(select(FormVersion).where(FormVersion.form_id == form_id, FormVersion.version_no == n))
    if v is None:
        raise NotFound("Version not found")
    try:
        return {"valid": True, "cleaned": formlib.validate_submission(v.schema, body.data, is_staff=body.as_staff)}
    except Unprocessable as exc:
        return {"valid": False, "errors": exc.details}


@router.post("/studio/forms/{form_id}/versions/{n}/{action}")
def form_version_status(form_id: uuid.UUID, n: int, action: Literal["publish", "pause", "resume", "retire"],
                        ctx: Ctx = access("studio.forms", "studio.form.publish")):
    _form(ctx, form_id)
    v = ctx.db.scalar(select(FormVersion).where(FormVersion.form_id == form_id, FormVersion.version_no == n).with_for_update())
    if v is None:
        raise NotFound("Version not found")
    allowed = {"publish": {"draft"}, "pause": {"published"}, "resume": {"paused"}, "retire": {"published", "paused", "draft"}}
    if v.status not in allowed[action]:
        raise Conflict(f"Cannot {action} a {v.status} version", code="invalid_transition")
    if action == "publish":
        for other in ctx.db.scalars(select(FormVersion).where(FormVersion.form_id == form_id,
                                                              FormVersion.status.in_(["published", "paused"]))):
            other.status = "retired"
        ctx.db.flush()
        v.status, v.published_by, v.published_at = "published", ctx.user_id, datetime.now(UTC)
    else:
        v.status = {"pause": "paused", "resume": "published", "retire": "retired"}[action]
    ctx.audit(f"form.version_{action}", "form_definition", form_id, after={"version_no": n, "status": v.status})
    return {"version_no": n, "status": v.status}


def _live_version(db, form_id) -> FormVersion | None:
    return db.scalar(select(FormVersion).where(FormVersion.form_id == form_id, FormVersion.status == "published"))


def _submit(ctx: Ctx, f: FormDefinition, data: dict, key: str, *, is_staff: bool, user_id, is_public: bool,
            language: str) -> dict:
    existing = ctx.db.scalar(select(FormSubmission).where(FormSubmission.form_id == f.id, FormSubmission.idempotency_key == key))
    if existing:
        return {"submission_id": str(existing.id), "status": existing.status, "replayed": True}
    v = _live_version(ctx.db, f.id)
    if v is None:
        raise Conflict("Form is not accepting submissions", code="form_not_open")
    if formlib.closed(v.schema):
        raise Conflict("This form has closed", code="form_closed", details={"closed_at": v.schema["closes_at"]})
    cleaned = formlib.validate_submission(v.schema, data, is_staff=is_staff)
    files = [(k, cleaned[k]) for k in formlib.file_fields(v.schema) if cleaned.get(k)]
    if files and is_public:
        raise Unprocessable("Public forms cannot take file uploads", code="file_not_allowed_public")
    attached = [_own_attachment(ctx, uuid.UUID(fid), user_id, k) for k, fid in files]
    sub = FormSubmission(tenant_id=f.tenant_id, form_id=f.id, form_version_id=v.id, idempotency_key=key, data=cleaned,
                         submitted_by=user_id, is_public=is_public, language=language)
    ctx.db.add(sub)
    ctx.db.flush()
    for sf in attached:  # bind each file to this submission so it cannot be reused elsewhere
        sf.owner_type, sf.owner_id = "form_submission", sub.id
    if f.action.get("type") == "start_workflow" and not is_public:
        from . import workflows as wf

        inst = wf.start(ctx.db, f.tenant_id, f.action["workflow_key"], cleaned, user_id)
        sub.domain_record_type, sub.domain_record_id = "workflow_instance", inst.id
    from .automation import dispatch_event

    dispatch_event(ctx.db, f.tenant_id, "form.submitted", str(sub.id), {"form_key": f.key, "purpose": f.purpose})
    return {"submission_id": str(sub.id), "status": sub.status, "form_version": v.version_no, "replayed": False}


FORM_UPLOAD = "form_attachment_upload"


def _own_attachment(ctx: Ctx, file_id: uuid.UUID, user_id, field: str) -> StoredFile:
    """A form file must be the respondent's own, unused, malware-scanned upload (SEC-16, object-level access)."""
    sf = ctx.db.scalar(select(StoredFile).where(StoredFile.id == file_id).with_for_update())
    if sf is None or sf.purpose != "form_attachment" or sf.owner_type != FORM_UPLOAD or sf.owner_id != user_id:
        raise Unprocessable("Attach a file you uploaded for this form", code="file_invalid", details={"field": field})
    require_clean(sf)
    return sf


@router.post("/studio/forms/uploads", status_code=201)
async def upload_form_file(file: UploadFile = File(...), ctx: Ctx = access("studio.forms", "studio.form.respond")):
    """Upload a file for a form answer (PDF/PNG/JPEG, 5 MB). It is scanned before it can be attached."""
    data = await file.read()
    sf = accept_upload(ctx.db, ctx.tenant_id, purpose="form_attachment", filename=file.filename,
                       content_type=file.content_type, data=data, owner_type=FORM_UPLOAD, owner_id=ctx.user_id)
    require_clean(sf)
    return {"file_id": str(sf.id), "scan_status": sf.scan_status}


class SubmitIn(BaseModel):
    data: dict
    language: Literal["en", "te", "hi"] = "en"


@router.post("/studio/forms/{form_key}/submissions", status_code=201)
def submit_form(form_key: str, body: SubmitIn, ctx: Ctx = access("studio.forms", "studio.form.respond")):
    key = idempotency.key_from(ctx)
    f = ctx.db.scalar(select(FormDefinition).where(FormDefinition.key == form_key))
    if f is None:
        raise NotFound("Form not found")
    return _submit(ctx, f, body.data, key, is_staff=_is_staff(ctx), user_id=ctx.user_id, is_public=False,
                   language=body.language)


PORTAL_PURPOSES = ("survey", "feedback", "complaint", "event", "general")


@router.get("/studio/my-forms")
def my_forms(ctx: Ctx = access("studio.forms", "studio.form.respond")):
    """Live surveys and feedback forms the caller can answer in the portal (staff-only fields removed), with whether
    the caller has already answered."""
    mine = set(ctx.db.scalars(select(FormSubmission.form_id).where(FormSubmission.submitted_by == ctx.user_id)))
    out = []
    for f in ctx.db.scalars(select(FormDefinition).where(FormDefinition.purpose.in_(PORTAL_PURPOSES)).order_by(FormDefinition.name)):
        v = _live_version(ctx.db, f.id)
        if v is None:
            continue
        out.append({"key": f.key, "name": f.name, "purpose": f.purpose, "version_no": v.version_no,
                    "schema": _public_form_schema(v.schema), "answered": f.id in mine})
    return out


@router.get("/studio/forms/{form_id}/summary")
def form_summary(form_id: uuid.UUID, ctx: Ctx = access("studio.forms", "studio.form.read")):
    """Survey results: response count and a tally per choice field (dropdown, multiselect, checkbox, consent)."""
    f = _form(ctx, form_id)
    v = _live_version(ctx.db, f.id)
    fields = [x for x in ((v.schema or {}).get("fields", []) if v else [])
              if x.get("type") in ("dropdown", "multiselect", "checkbox", "consent")]
    tallies: dict[str, dict[str, int]] = {x["key"]: {} for x in fields}
    n = 0
    for (data,) in ctx.db.execute(select(FormSubmission.data).where(FormSubmission.form_id == f.id)):
        n += 1
        for x in fields:
            val = (data or {}).get(x["key"])
            vals = val if isinstance(val, list) else [val]
            for one in vals:
                if one is None:
                    continue
                k = ("yes" if one else "no") if isinstance(one, bool) else str(one)
                tallies[x["key"]][k] = tallies[x["key"]].get(k, 0) + 1
    return {"responses": n, "fields": [{"key": x["key"], "label": (x.get("label") or {}).get("en", x["key"]),
                                        "counts": tallies[x["key"]]} for x in fields]}


@router.get("/studio/forms/{form_id}/submissions")
def list_submissions(form_id: uuid.UUID, ctx: Ctx = access("studio.forms", "studio.form.read")):
    _form(ctx, form_id)
    rows = ctx.db.execute(select(FormSubmission, FormVersion.version_no).join(FormVersion, FormVersion.id == FormSubmission.form_version_id)
                          .where(FormSubmission.form_id == form_id).order_by(FormSubmission.created_at.desc()).limit(500))
    return [{"id": str(s.id), "form_version": vn, "status": s.status, "data": s.data, "is_public": s.is_public,
             "at": s.created_at.isoformat()} for s, vn in rows]


def _public_tenant(ctx: Ctx, slug: str, feature: str) -> Tenant:
    t = ctx.db.scalar(select(Tenant).where(Tenant.slug == slug))
    if t is None or t.lifecycle in ("suspended", "cancelled", "archived"):
        raise NotFound("Not found")
    with as_tenant(ctx.db, t.id):
        eff = resolve(ctx.db, t.id).get(feature)
    if not (eff and eff.enabled):
        raise NotFound("Not found")
    return t


def _public_form_schema(schema: dict) -> dict:
    return {"fields": [{k: v for k, v in f.items() if k != "audience"} for f in schema["fields"] if f.get("audience") != "staff"]}


@router.get("/public/forms/{slug}/{form_key}")
def public_form(slug: str, form_key: str, ctx: Ctx = public("published public form definition")):
    t = _public_tenant(ctx, slug, "studio.forms")
    with as_tenant(ctx.db, t.id):
        f = ctx.db.scalar(select(FormDefinition).where(FormDefinition.key == form_key, FormDefinition.is_public.is_(True)))
        v = _live_version(ctx.db, f.id) if f else None
        if v is None:
            raise NotFound("Form not found")
        return {"institution": t.name, "form": f.name, "purpose": f.purpose, "version": v.version_no,
                "schema": _public_form_schema(v.schema)}


class PublicSubmitIn(BaseModel):
    data: dict
    captcha_token: str = Field(max_length=4096)
    language: Literal["en", "te", "hi"] = "en"


@router.post("/public/forms/{slug}/{form_key}/submissions", status_code=202)
def public_submit(slug: str, form_key: str, body: PublicSubmitIn,
                  ctx: Ctx = public("public form submission", rate=ratelimit.PUBLIC_FORM_IP)):
    key = ctx.request.headers.get("idempotency-key")
    if not key or len(key) > 200 or not key.isascii():
        raise Unprocessable("Idempotency-Key header is required", code="idempotency_key_required")
    if not verify_captcha(body.captcha_token, client_ip(ctx.request)):
        raise Unprocessable("Verification challenge failed, please retry", code="captcha_failed")
    t = _public_tenant(ctx, slug, "studio.forms")
    with as_tenant(ctx.db, t.id):
        f = ctx.db.scalar(select(FormDefinition).where(FormDefinition.key == form_key, FormDefinition.is_public.is_(True)))
        if f is None:
            raise NotFound("Form not found")
        out = _submit(ctx, f, body.data, f"public:{key}", is_staff=False, user_id=None, is_public=True, language=body.language)
        return {"status": "received", "reference": out["submission_id"][:8].upper(), "replayed": out["replayed"]}


# ============================ Custom Fields Studio ============================

ENTITIES = {"student", "guardian", "employee", "application", "asset"}
CF_TYPES = {"text", "numeric", "date", "dropdown", "multiselect", "checkbox", "email", "phone"}


class FieldIn(BaseModel):
    entity: str
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,59}$")
    label: dict
    field_type: str
    options: list = []
    required: bool = False
    validation: dict = {}
    sensitivity: Literal["normal", "restricted"] = "normal"
    searchable: bool = False


@router.get("/studio/fields")
def list_fields(entity: str | None = Query(default=None, max_length=30), ctx: Ctx = access("studio.fields", "studio.field.read")):
    stmt = select(CustomFieldDefinition).order_by(CustomFieldDefinition.entity, CustomFieldDefinition.key)
    if entity:
        stmt = stmt.where(CustomFieldDefinition.entity == entity)
    return [{"id": str(d.id), "entity": d.entity, "key": d.key, "label": d.label, "field_type": d.field_type,
             "options": d.options, "required": d.required, "sensitivity": d.sensitivity, "status": d.status,
             "version": d.version, "pending_change": d.pending_change} for d in ctx.db.scalars(stmt)]


@router.post("/studio/fields", status_code=201)
def create_field(body: FieldIn, ctx: Ctx = access("studio.fields", "studio.field.administer")):
    if body.entity not in ENTITIES or body.field_type not in CF_TYPES:
        raise Unprocessable("Entity or type not allowed", code="field_invalid")
    if not body.label.get("en"):
        raise Unprocessable("English label required", code="field_invalid")
    if body.key in {"admission_no", "first_name", "last_name", "status", "amount", "grade", "fee"}:
        raise Unprocessable("Authoritative domain fields cannot be custom fields", code="field_reserved")
    d = CustomFieldDefinition(tenant_id=ctx.tenant_id, entity=body.entity, key=body.key,
                              label={k: clean_plain(str(v))[:200] for k, v in body.label.items() if k in ("en", "te", "hi")},
                              field_type=body.field_type, options=body.options, required=body.required,
                              validation=body.validation, sensitivity=body.sensitivity, searchable=body.searchable,
                              created_by=ctx.user_id)
    ctx.db.add(d)
    ctx.db.flush()
    ctx.audit("custom_field.created", "custom_field_definition", d.id, after=body.model_dump())
    return {"id": str(d.id)}


@router.post("/studio/fields/{field_id}/deprecate")
def deprecate_field(field_id: uuid.UUID, ctx: Ctx = access("studio.fields", "studio.field.administer")):
    d = ctx.db.get(CustomFieldDefinition, field_id)
    if d is None:
        raise NotFound("Field not found")
    d.status, d.version = "deprecated", d.version + 1
    ctx.audit("custom_field.deprecated", "custom_field_definition", d.id)
    return {"status": "deprecated", "note": "Existing values are retained and remain readable"}


def _incompatible(ctx: Ctx, d: CustomFieldDefinition, new_type: str) -> int:
    from ..students.models import Student

    if d.entity != "student":
        return 0
    bad = 0
    for custom in ctx.db.scalars(select(Student.custom).where(Student.custom[d.key].isnot(None))):
        errs: list = []
        if (custom or {}).get(d.key) is not None:
            formlib.coerce(new_type, custom[d.key], {"options": d.options}, d.key, errs)
            bad += 1 if errs else 0
    return bad


class TypeChangeIn(BaseModel):
    new_type: str


@router.post("/studio/fields/{field_id}/type-change/preview")
def type_change_preview(field_id: uuid.UUID, body: TypeChangeIn, ctx: Ctx = access("studio.fields", "studio.field.administer")):
    d = ctx.db.get(CustomFieldDefinition, field_id)
    if d is None or body.new_type not in CF_TYPES:
        raise NotFound("Field not found")
    bad = _incompatible(ctx, d, body.new_type)
    d.pending_change = {"new_type": body.new_type, "requested_by": str(ctx.user_id), "incompatible_values": bad}
    ctx.audit("custom_field.type_change_requested", "custom_field_definition", d.id, after=d.pending_change)
    return {"incompatible_values": bad, "requires_approval": True}


@router.post("/studio/fields/{field_id}/type-change/approve")
def type_change_approve(field_id: uuid.UUID, ctx: Ctx = access("studio.fields", "studio.field.administer")):
    d = ctx.db.get(CustomFieldDefinition, field_id)
    if d is None or not d.pending_change:
        raise NotFound("No pending change")
    if d.pending_change["requested_by"] == str(ctx.user_id):
        raise Forbidden("A different administrator must approve", code="self_approval_forbidden")
    if d.pending_change["incompatible_values"]:
        raise Conflict("Existing values are incompatible; migrate them first", code="incompatible_values")
    before = d.field_type
    d.field_type, d.pending_change, d.version = d.pending_change["new_type"], None, d.version + 1
    ctx.audit("custom_field.type_changed", "custom_field_definition", d.id, before={"type": before}, after={"type": d.field_type})
    return {"field_type": d.field_type, "version": d.version}


def validate_custom_values(ctx: Ctx, entity: str, values: dict, existing: dict) -> dict:
    defs = {d.key: d for d in ctx.db.scalars(select(CustomFieldDefinition).where(CustomFieldDefinition.entity == entity))}
    errors: list = []
    out = dict(existing or {})
    for k, v in values.items():
        d = defs.get(k)
        if d is None or d.status != "active":
            errors.append({"field": k, "issue": "field_not_allowed", "message": "Unknown or deprecated custom field"})
            continue
        if d.sensitivity == "restricted" and not ctx.principal.has("students.sensitive.update"):
            errors.append({"field": k, "issue": "field_not_permitted", "message": "Restricted field"})
            continue
        if v is None:
            out.pop(k, None)
            continue
        out[k] = formlib.coerce(d.field_type, v, {"options": d.options, "validation": d.validation}, k, errors)
    for k, d in defs.items():
        if d.required and d.status == "active" and out.get(k) in (None, "", []):
            errors.append({"field": k, "issue": "required", "message": "Required custom field"})
    if errors:
        raise Unprocessable("Custom field validation failed", code="validation_failed", details=errors)
    return out


class CustomValuesIn(BaseModel):
    values: dict


@router.put("/studio/fields/values/student/{student_id}")
def set_student_custom(student_id: uuid.UUID, body: CustomValuesIn, ctx: Ctx = access("studio.fields", "students.student.update")):
    from ...core.scope import get_student

    s = get_student(ctx, student_id)
    before = dict(s.custom or {})
    s.custom = validate_custom_values(ctx, "student", body.values, before)
    s.version += 1
    ctx.audit("student.custom_fields_updated", "student", s.id, before=before, after=s.custom)
    return {"custom": s.custom, "version": s.version}


# ============================ Report Studio ============================

class ReportSpecIn(BaseModel):
    spec: dict


@router.get("/reports/catalog")
def report_catalog(ctx: Ctx = access("studio.reports", "studio.report.read")):
    return rep.catalog_for(ctx)


@router.post("/reports/run")
def report_run(body: ReportSpecIn, ctx: Ctx = access("studio.reports", "studio.report.run", rate=ratelimit.EXPENSIVE_TENANT)):
    ratelimit.check(ratelimit.EXPENSIVE_USER, str(ctx.user_id))
    return rep.run(ctx, body.spec)


@router.post("/reports/export")
def report_export(body: ReportSpecIn, ctx: Ctx = access("studio.reports", "studio.report.export", rate=ratelimit.EXPENSIVE_TENANT)):
    ratelimit.check(ratelimit.EXPENSIVE_USER, str(ctx.user_id))
    result = rep.run(ctx, body.spec)
    ctx.audit("report.exported", "report", body.spec.get("dataset"), after={"spec": body.spec, "rows": result["row_count"]})
    return Response(rep.to_csv(result), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="report.csv"', "Cache-Control": "no-store"})


class ReportDefIn(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,59}$")
    name: str = Field(max_length=200)
    spec: dict


def _user_names(ctx: Ctx, ids) -> dict:
    from ..identity.models import User

    ids = {i for i in ids if i}
    return {u.id: u.full_name for u in ctx.db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}


@router.get("/reports/definitions")
def report_definitions(ctx: Ctx = access("studio.reports", "studio.report.read")):
    defs = ctx.db.scalars(select(ReportDefinition).order_by(ReportDefinition.name)).all()
    labels = {d["key"]: d["label"] for d in rep.catalog_for(ctx)}
    names = _user_names(ctx, [r.created_by for r in defs])
    sched = dict(ctx.db.execute(select(ReportSchedule.report_id, func.count()).where(ReportSchedule.active.is_(True))
                                .group_by(ReportSchedule.report_id)).all())
    return [{"id": str(r.id), "key": r.key, "name": r.name, "dataset": r.dataset, "current_version": r.current_version,
             "dataset_label": labels.get(r.dataset), "can_run": r.dataset in labels, "author": names.get(r.created_by),
             "created_at": r.created_at.isoformat() if r.created_at else None, "schedules": int(sched.get(r.id, 0))}
            for r in defs]


@router.get("/reports/definitions/{report_id}")
def report_definition(report_id: uuid.UUID, ctx: Ctx = access("studio.reports", "studio.report.read")):
    """Saved report with its current spec, version history and schedules (recipients by name)."""
    r = ctx.db.get(ReportDefinition, report_id)
    if r is None:
        raise NotFound("Report not found")
    versions = ctx.db.scalars(select(ReportVersion).where(ReportVersion.report_id == r.id)
                              .order_by(ReportVersion.version_no.desc())).all()
    schedules = ctx.db.scalars(select(ReportSchedule).where(ReportSchedule.report_id == r.id)
                               .order_by(ReportSchedule.created_at)).all()
    ids = [v.created_by for v in versions] + [uuid.UUID(u) for s in schedules for u in s.recipient_user_ids]
    names = _user_names(ctx, ids)
    return {"id": str(r.id), "key": r.key, "name": r.name, "dataset": r.dataset, "current_version": r.current_version,
            "spec": next((v.spec for v in versions if v.version_no == r.current_version), None),
            "versions": [{"version_no": v.version_no, "author": names.get(v.created_by),
                          "created_at": v.created_at.isoformat() if v.created_at else None} for v in versions],
            "schedules": [{"id": str(s.id), "frequency": s.frequency, "active": s.active,
                           "recipients": [names.get(uuid.UUID(u)) or "Former member" for u in s.recipient_user_ids],
                           "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None} for s in schedules]}


@router.get("/reports/recipients")
def report_recipients(ctx: Ctx = access("studio.reports", "studio.report.author")):
    """Active members who may receive a scheduled export (export permission is re-checked at each run)."""
    from ..identity.models import User

    rows = ctx.db.execute(select(User.id, User.full_name, Membership.roles).join(Membership, Membership.user_id == User.id)
                          .where(Membership.status == "active").order_by(User.full_name)).all()
    return [{"id": str(uid), "name": n, "can_export": "studio.report.export" in permissions_for(list(roles or []))}
            for uid, n, roles in rows]


@router.get("/reports/exports/mine")
def my_exports(ctx: Ctx = access("studio.reports", "studio.report.read")):
    rows = ctx.db.execute(select(ReportExport, ReportDefinition.name).join(
        ReportDefinition, ReportDefinition.id == ReportExport.report_id, isouter=True)
        .where(ReportExport.recipient_user_id == ctx.user_id).order_by(ReportExport.created_at.desc()).limit(50)).all()
    now = datetime.now(UTC)
    out = []
    for e, name in rows:
        exp = e.expires_at.replace(tzinfo=e.expires_at.tzinfo or UTC)
        out.append({"id": str(e.id), "report": name, "status": e.status, "rows": e.row_count,
                    "created_at": e.created_at.isoformat() if e.created_at else None, "expires_at": exp.isoformat(),
                    "available": e.status == "ready" and not e.revoked_at and exp > now})
    return out


@router.post("/reports/definitions", status_code=201)
def create_report(body: ReportDefIn, ctx: Ctx = access("studio.reports", "studio.report.author")):
    rep.build(ctx, body.spec)  # validate against catalog and author's own permissions
    r = ReportDefinition(tenant_id=ctx.tenant_id, key=body.key, name=clean_plain(body.name), dataset=body.spec["dataset"],
                         created_by=ctx.user_id)
    ctx.db.add(r)
    ctx.db.flush()
    ctx.db.add(ReportVersion(tenant_id=ctx.tenant_id, report_id=r.id, version_no=1, spec=body.spec, created_by=ctx.user_id))
    ctx.audit("report.created", "report_definition", r.id, after=body.model_dump())
    return {"id": str(r.id), "version": 1}


@router.post("/reports/definitions/{report_id}/versions", status_code=201)
def new_report_version(report_id: uuid.UUID, body: ReportSpecIn, ctx: Ctx = access("studio.reports", "studio.report.author")):
    r = ctx.db.get(ReportDefinition, report_id, with_for_update=True)
    if r is None:
        raise NotFound("Report not found")
    rep.build(ctx, body.spec)
    r.current_version += 1
    ctx.db.add(ReportVersion(tenant_id=ctx.tenant_id, report_id=r.id, version_no=r.current_version, spec=body.spec,
                             created_by=ctx.user_id))
    ctx.audit("report.versioned", "report_definition", r.id, after={"version": r.current_version})
    return {"version": r.current_version}


class ScheduleIn(BaseModel):
    frequency: Literal["daily", "weekly", "monthly"]
    recipient_user_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)


@router.post("/reports/definitions/{report_id}/schedules", status_code=201)
def schedule_report(report_id: uuid.UUID, body: ScheduleIn, ctx: Ctx = access("studio.reports", "studio.report.author")):
    ctx.require_feature(SCHEDULE_FEATURE)
    if ctx.db.get(ReportDefinition, report_id) is None:
        raise NotFound("Report not found")
    s = ReportSchedule(tenant_id=ctx.tenant_id, report_id=report_id, frequency=body.frequency,
                       recipient_user_ids=[str(u) for u in body.recipient_user_ids], created_by=ctx.user_id)
    ctx.db.add(s)
    ctx.db.flush()
    ctx.audit("report.scheduled", "report_schedule", s.id, after=body.model_dump(mode="json"))
    return {"id": str(s.id)}


SCHEDULE_FEATURE = "export.scheduled"
FREQUENCY_DAYS = {"daily": 1, "weekly": 7, "monthly": 30}


def _ctx_as(ctx: Ctx, user_id: uuid.UUID) -> Ctx | None:
    """Re-evaluate permissions for a recipient at run time (permission changes respected)."""
    m = ctx.db.scalar(select(Membership).where(Membership.user_id == user_id, Membership.status == "active"))
    if m is None:
        return None
    p = replace(ctx.principal, user_id=user_id, roles=list(m.roles or []), permissions=permissions_for(list(m.roles or [])),
                campus_ids=[uuid.UUID(str(c)) for c in (m.campus_ids or [])])
    return Ctx(principal=p, db=ctx.db, request_id=ctx.request_id, ip=ctx.ip, request=ctx.request)


@router.post("/reports/schedules/{schedule_id}/run")
def run_schedule(schedule_id: uuid.UUID, ctx: Ctx = access("studio.reports", "studio.report.author")):
    ctx.require_feature(SCHEDULE_FEATURE)
    s = ctx.db.get(ReportSchedule, schedule_id)
    if s is None or not s.active:
        raise NotFound("Schedule not found")
    return {"exports": execute_schedule(ctx, s)}


def execute_schedule(ctx: Ctx, s: ReportSchedule) -> list[dict]:
    """One run of a schedule. Each recipient's permissions and the dataset's feature are re-checked now, so a
    permission removed or a feature switched off since scheduling gives that recipient a 'denied' export."""
    r = ctx.db.get(ReportDefinition, s.report_id)
    spec = ctx.db.scalar(select(ReportVersion.spec).where(ReportVersion.report_id == r.id, ReportVersion.version_no == r.current_version))
    out = []
    for uid in s.recipient_user_ids:
        rctx = _ctx_as(ctx, uuid.UUID(uid))
        status, rows, file_id = "denied", 0, None
        if rctx is not None and rctx.principal.has("studio.report.export"):
            try:
                result = rep.run(rctx, spec)
                from ...core.uploads import accept_upload

                f = accept_upload(ctx.db, ctx.tenant_id, purpose="import", filename=f"{r.key}.csv", content_type="text/csv",
                                  data=rep.to_csv(result) or b"\n", owner_type="report_export")
                status, rows, file_id = "ready", result["row_count"], f.id
            except (Forbidden, Unprocessable):
                status = "denied"
        e = ReportExport(tenant_id=ctx.tenant_id, report_id=r.id, schedule_id=s.id, recipient_user_id=uuid.UUID(uid),
                         file_id=file_id, status=status, row_count=rows, expires_at=datetime.now(UTC) + timedelta(days=2),
                         filter_snapshot=spec)
        ctx.db.add(e)
        ctx.db.flush()
        out.append({"export_id": str(e.id), "recipient": uid, "status": status, "rows": rows})
    s.last_run_at = datetime.now(UTC)
    ctx.audit("report.schedule_run", "report_schedule", s.id, after={"results": out})
    return out


def run_due_schedules(db, tenant_id: uuid.UUID, *, now: datetime | None = None) -> int:
    """Scheduler entry point (V4-22.01.06): run schedules whose period has passed, as their author. If the author
    can no longer author reports, the schedule is paused and audited instead of running with stale rights."""
    from ...core.access import Principal
    from ...core.audit import record

    now = now or datetime.now(UTC)
    eff = resolve(db, tenant_id, use_cache=False)
    if not all(eff.get(k) and eff[k].enabled for k in ("studio.reports", SCHEDULE_FEATURE)):
        return 0
    n = 0
    for s in db.scalars(select(ReportSchedule).where(ReportSchedule.active.is_(True)).with_for_update(skip_locked=True)):
        if s.last_run_at and s.last_run_at.replace(tzinfo=s.last_run_at.tzinfo or UTC) > now - timedelta(days=FREQUENCY_DAYS[s.frequency]):
            continue
        m = db.scalar(select(Membership).where(Membership.user_id == s.created_by, Membership.status == "active")) if s.created_by else None
        perms = permissions_for(list(m.roles or [])) if m else frozenset()
        if "studio.report.author" not in perms:
            s.active = False
            record(db, action="report.schedule_paused", target_type="report_schedule", target_id=s.id, actor_label="scheduler",
                   reason="Author can no longer author reports", tenant_id=tenant_id)
            continue
        p = Principal(user_id=s.created_by, email="scheduler", name="Report scheduler", session_id=uuid.uuid4(), is_platform=False,
                      platform_roles=[], mfa_verified=True, mfa_enabled=True, tenant_id=tenant_id, membership_id=m.id,
                      roles=list(m.roles or []), campus_ids=[uuid.UUID(str(c)) for c in (m.campus_ids or [])], permissions=perms)
        execute_schedule(Ctx(principal=p, db=db, request_id=f"schedule-{s.id}", ip=None, request=None), s)
        n += 1
    return n


@router.get("/reports/exports/{export_id}/link")
def export_link(export_id: uuid.UUID, ctx: Ctx = access("studio.reports", "studio.report.read")):
    from ...core.models import StoredFile

    e = ctx.db.get(ReportExport, export_id)
    if e is None or e.recipient_user_id != ctx.user_id or e.status != "ready":
        raise NotFound("Export not found")
    if e.revoked_at or e.expires_at.replace(tzinfo=e.expires_at.tzinfo or UTC) < datetime.now(UTC):
        raise NotFound("Link revoked or expired", code="link_expired")
    if not ctx.principal.has("studio.report.export"):
        raise Forbidden("Export permission was removed", code="permission_denied")
    f = ctx.db.get(StoredFile, e.file_id)
    from ...config import get_settings

    url = storage().signed_url(f.object_key, get_settings().download_link_ttl_seconds, f.display_name, f.content_type)
    ctx.audit("report.export_downloaded", "report_export", e.id)
    return {"url": url, "expires_in": get_settings().download_link_ttl_seconds}


@router.post("/reports/exports/{export_id}/revoke")
def revoke_export(export_id: uuid.UUID, ctx: Ctx = access("studio.reports", "studio.report.author")):
    e = ctx.db.get(ReportExport, export_id)
    if e is None:
        raise NotFound("Export not found")
    e.revoked_at = datetime.now(UTC)
    ctx.audit("report.export_revoked", "report_export", e.id)
    return {"revoked": True}


# ============================ Dashboard Studio ============================

@router.get("/dashboards/metrics")
def metrics_catalog(ctx: Ctx = access("studio.dashboard", "studio.dashboard.read")):
    return [{"key": m.key, "label": m.label, "definition": m.definition} for m in rep.METRICS.values()
            if ctx.principal.has(m.permission)]


class LayoutIn(BaseModel):
    role: str = Field(max_length=40)
    widgets: list[dict] = Field(min_length=1, max_length=24)


@router.post("/dashboards/layouts", status_code=201)
def create_layout(body: LayoutIn, ctx: Ctx = access("studio.dashboard", "studio.dashboard.author")):
    for w in body.widgets:
        if w.get("metric") not in rep.METRICS or w.get("kind", "kpi") not in ("kpi", "bar", "line", "table"):
            raise Unprocessable("Widget must use an approved metric", code="metric_not_allowed")
    n = (ctx.db.scalar(select(func.max(DashboardLayout.version_no)).where(DashboardLayout.role == body.role)) or 0) + 1
    ctx.db.add(DashboardLayout(tenant_id=ctx.tenant_id, role=body.role, version_no=n,
                               widgets=[{"metric": w["metric"], "kind": w.get("kind", "kpi"), "position": i}
                                        for i, w in enumerate(body.widgets)], created_by=ctx.user_id))
    return {"version_no": n, "status": "draft"}


@router.post("/dashboards/layouts/{role}/{n}/publish")
def publish_layout(role: str, n: int, ctx: Ctx = access("studio.dashboard", "studio.dashboard.publish")):
    lay = ctx.db.scalar(select(DashboardLayout).where(DashboardLayout.role == role, DashboardLayout.version_no == n))
    if lay is None:
        raise NotFound("Layout not found")
    for other in ctx.db.scalars(select(DashboardLayout).where(DashboardLayout.role == role, DashboardLayout.status == "published")):
        other.status = "retired"
    lay.status = "published"
    ctx.audit("dashboard.published", "dashboard_layout", f"{role}:{n}")
    return {"status": "published"}


DEFAULT_WIDGETS = ["active_students", "active_sections", "my_pending_approvals", "unverified_guardian_links"]


@router.get("/dashboards/mine")
def my_dashboard(ctx: Ctx = access("studio.dashboard", "studio.dashboard.read")):
    widgets = None
    for role in ctx.principal.roles:
        lay = ctx.db.scalar(select(DashboardLayout).where(DashboardLayout.role == role, DashboardLayout.status == "published"))
        if lay:
            widgets = lay.widgets
            break
    widgets = widgets or [{"metric": k, "kind": "kpi", "position": i} for i, k in enumerate(DEFAULT_WIDGETS)]
    now = datetime.now(UTC).isoformat()
    out = []
    for w in widgets:
        m = rep.METRICS.get(w["metric"])
        if m is None or not ctx.principal.has(m.permission):
            continue
        eff = ctx.feature(m.feature)
        if not (eff and eff.enabled):
            continue
        out.append({**w, "label": m.label, "definition": m.definition, "value": m.compute(ctx), "as_of": now,
                    "source": "live authorised records"})
    return {"widgets": out}


# ============================ Website Studio ============================

BLOCK_TYPES = {"hero", "rich_text", "list", "courses", "contact", "notice", "image"}


def _clean_href(v: str | None) -> str | None:
    if not v:
        return None
    if v.startswith("/") and not v.startswith("//") or v.startswith("https://"):
        return v[:300]
    raise Unprocessable("Links must be relative or https", code="block_invalid")


def clean_blocks(ctx: Ctx, blocks: list) -> list:
    out = []
    if not isinstance(blocks, list) or len(blocks) > 40:
        raise Unprocessable("Up to 40 blocks", code="block_invalid")
    for b in blocks:
        t = b.get("type") if isinstance(b, dict) else None
        if t not in BLOCK_TYPES:
            raise Unprocessable("Block type not allowed", code="block_invalid")
        s = lambda k, n=300, b=b: clean_plain(str(b.get(k) or ""))[:n]  # noqa: E731
        if t == "hero":
            out.append({"type": t, "title": s("title", 160), "subtitle": s("subtitle"), "cta_label": s("cta_label", 40),
                        "cta_href": _clean_href(b.get("cta_href"))})
        elif t == "rich_text":
            out.append({"type": t, "html": clean_rich(str(b.get("html") or ""))[:20000]})
        elif t == "list":
            out.append({"type": t, "title": s("title"), "items": [clean_plain(str(i))[:300] for i in (b.get("items") or [])[:50]]})
        elif t == "courses":
            out.append({"type": t, "items": [{"name": clean_plain(str(i.get("name", "")))[:200],
                                              "description": clean_plain(str(i.get("description", "")))[:500]}
                                             for i in (b.get("items") or [])[:50] if isinstance(i, dict)]})
        elif t == "contact":
            out.append({"type": t, "address": s("address", 500), "phone": s("phone", 32), "email": s("email", 254)})
        elif t == "notice":
            out.append({"type": t, "title": s("title"), "body": s("body", 2000)})
        elif t == "image":
            from ...core.models import StoredFile

            try:
                fid = uuid.UUID(str(b.get("file_id")))
            except ValueError as exc:
                raise Unprocessable("Image needs an uploaded file", code="block_invalid") from exc
            f = ctx.db.get(StoredFile, fid)
            if f is None or f.purpose != "image" or f.scan_status != "clean" or f.owner_type != "website":
                raise Unprocessable("Only approved website images may be published", code="image_not_approved")
            if not b.get("alt"):
                raise Unprocessable("Images need alt text", code="block_invalid")
            out.append({"type": t, "file_id": str(fid), "alt": s("alt", 200)})
    return out


class PageIn(BaseModel):
    path: str = Field(pattern=r"^/[a-z0-9/-]{0,119}$")
    title: str = Field(min_length=1, max_length=200)
    seo_description: str | None = Field(default=None, max_length=300)
    blocks: list
    nav_order: int = Field(default=0, ge=0, le=100)


@router.get("/studio/website/pages")
def site_pages(ctx: Ctx = access("studio.website", "studio.website.read")):
    return [{"id": str(p.id), "path": p.path, "title": p.title, "seo_description": p.seo_description, "blocks": p.blocks,
             "nav_order": p.nav_order} for p in ctx.db.scalars(select(SitePage).order_by(SitePage.nav_order, SitePage.path))]


@router.put("/studio/website/pages")
def upsert_page(body: PageIn, ctx: Ctx = access("studio.website", "studio.website.author")):
    blocks = clean_blocks(ctx, body.blocks)
    p = ctx.db.scalar(select(SitePage).where(SitePage.path == body.path))
    if p is None:
        p = SitePage(tenant_id=ctx.tenant_id, path=body.path, title="", created_by=ctx.user_id)
        ctx.db.add(p)
    p.title, p.seo_description, p.blocks, p.nav_order = clean_plain(body.title), body.seo_description, blocks, body.nav_order
    ctx.db.flush()
    ctx.audit("website.page_saved", "site_page", p.id, after={"path": body.path})
    return {"id": str(p.id), "status": "draft"}


class PublishIn(BaseModel):
    note: str | None = Field(default=None, max_length=300)


def snapshot_site(db, tenant) -> dict:
    pages = [{"path": p.path, "title": p.title, "seo_description": p.seo_description, "blocks": p.blocks, "nav_order": p.nav_order}
             for p in db.scalars(select(SitePage).order_by(SitePage.nav_order, SitePage.path))]
    return {"institution": tenant.name, "pages": pages}


@router.post("/studio/website/publish")
def publish_site(body: PublishIn, ctx: Ctx = access("studio.website", "studio.website.publish")):
    t = ctx.db.get(Tenant, ctx.tenant_id)
    snap = snapshot_site(ctx.db, t)
    if not snap["pages"]:
        raise Conflict("Nothing to publish", code="no_pages")
    for v in ctx.db.scalars(select(SiteVersion).where(SiteVersion.is_live.is_(True))):
        v.is_live = False
    ctx.db.flush()
    n = (ctx.db.scalar(select(func.max(SiteVersion.version_no))) or 0) + 1
    ctx.db.add(SiteVersion(tenant_id=ctx.tenant_id, version_no=n, snapshot=snap, is_live=True, published_by=ctx.user_id,
                           note=body.note))
    ctx.audit("website.published", "site_version", n, after={"pages": len(snap["pages"])})
    return {"version_no": n}


class RollbackIn(BaseModel):
    version_no: int


@router.post("/studio/website/rollback")
def rollback_site(body: RollbackIn, ctx: Ctx = access("studio.website", "studio.website.publish")):
    target = ctx.db.scalar(select(SiteVersion).where(SiteVersion.version_no == body.version_no))
    if target is None:
        raise NotFound("Version not found")
    for v in ctx.db.scalars(select(SiteVersion).where(SiteVersion.is_live.is_(True))):
        v.is_live = False
    ctx.db.flush()
    target.is_live = True
    ctx.audit("website.rolled_back", "site_version", body.version_no)
    return {"live_version": body.version_no}


@router.get("/studio/website/versions")
def site_versions(ctx: Ctx = access("studio.website", "studio.website.read")):
    return [{"version_no": v.version_no, "is_live": v.is_live, "note": v.note, "at": v.created_at.isoformat()}
            for v in ctx.db.scalars(select(SiteVersion).order_by(SiteVersion.version_no.desc()))]


@router.get("/public/sites/{slug}")
def public_site(slug: str, ctx: Ctx = public("published institution website")):
    t = _public_tenant(ctx, slug, "studio.website")
    with as_tenant(ctx.db, t.id):
        v = ctx.db.scalar(select(SiteVersion).where(SiteVersion.is_live.is_(True)))
        if v is None:
            raise NotFound("Site not published")
        return {"slug": t.slug, "edition": t.edition, "version": v.version_no, **v.snapshot,
                "published_at": v.created_at.isoformat()}
