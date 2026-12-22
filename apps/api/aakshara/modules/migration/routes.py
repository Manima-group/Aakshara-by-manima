"""Migration Centre APIs (V4-24, Appendix A pp31-33).

project -> files (core.uploads 'import') -> mapping version -> dry run (202 + job) -> approval by a different
person -> bounded, resumable execution (202 + job) -> reconciliation -> cutover. Rollback is preview-only.
"""
from __future__ import annotations

import csv
import hashlib
import io
import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.models import Job
from ...core.text import clean_plain, csv_safe
from ...core.uploads import accept_upload
from . import engine
from .models import (
    ImportBatch,
    MappingVersion,
    MigrationFile,
    MigrationProject,
    ReconciliationReport,
    StagingRow,
    ValidationIssue,
)

router = APIRouter(prefix="/api/v1/migration", tags=["migration"])
F = "migration.core"
MAX_UPLOAD = 25 * 1024 * 1024
STAGEABLE = ("draft", "staged", "dry_run_done", "approved")
DELTA_FROM = ("executed", "reconciled")


def _project(ctx: Ctx, project_id: uuid.UUID, lock: bool = False) -> MigrationProject:
    p = ctx.db.get(MigrationProject, project_id, with_for_update=lock)
    if p is None:
        raise NotFound("Migration project not found")
    return p


def _out(p: MigrationProject) -> dict:
    return {"id": str(p.id), "name": p.name, "source_system": p.source_system, "status": p.status,
            "requested_by": str(p.requested_by) if p.requested_by else None,
            "approved_by": str(p.approved_by) if p.approved_by else None,
            "approved_mapping_version": p.approved_mapping_version, "checkpoint": p.checkpoint or {},
            "inventory": p.inventory or {}, "quality_score": p.quality_score,
            "cutover_at": p.cutover_at.isoformat() if p.cutover_at else None}


class ProjectIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    source_system: Literal["legacy_school_erp_csv", "college_sheet"]


@router.get("/presets")
def presets(ctx: Ctx = access(F, "migration.project.read")):
    return [{"key": k, "label": v.get("label", k), "rules": v["rules"], "lookups": v["lookups"]} for k, v in engine.PRESETS.items()]


def _named(ctx: Ctx, rows: list[MigrationProject]) -> list[dict]:
    from ..identity.models import User

    ids = {u for p in rows for u in (p.requested_by, p.approved_by) if u}
    names = {u.id: u.full_name for u in ctx.db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    return [{**_out(p), "requester": names.get(p.requested_by), "approver": names.get(p.approved_by),
             "requested_by_me": p.requested_by == ctx.user_id,
             "created_at": p.created_at.isoformat() if p.created_at else None} for p in rows]


@router.get("/projects")
def list_projects(ctx: Ctx = access(F, "migration.project.read")):
    return _named(ctx, list(ctx.db.scalars(select(MigrationProject).order_by(MigrationProject.created_at.desc()).limit(200))))


@router.post("/projects", status_code=201)
def create_project(body: ProjectIn, ctx: Ctx = access(F, "migration.project.administer")):
    p = MigrationProject(tenant_id=ctx.tenant_id, name=clean_plain(body.name), source_system=body.source_system,
                         status="draft", requested_by=ctx.user_id, checkpoint={}, inventory={})
    ctx.db.add(p)
    ctx.db.flush()
    preset = engine.PRESETS[body.source_system]
    ctx.db.add(MappingVersion(tenant_id=ctx.tenant_id, project_id=p.id, version_no=1, rules=preset["rules"],
                              lookups=preset["lookups"]))
    ctx.audit("migration.project.create", "migration_project", p.id, after={"source_system": p.source_system})
    return _out(p)


@router.get("/projects/{project_id}")
def get_project(project_id: uuid.UUID, ctx: Ctx = access(F, "migration.project.read")):
    p = _project(ctx, project_id)
    out = _named(ctx, [p])[0]
    mv = engine._mapping(ctx.db, p)
    out["mapping"] = {"version_no": mv.version_no, "rules": mv.rules, "lookups": mv.lookups} if mv else None
    out["jobs"] = [{"id": str(j.id), "kind": j.kind.removeprefix("migration."), "status": j.status, "progress": j.progress,
                    "total": j.total, "result": j.result, "error": j.error_summary,
                    "at": j.created_at.isoformat() if j.created_at else None}
                   for j in ctx.db.scalars(select(Job).where(Job.kind.like("migration.%"),
                                                             Job.params["project_id"].as_string() == str(p.id))
                                           .order_by(Job.created_at.desc()).limit(10))]
    rep = ctx.db.scalar(select(ReconciliationReport).where(ReconciliationReport.project_id == p.id)
                        .order_by(ReconciliationReport.created_at.desc()))
    out["reconciliation"] = {"status": rep.status, **rep.data} if rep else None
    out["issue_counts"] = dict(ctx.db.execute(select(ValidationIssue.severity, func.count()).where(
        ValidationIssue.project_id == p.id).group_by(ValidationIssue.severity)).all())
    out["files"] = [{"id": str(f.id), "name": f.display_name, "rows": f.rows, "batch_label": f.batch_label}
                    for f in ctx.db.scalars(select(MigrationFile).where(MigrationFile.project_id == p.id))]
    out["batches"] = [{"batch_no": b.batch_no, "rows": b.rows, "first_row_no": b.first_row_no, "last_row_no": b.last_row_no,
                       "run_label": b.run_label} for b in ctx.db.scalars(
        select(ImportBatch).where(ImportBatch.project_id == p.id).order_by(ImportBatch.batch_no))]
    return out


@router.post("/projects/{project_id}/files", status_code=201)
def upload_file(project_id: uuid.UUID, file: UploadFile = File(...), batch_label: str = Form("initial", max_length=30),
                ctx: Ctx = access(F, "migration.project.administer")):
    p = _project(ctx, project_id, lock=True)
    if p.status in DELTA_FROM:
        ctx.require_feature("migration.delta")  # delta import after the initial load
        batch_label = batch_label if batch_label.startswith("delta") else "delta"
    elif p.status not in STAGEABLE:
        raise Conflict(f"Files cannot be added while the project is {p.status}", code="migration_state")
    data = file.file.read(MAX_UPLOAD + 1)
    ctype = (file.content_type or "").split(";")[0].strip().lower()
    sf = accept_upload(ctx.db, ctx.tenant_id, purpose="import", filename=file.filename, content_type=ctype, data=data,
                       owner_type="migration_project", owner_id=p.id)
    if sf.scan_status != "clean":
        raise Unprocessable("File failed the malware scan", code="upload_infected")
    parts = engine.parse_upload(sf.display_name, ctype, data)
    fp = hashlib.sha256(data).hexdigest()
    total = 0
    for name, rows in parts:
        mf = MigrationFile(tenant_id=ctx.tenant_id, project_id=p.id, file_id=sf.id, display_name=clean_plain(name)[:200],
                           rows=len(rows), fingerprint=fp, batch_label=clean_plain(batch_label)[:30])
        ctx.db.add(mf)
        ctx.db.flush()
        total += engine.stage_rows(ctx.db, p, mf, rows)
    p.status = "staged"
    p.approved_by = p.approved_mapping_version = None
    ctx.audit("migration.file.upload", "migration_project", p.id, after={"rows": total, "files": len(parts)})
    return {"project_id": str(p.id), "files": [n for n, _ in parts], "rows_staged": total, "status": p.status}


class MappingIn(BaseModel):
    rules: dict
    lookups: dict = {}


@router.post("/projects/{project_id}/mappings", status_code=201)
def new_mapping(project_id: uuid.UUID, body: MappingIn, ctx: Ctx = access(F, "migration.project.administer")):
    p = _project(ctx, project_id, lock=True)
    if p.status not in STAGEABLE + DELTA_FROM:
        raise Conflict(f"Mapping cannot change while the project is {p.status}", code="migration_state")
    engine.validate_mapping(body.rules, body.lookups)
    n = (ctx.db.scalar(select(func.max(MappingVersion.version_no)).where(MappingVersion.project_id == p.id)) or 0) + 1
    ctx.db.add(MappingVersion(tenant_id=ctx.tenant_id, project_id=p.id, version_no=n, rules=body.rules,
                              lookups=body.lookups))
    p.approved_by = p.approved_mapping_version = None
    if p.status in ("dry_run_done", "approved"):
        p.status = "staged"
    ctx.audit("migration.mapping.version", "migration_project", p.id, after={"version_no": n})
    return {"version_no": n}


@router.post("/projects/{project_id}/dry-run", status_code=202)
def start_dry_run(project_id: uuid.UUID, ctx: Ctx = access(F, "migration.project.administer")):
    p = _project(ctx, project_id, lock=True)
    if p.status not in ("staged", "dry_run_done", "approved") + DELTA_FROM:
        raise Conflict("Upload files before running a dry run", code="migration_state")
    job = engine.new_job(ctx.db, ctx.tenant_id, "migration.dry_run", {"project_id": str(p.id)}, ctx.user_id)
    ctx.audit("migration.dry_run.request", "migration_project", p.id)
    return {"job_id": str(job.id), "status": job.status}


@router.get("/jobs/{job_id}")
def job_status(job_id: uuid.UUID, ctx: Ctx = access(F, "migration.project.read")):
    j = ctx.db.get(Job, job_id)
    if j is None or not j.kind.startswith("migration."):
        raise NotFound("Job not found")
    return {"id": str(j.id), "kind": j.kind, "status": j.status, "progress": j.progress, "total": j.total,
            "result": j.result, "error": j.error_summary}


@router.get("/projects/{project_id}/issues")
def issues(project_id: uuid.UUID, ctx: Ctx = access(F, "migration.project.read")):
    _project(ctx, project_id)
    return [{"row": i.row_no, "field": i.field, "severity": i.severity, "message": i.message}
            for i in ctx.db.scalars(select(ValidationIssue).where(ValidationIssue.project_id == project_id)
                                    .order_by(ValidationIssue.row_no).limit(5000))]


@router.get("/projects/{project_id}/error-report")
def error_report(project_id: uuid.UUID, ctx: Ctx = access(F, "migration.project.read")):
    p = _project(ctx, project_id)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["file_line", "source_id", "field", "severity", "message"])
    q = (select(ValidationIssue, StagingRow.source_id).join(StagingRow, StagingRow.id == ValidationIssue.staging_row_id, isouter=True)
         .where(ValidationIssue.project_id == p.id).order_by(ValidationIssue.row_no))
    for i, sid in ctx.db.execute(q):
        w.writerow([csv_safe(i.row_no), csv_safe(sid), csv_safe(i.field), csv_safe(i.severity), csv_safe(i.message)])
    ctx.audit("migration.error_report.download", "migration_project", p.id)
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="migration-{str(p.id)[:8]}-errors.csv"'})


class ApproveIn(BaseModel):
    note: str = Field(default="", max_length=1000)


@router.post("/projects/{project_id}/approve")
def approve(project_id: uuid.UUID, body: ApproveIn, ctx: Ctx = access(F, "migration.project.approve")):
    p = _project(ctx, project_id, lock=True)
    if p.status != "dry_run_done":
        raise Conflict("A completed dry run is required before approval", code="migration_state")
    if p.requested_by == ctx.user_id:
        raise Forbidden("Approval must come from a different person", code="maker_checker")
    mv = engine._mapping(ctx.db, p)
    p.status, p.approved_by, p.approved_mapping_version = "approved", ctx.user_id, mv.version_no
    ctx.audit("migration.project.approve", "migration_project", p.id, reason=clean_plain(body.note) or None,
              after={"mapping_version": mv.version_no, "quality_score": p.quality_score})
    return _out(p)


class ExecuteIn(BaseModel):
    batch_size: int = Field(default=engine.DEFAULT_BATCH, ge=1, le=engine.MAX_BATCH)
    max_batches: int | None = Field(default=None, ge=1, le=100000)


@router.post("/projects/{project_id}/execute", status_code=202)
def execute(project_id: uuid.UUID, body: ExecuteIn, ctx: Ctx = access(F, "migration.project.execute")):
    p = _project(ctx, project_id, lock=True)
    if p.status not in ("approved", "executing"):
        raise Conflict("Project must be approved before execution", code="migration_state")
    if p.approved_by is None or engine._mapping(ctx.db, p).version_no != p.approved_mapping_version:
        raise Conflict("The mapping changed after approval; approve again", code="approval_stale")
    running = ctx.db.scalar(select(Job.id).where(Job.kind == "migration.execute", Job.status.in_(["queued", "running"]),
                                                 Job.params["project_id"].as_string() == str(p.id)))
    if running:
        raise Conflict("An execution job is already running", code="migration_busy")
    p.cancel_requested = False
    job = engine.new_job(ctx.db, ctx.tenant_id, "migration.execute",
                         {"project_id": str(p.id), "batch_size": body.batch_size, "max_batches": body.max_batches}, ctx.user_id)
    ctx.audit("migration.execute.request", "migration_project", p.id, after=body.model_dump())
    return {"job_id": str(job.id), "status": job.status, "resume_from": (p.checkpoint or {}).get("last_row_no", 0)}


@router.post("/projects/{project_id}/cancel")
def cancel(project_id: uuid.UUID, ctx: Ctx = access(F, "migration.project.execute")):
    p = _project(ctx, project_id, lock=True)
    if p.status == "executing":
        p.cancel_requested = True  # honoured at the next committed batch boundary
    elif p.status in STAGEABLE:
        p.status = "cancelled"
    else:
        raise Conflict(f"Project cannot be cancelled while {p.status}", code="migration_state")
    ctx.audit("migration.project.cancel", "migration_project", p.id)
    return _out(p)


@router.post("/projects/{project_id}/reconcile")
def reconcile(project_id: uuid.UUID, ctx: Ctx = access(F, "migration.project.execute")):
    p = _project(ctx, project_id, lock=True)
    if p.status not in ("executed", "reconciled"):
        raise Conflict("Execute the import before reconciliation", code="migration_state")
    data = engine.reconcile(ctx.db, p)
    rep = ReconciliationReport(tenant_id=ctx.tenant_id, project_id=p.id, status="balanced" if data["balanced"] else "variance",
                               data=data)
    ctx.db.add(rep)
    if data["balanced"]:
        p.status = "reconciled"
    ctx.audit("migration.project.reconcile", "migration_project", p.id, after={"status": rep.status})
    return {"status": rep.status, **data}


class CutoverIn(BaseModel):
    confirm: Literal["CUTOVER"]
    note: str = Field(default="", max_length=1000)


@router.post("/projects/{project_id}/cutover")
def cutover(project_id: uuid.UUID, body: CutoverIn, ctx: Ctx = access(F, "migration.project.approve")):
    p = _project(ctx, project_id, lock=True)
    if p.status != "reconciled":
        raise Conflict("A balanced reconciliation is required before cutover", code="migration_state")
    p.status, p.cutover_at, p.signed_off_by = "cut_over", datetime.now(UTC), ctx.user_id
    engine._set_migration_mode(ctx.db, ctx.tenant_id, False)
    ctx.audit("migration.project.cutover", "migration_project", p.id, reason=clean_plain(body.note) or None)
    return _out(p)


@router.get("/projects/{project_id}/rollback-preview")
def rollback_preview(project_id: uuid.UUID, ctx: Ctx = access(F, "migration.project.read")):
    p = _project(ctx, project_id)
    return engine.rollback_preview(ctx.db, p)
