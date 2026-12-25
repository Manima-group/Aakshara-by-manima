"""Migration Centre engine (V4-24): parse -> stage -> map/normalise -> validate (dry run) -> approve ->
bounded, dependency-ordered, resumable execution -> reconcile -> cutover.

Writes only students, enrollments, guardians and migration-owned tables. Opening balances are stored in
migration_opening_balance and announced on the outbox topic `migration.opening_balance`; finance tables are
never written here.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import uuid
import zipfile
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from aakshara.core.clock import institution_today

from ...core.errors import Unprocessable
from ...core.models import Job
from ...core.outbox import emit, handler
from ...core.text import clean_plain
from ...core.uploads import check_zip
from ...db import scoped_session
from ..academics.models import AcademicYear, Enrollment, Grade, Program, Section
from ..students.models import Guardian, GuardianStudent, Student
from ..tenancy.models import Tenant
from .models import (
    ImportBatch,
    ImportLineage,
    LegacyFeeHistory,
    MappingVersion,
    MigrationFile,
    MigrationProject,
    OpeningBalance,
    SourceIdMap,
    StagingRow,
    ValidationIssue,
)

MAX_ROWS_PER_FILE = 20000
DEFAULT_BATCH = 25
MAX_BATCH = 500
SUPPORTED = {".csv": "text/csv", ".json": "application/json",
             ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}

# ---------------------------------------------------------------- presets (two legacy formats)

PRESETS: dict[str, dict] = {
    "legacy_school_erp_csv": {
        "rules": {
            "entity": "student",
            "source_id": "Adm No",
            "fields": {
                "admission_no": {"from": "Adm No", "transform": ["trim", "upper"], "required": True},
                "first_name": {"from": "Student Name", "transform": ["trim", "split_first"], "required": True},
                "last_name": {"from": "Student Name", "transform": ["trim", "split_last"]},
                "date_of_birth": {"from": "DOB", "transform": ["trim", "date_dmy"], "required": True},
                "gender": {"from": "Gender", "transform": ["gender_norm"]},
                "grade_code": {"from": "Class", "transform": ["trim", "upper", "lookup:grade"], "required": True},
                "section_name": {"from": "Section", "transform": ["trim", "upper"], "required": True},
                "opening_balance_minor": {"from": "Opening Balance", "transform": ["money_inr_to_minor"]},
            },
            "guardians": [{"name": "Father Name", "relation": "father", "phone": "Mobile"},
                          {"name": "Mother Name", "relation": "mother"}],
            "fee_head_code": "OPENING_BAL",
            # Past receipts/refunds file (V4-24.04.01): recognised by its "Receipt No" column; reference only.
            "fee_history": {"detect": "Receipt No", "student_ref": "Adm No", "date": "Date", "date_transform": "date_dmy",
                            "amount": "Amount", "kind": "Type", "mode": "Mode"},
        },
        "lookups": {"grade": {"VII": "C7", "VIII": "C8", "7": "C7", "8": "C8", "CLASS 7": "C7", "CLASS 8": "C8"}},
    },
    "college_sheet": {
        "rules": {
            "entity": "student",
            "source_id": "Reg Number",
            "fields": {
                "admission_no": {"from": "Reg Number", "transform": ["trim", "upper"], "required": True},
                "first_name": {"from": "Full Name", "transform": ["trim", "split_first"], "required": True},
                "last_name": {"from": "Full Name", "transform": ["trim", "split_last"]},
                "date_of_birth": {"from": "Date of Birth", "transform": ["excel_or_iso_date"], "required": True},
                "gender": {"from": "Sex", "transform": ["gender_norm"]},
                "program_code": {"from": "Programme Code", "transform": ["trim", "upper", "lookup:program"], "required": True},
                "semester": {"from": "Sem", "transform": ["int"], "required": True},
                "opening_balance_minor": {"from": "Fee Due", "transform": ["money_inr_to_minor"]},
            },
            "guardians_json": {"key": "reg_no", "list": "guardians"},
            "fee_head_code": "TUITION_ARREARS",
            "fee_history": {"detect": "Receipt Number", "student_ref": "Reg Number", "date": "Paid On",
                            "date_transform": "excel_or_iso_date", "amount": "Amount", "kind": "Type", "mode": "Mode"},
        },
        "lookups": {"program": {"BSCCS": "BSC-CS", "BSC-CS": "BSC-CS", "BSC CS": "BSC-CS", "BCOM": "BCOM", "B.COM": "BCOM"}},
    },
}

TRANSFORMS = {"trim", "upper", "split_first", "split_last", "date_dmy", "excel_or_iso_date", "money_inr_to_minor",
              "gender_norm", "int"}


def validate_mapping(rules: dict, lookups: dict) -> None:
    if not isinstance(rules.get("fields"), dict) or not rules["fields"]:
        raise Unprocessable("Mapping needs fields", code="mapping_invalid")
    if not isinstance(rules.get("source_id"), str):
        raise Unprocessable("Mapping needs source_id column", code="mapping_invalid")
    for target, spec in rules["fields"].items():
        if target not in ("admission_no", "first_name", "last_name", "date_of_birth", "gender", "grade_code",
                          "section_name", "program_code", "semester", "opening_balance_minor"):
            raise Unprocessable(f"Unknown target field {target}", code="mapping_invalid")
        for t in spec.get("transform", []):
            if t.startswith("lookup:"):
                if t[7:] not in lookups:
                    raise Unprocessable(f"Missing lookup table {t[7:]}", code="mapping_invalid")
            elif t not in TRANSFORMS:
                raise Unprocessable(f"Transform {t} is not allowed", code="mapping_invalid")


# ---------------------------------------------------------------- parsing

def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _parse_csv(data: bytes) -> list[dict]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise Unprocessable("CSV must be UTF-8", code="file_unreadable") from exc
    rdr = csv.DictReader(io.StringIO(text))
    if not rdr.fieldnames or any(not (h or "").strip() for h in rdr.fieldnames):
        raise Unprocessable("CSV header row is missing or has blank columns", code="file_unreadable")
    rows = []
    for r in rdr:
        if None in r:
            raise Unprocessable(f"Row {rdr.line_num} has more columns than the header", code="file_malformed")
        rows.append({k.strip(): (v or "") for k, v in r.items()})
        if len(rows) > MAX_ROWS_PER_FILE:
            raise Unprocessable("Too many rows in one file", code="file_too_large")
    return rows


def _parse_xlsx(data: bytes) -> list[dict]:
    from openpyxl import load_workbook

    check_zip(data)
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - any openpyxl failure means an unreadable workbook
        raise Unprocessable("Workbook could not be read", code="file_unreadable") from exc
    ws = wb.worksheets[0]
    it = ws.iter_rows(values_only=True)
    try:
        header = [_cell(h).strip() for h in next(it)]
    except StopIteration as exc:
        raise Unprocessable("Workbook is empty", code="file_unreadable") from exc
    rows = []
    for vals in it:
        if vals is None or all(v is None for v in vals):
            continue
        rows.append({h: _cell(v) for h, v in zip(header, vals, strict=False) if h})
        if len(rows) > MAX_ROWS_PER_FILE:
            raise Unprocessable("Too many rows in one file", code="file_too_large")
    wb.close()
    return rows


def _parse_json(data: bytes) -> list[dict]:
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Unprocessable("JSON could not be parsed", code="file_unreadable") from exc
    if isinstance(doc, dict):
        doc = doc.get("records")
    if not isinstance(doc, list) or not all(isinstance(x, dict) for x in doc):
        raise Unprocessable("JSON must be a list of records", code="file_malformed")
    if len(doc) > MAX_ROWS_PER_FILE:
        raise Unprocessable("Too many rows in one file", code="file_too_large")
    return doc


def parse_upload(filename: str, content_type: str, data: bytes) -> list[tuple[str, list[dict]]]:
    """Return [(display_name, rows)] - a ZIP expands into its supported members."""
    if content_type == "application/zip":
        check_zip(data)
        out = []
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for info in zf.infolist():
                name = info.filename
                if info.is_dir() or name.startswith("__MACOSX") or name.rsplit("/", 1)[-1].startswith("."):
                    continue
                ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
                if ext not in SUPPORTED:
                    raise Unprocessable(f"Unsupported file in archive: {clean_plain(name)[:80]}", code="archive_member_not_allowed")
                try:
                    member = zf.read(info)
                except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
                    raise Unprocessable("Malformed archive", code="upload_malformed_archive") from exc
                out.extend(parse_upload(name.rsplit("/", 1)[-1], SUPPORTED[ext], member))
        if not out:
            raise Unprocessable("Archive has no importable files", code="archive_empty")
        return out
    if content_type == "text/csv":
        return [(filename, _parse_csv(data))]
    if content_type == "application/json":
        return [(filename, _parse_json(data))]
    if content_type == SUPPORTED[".xlsx"]:
        return [(filename, _parse_xlsx(data))]
    raise Unprocessable("File type is not importable", code="upload_type_not_allowed")


def _fp(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def stage_rows(db: Session, project: MigrationProject, mfile: MigrationFile, rows: list[dict]) -> int:
    rules = PRESETS[project.source_system]["rules"]
    start = (db.scalar(select(func.max(StagingRow.row_no)).where(StagingRow.project_id == project.id)) or 0)
    gj = rules.get("guardians_json")
    fh = rules.get("fee_history")
    for i, raw in enumerate(rows, start=1):
        if gj and gj["list"] in raw:
            entity, sid = "guardian_set", str(raw.get(gj["key"], "")).strip().upper()
        elif fh and fh["detect"] in raw:
            entity, sid = "fee_history", str(raw.get(fh["detect"], "")).strip().upper()
        else:
            entity, sid = "student", str(raw.get(rules["source_id"], "")).strip().upper()
        clean = {str(k)[:60]: v if isinstance(v, list) else str(v)[:500] for k, v in raw.items()}
        db.add(StagingRow(tenant_id=project.tenant_id, project_id=project.id, migration_file_id=mfile.id, row_no=start + i,
                          file_line=i + 1, entity=entity, source_id=sid[:80] or None, raw=clean, status="pending"))
    db.flush()
    return len(rows)


# ---------------------------------------------------------------- transforms & validation

class RowError(Exception):
    pass


def _apply(t: str, v, lookups: dict):
    if v is None:
        return None
    if t == "trim":
        return re.sub(r"\s+", " ", str(v)).strip()
    if t == "upper":
        return str(v).upper()
    if t == "split_first":
        parts = str(v).split(" ")
        return parts[0] if parts and parts[0] else None
    if t == "split_last":
        parts = str(v).split(" ", 1)
        return parts[1] if len(parts) > 1 else ""
    if t == "date_dmy":
        m = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", str(v).strip())
        if not m:
            raise RowError("Date must be DD/MM/YYYY")
        try:
            return date(int(m[3]), int(m[2]), int(m[1])).isoformat()
        except ValueError as exc:
            raise RowError("Invalid calendar date") from exc
    if t == "excel_or_iso_date":
        s = str(v).strip()
        if re.fullmatch(r"\d{4,5}(\.0+)?", s):  # Excel serial date
            return (date(1899, 12, 30) + timedelta(days=int(float(s)))).isoformat()
        try:
            return date.fromisoformat(s[:10]).isoformat()
        except ValueError as exc:
            raise RowError("Date must be ISO (YYYY-MM-DD) or an Excel date") from exc
    if t == "money_inr_to_minor":
        s = str(v).replace("₹", "").replace("Rs.", "").replace("Rs", "").replace(",", "").strip()
        if s in ("", "-"):
            return 0
        try:
            d = Decimal(s)
        except InvalidOperation as exc:
            raise RowError("Amount is not a number") from exc
        if d.as_tuple().exponent < -2:
            raise RowError("Amount has more than 2 decimals")
        return int(d * 100)
    if t == "gender_norm":
        s = str(v).strip().lower()
        return {"m": "male", "male": "male", "boy": "male", "f": "female", "female": "female", "girl": "female",
                "o": "other", "other": "other", "": None}.get(s, "unknown")
    if t == "int":
        try:
            return int(str(v).strip())
        except ValueError as exc:
            raise RowError("Expected a whole number") from exc
    if t.startswith("lookup:"):
        table = lookups.get(t[7:], {})
        key = str(v).strip().upper()
        if key not in table:
            raise RowError(f"'{clean_plain(str(v))[:40]}' is not in lookup {t[7:]}")
        return table[key]
    raise RowError(f"Unknown transform {t}")


def _phone(v: str | None) -> tuple[str | None, bool]:
    if not v:
        return None, True
    digits = re.sub(r"\D", "", str(v))
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) == 10 and digits[0] in "6789":
        return "+91" + digits, True
    return None, False


def _section_index(db: Session) -> dict:
    year = db.scalar(select(AcademicYear).where(AcademicYear.status == "active"))
    if year is None:
        return {}
    idx = {}
    rows = db.execute(select(Section, Grade.code, Program.code).outerjoin(Grade, Grade.id == Section.grade_id)
                      .outerjoin(Program, Program.id == Section.program_id).where(Section.academic_year_id == year.id))
    for sec, gcode, pcode in rows:
        if gcode:
            idx[("grade", gcode, sec.name.rsplit("-", 1)[-1].strip().upper())] = (sec.id, sec.campus_id, year.id)
        if pcode:
            idx[("program", pcode, sec.semester)] = (sec.id, sec.campus_id, year.id)
    return idx


def normalise(raw: dict, rules: dict, lookups: dict, guardians_by_sid: dict, sections: dict, sid: str):
    issues: list[tuple[str | None, str, str]] = []
    out: dict = {}
    for target, spec in rules["fields"].items():
        v = raw.get(spec["from"])
        v = None if v is None or str(v).strip() == "" else v
        if v is None:
            if spec.get("required"):
                issues.append((target, "error", f"{spec['from']} is required"))
            out[target] = None
            continue
        try:
            for t in spec.get("transform", []):
                v = _apply(t, v, lookups)
            out[target] = clean_plain(v) if isinstance(v, str) else v
        except RowError as exc:
            issues.append((target, "error", str(exc)))
            out[target] = None
    if out.get("date_of_birth"):
        dob = date.fromisoformat(out["date_of_birth"])
        if dob > institution_today() or dob.year < 1950:
            issues.append(("date_of_birth", "error", "Date of birth is out of range"))
    if out.get("gender") == "unknown":
        issues.append(("gender", "warning", "Gender value not recognised; stored as unknown"))
    if (out.get("opening_balance_minor") or 0) < 0:
        issues.append(("opening_balance_minor", "warning", "Negative opening balance (credit) - check with finance"))
    # section resolution (dependency: academic structure must exist before students)
    sec = None
    if "grade_code" in rules["fields"] and out.get("grade_code") and out.get("section_name"):
        sec = sections.get(("grade", out["grade_code"], out["section_name"]))
    elif "program_code" in rules["fields"] and out.get("program_code") and out.get("semester") is not None:
        sec = sections.get(("program", out["program_code"], out["semester"]))
    if sec is None and not any(s == "error" for _, s, _ in issues):
        issues.append(("section", "error", "No matching section in the active academic year"))
    if sec:
        out["section_id"], out["campus_id"], out["academic_year_id"] = (str(x) for x in sec)
    # guardians
    gs = []
    for g in rules.get("guardians", []):
        name = (raw.get(g["name"]) or "").strip()
        if not name:
            continue
        phone, ok = _phone(raw.get(g.get("phone", ""), ""))
        if not ok:
            issues.append(("guardian_phone", "warning", "Guardian phone is not a valid Indian mobile; skipped"))
        gs.append({"name": clean_plain(name)[:200], "relation": g["relation"], "phone": phone})
    for g in guardians_by_sid.get(sid, []):
        if not isinstance(g, dict) or not str(g.get("name", "")).strip():
            issues.append(("guardians", "warning", "Guardian entry without a name skipped"))
            continue
        phone, ok = _phone(g.get("phone"))
        if not ok:
            issues.append(("guardian_phone", "warning", "Guardian phone is not a valid Indian mobile; skipped"))
        rel = str(g.get("relation", "guardian")).strip().lower()[:30] or "guardian"
        gs.append({"name": clean_plain(str(g["name"]))[:200], "relation": rel, "phone": phone})
    out["guardians"] = gs
    out["fee_head_code"] = rules.get("fee_head_code", "OPENING_BAL")
    return out, issues


# ---------------------------------------------------------------- jobs

def _fee_rules(p: MigrationProject) -> dict | None:
    return PRESETS.get(p.source_system, {}).get("rules", {}).get("fee_history")


def normalise_fee(raw: dict, fh: dict, lookups: dict) -> tuple[dict, list]:
    """One past payment or refund. Amounts are positive; the kind says which way the money went."""
    issues: list[tuple[str | None, str, str]] = []
    out: dict = {"receipt_no": str(raw.get(fh["detect"], "")).strip().upper()[:80] or None,
                 "student_ref": str(raw.get(fh["student_ref"], "")).strip().upper()[:80] or None}
    if not out["student_ref"]:
        issues.append(("student_ref", "error", f"{fh['student_ref']} is required"))
    try:
        out["paid_on"] = _apply(fh["date_transform"], raw.get(fh["date"]) or "", lookups)
    except RowError as exc:
        out["paid_on"] = None
        issues.append(("paid_on", "error", str(exc)))
    try:
        out["amount_minor"] = _apply("money_inr_to_minor", raw.get(fh["amount"]) or "", lookups)
        if out["amount_minor"] <= 0:
            issues.append(("amount_minor", "error", "Amount must be more than zero"))
    except RowError as exc:
        out["amount_minor"] = None
        issues.append(("amount_minor", "error", str(exc)))
    kind = str(raw.get(fh["kind"], "") or "payment").strip().lower()
    out["kind"] = {"payment": "payment", "receipt": "payment", "paid": "payment", "refund": "refund"}.get(kind)
    if out["kind"] is None:
        issues.append(("kind", "error", "Type must be payment or refund"))
    out["mode"] = clean_plain(str(raw.get(fh["mode"], "") or "").strip())[:30] or None
    if out["paid_on"] and date.fromisoformat(out["paid_on"]) > institution_today():
        issues.append(("paid_on", "error", "Payment date is in the future"))
    return out, issues


def new_job(db: Session, tenant_id, kind: str, params: dict, user_id) -> Job:
    job = Job(tenant_id=tenant_id, kind=kind, status="queued", params=params, created_by=user_id)
    db.add(job)
    db.flush()
    emit(db, "migration.job", str(job.id), {"job_id": str(job.id)}, tenant_id=tenant_id)
    return job


@handler("migration.job")
def _run_job(db: Session, tenant_id, payload: dict) -> None:
    job_id = uuid.UUID(payload["job_id"])
    run_job(tenant_id, job_id)


def run_job(tenant_id, job_id) -> None:
    with scoped_session(tenant_id=tenant_id) as db:
        job = db.get(Job, job_id, with_for_update=True)
        if job is None or job.status not in ("queued",):
            return
        from ..entitlements.drain import cancel_if_disabled

        if cancel_if_disabled(db, job):
            return
        job.status = "running"
        kind, params = job.kind, dict(job.params or {})
    try:
        if kind == "migration.dry_run":
            result = dry_run(tenant_id, uuid.UUID(params["project_id"]), job_id)
        elif kind == "migration.execute":
            result = execute(tenant_id, uuid.UUID(params["project_id"]), job_id,
                             batch_size=int(params.get("batch_size", DEFAULT_BATCH)), max_batches=params.get("max_batches"))
        else:
            raise RuntimeError("unknown job kind")
        with scoped_session(tenant_id=tenant_id) as db:
            job = db.get(Job, job_id)
            job.status = "cancelled" if result.get("cancelled") else "succeeded"
            job.result = result
    except Exception as exc:  # noqa: BLE001 - record failure on the job; batches already committed stay committed
        with scoped_session(tenant_id=tenant_id) as db:
            job = db.get(Job, job_id)
            job.status = "failed"
            job.error_summary = (type(exc).__name__ + ": " + str(exc))[:500]


def _mapping(db: Session, project: MigrationProject) -> MappingVersion:
    mv = db.scalar(select(MappingVersion).where(MappingVersion.project_id == project.id)
                   .order_by(MappingVersion.version_no.desc()))
    if mv is None:
        raise Unprocessable("Project has no mapping", code="mapping_missing")
    return mv


def dry_run(tenant_id, project_id, job_id) -> dict:
    with scoped_session(tenant_id=tenant_id) as db:
        p = db.get(MigrationProject, project_id, with_for_update=True)
        mv = _mapping(db, p)
        rules, lookups = mv.rules, mv.lookups
        sections = _section_index(db)
        open_statuses = ["pending", "valid", "warning", "error", "duplicate", "conflict"]
        db.execute(delete(ValidationIssue).where(ValidationIssue.project_id == p.id))
        guardians_by_sid: dict[str, list] = {}
        gj = rules.get("guardians_json")
        for r in db.scalars(select(StagingRow).where(StagingRow.project_id == p.id, StagingRow.entity == "guardian_set")):
            if gj and isinstance(r.raw.get(gj["list"]), list):
                guardians_by_sid.setdefault(r.source_id or "", []).extend(r.raw[gj["list"]])
                r.status, r.planned_action = "valid", "merge"
        seen: set[str] = set()
        students_ok: set[str] = set()
        counts = {"create": 0, "update": 0, "skip": 0, "conflict": 0, "error": 0, "warning": 0, "duplicate": 0}
        total = 0
        rows = db.scalars(select(StagingRow).where(StagingRow.project_id == p.id, StagingRow.entity == "student",
                                                   StagingRow.status.in_(open_statuses)).order_by(StagingRow.row_no))
        for r in rows:
            total += 1
            issues: list = []
            if not r.source_id:
                issues.append(("source_id", "error", f"{rules['source_id']} is required"))
                norm = None
            else:
                norm, issues = normalise(r.raw, rules, lookups, guardians_by_sid, sections, r.source_id)
            r.normalized = norm
            for field, sev, msg in issues:
                db.add(ValidationIssue(tenant_id=tenant_id, project_id=p.id, staging_row_id=r.id, row_no=r.file_line,
                                       field=field, severity=sev, message=msg))
            if r.source_id and r.source_id in seen:
                r.status, r.planned_action = "duplicate", "skip"
                db.add(ValidationIssue(tenant_id=tenant_id, project_id=p.id, staging_row_id=r.id, row_no=r.file_line,
                                       field="source_id", severity="error", message="Duplicate source id in this import"))
                counts["duplicate"] += 1
                continue
            if r.source_id:
                seen.add(r.source_id)
            if any(s == "error" for _, s, _ in issues):
                r.status, r.planned_action = "error", "skip"
                counts["error"] += 1
                continue
            r.fingerprint = _fp(norm)
            m = db.scalar(select(SourceIdMap).where(SourceIdMap.source_system == p.source_system,
                                                    SourceIdMap.entity == "student", SourceIdMap.source_id == r.source_id))
            if m is not None:
                action = "skip" if m.fingerprint == r.fingerprint else "update"
            elif db.scalar(select(Student.id).where(Student.admission_no == norm["admission_no"])):
                action = "conflict"
                db.add(ValidationIssue(tenant_id=tenant_id, project_id=p.id, staging_row_id=r.id, row_no=r.file_line,
                                       field="admission_no", severity="error",
                                       message="Admission number already exists and was not created by this migration"))
            else:
                action = "create"
            r.planned_action = action
            r.status = "conflict" if action == "conflict" else ("warning" if issues else "valid")
            counts[action] += 1
            if issues and action != "conflict":
                counts["warning"] += 1
            if action != "conflict":
                students_ok.add(r.source_id)
        fee = _dry_run_fees(db, p, lookups, students_ok, open_statuses)
        total += fee["rows"]
        good = counts["create"] + counts["update"] + counts["skip"] + fee["create"] + fee["skip"]
        p.quality_score = int(100 * good / total) if total else 100
        p.inventory = {"rows": total, **counts,
                       "files": db.scalar(select(func.count()).select_from(MigrationFile).where(MigrationFile.project_id == p.id))}
        if fee["rows"]:
            p.inventory["fee_history"] = fee
        p.status = "dry_run_done"
        p.approved_by = None
        p.approved_mapping_version = None
        job = db.get(Job, job_id)
        job.total = job.progress = total
        return {"summary": p.inventory, "quality_score": p.quality_score, "mapping_version": mv.version_no}


def _dry_run_fees(db: Session, p: MigrationProject, lookups: dict, students_ok: set[str], open_statuses: list) -> dict:
    """Validate past receipts/refunds: each needs a student in this import (or already migrated), a unique receipt
    number, a past date and a positive amount. A receipt number already imported with different details conflicts."""
    fh = _fee_rules(p)
    counts = {"rows": 0, "create": 0, "skip": 0, "error": 0, "duplicate": 0, "conflict": 0}
    if not fh:
        return counts
    mapped = set(db.scalars(select(SourceIdMap.source_id).where(SourceIdMap.source_system == p.source_system,
                                                                SourceIdMap.entity == "student")))
    seen: set[str] = set()
    rows = db.scalars(select(StagingRow).where(StagingRow.project_id == p.id, StagingRow.entity == "fee_history",
                                               StagingRow.status.in_(open_statuses)).order_by(StagingRow.row_no))

    def issue(r, field, msg):
        db.add(ValidationIssue(tenant_id=p.tenant_id, project_id=p.id, staging_row_id=r.id, row_no=r.file_line,
                               field=field, severity="error", message=msg))

    for r in rows:
        counts["rows"] += 1
        norm, issues = normalise_fee(r.raw, fh, lookups)
        r.normalized = norm
        for field, _sev, msg in issues:
            issue(r, field, msg)
        if not r.source_id:
            issue(r, "receipt_no", f"{fh['detect']} is required")
            issues.append(("receipt_no", "error", "missing"))
        elif r.source_id in seen:
            r.status, r.planned_action = "duplicate", "skip"
            issue(r, "receipt_no", "Duplicate receipt number in this import")
            counts["duplicate"] += 1
            continue
        if r.source_id:
            seen.add(r.source_id)
        if not issues and norm["student_ref"] not in students_ok | mapped:
            issues.append(("student_ref", "error", "x"))
            issue(r, "student_ref", "This student is not in the import and was not migrated before")
        if issues:
            r.status, r.planned_action = "error", "skip"
            counts["error"] += 1
            continue
        r.fingerprint = _fp(norm)
        m = db.scalar(select(SourceIdMap).where(SourceIdMap.source_system == p.source_system,
                                                SourceIdMap.entity == "fee_history", SourceIdMap.source_id == r.source_id))
        if m is None:
            r.status, r.planned_action = "valid", "create"
            counts["create"] += 1
        elif m.fingerprint == r.fingerprint:
            r.status, r.planned_action = "valid", "skip"
            counts["skip"] += 1
        else:
            r.status, r.planned_action = "conflict", "skip"
            issue(r, "receipt_no", "Receipt number was already imported with different details")
            counts["conflict"] += 1
    return counts


def _import_fee_row(db: Session, p: MigrationProject, r: StagingRow, batch_no: int) -> str:
    n = r.normalized
    if db.scalar(select(SourceIdMap.id).where(SourceIdMap.source_system == p.source_system,
                                              SourceIdMap.entity == "fee_history", SourceIdMap.source_id == r.source_id)):
        r.status = "skipped"
        return "skipped"
    sid = db.scalar(select(SourceIdMap.target_id).where(SourceIdMap.source_system == p.source_system,
                                                        SourceIdMap.entity == "student", SourceIdMap.source_id == n["student_ref"]))
    if sid is None:  # its student row failed to import: never attach history to a guess
        r.status = "conflict"
        return "conflict"
    h = LegacyFeeHistory(tenant_id=p.tenant_id, project_id=p.id, student_id=sid, source_system=p.source_system,
                         legacy_receipt_no=r.source_id, paid_on=date.fromisoformat(n["paid_on"]), kind=n["kind"],
                         amount_minor=int(n["amount_minor"]), mode=n.get("mode"))
    db.add(h)
    db.flush()
    db.add(SourceIdMap(tenant_id=p.tenant_id, source_system=p.source_system, entity="fee_history", source_id=r.source_id,
                       target_id=h.id, fingerprint=r.fingerprint, project_id=p.id))
    db.add(ImportLineage(tenant_id=p.tenant_id, project_id=p.id, entity="fee_history", target_id=h.id,
                         source_system=p.source_system, source_id=r.source_id, action="created", batch_no=batch_no))
    r.status = "imported"
    return "created"


def _set_migration_mode(db: Session, tenant_id, on: bool) -> None:
    db.execute(update(Tenant).where(Tenant.id == tenant_id).values(migration_mode=on))


def _guardian(db, p: MigrationProject, g: dict, batch_no: int) -> uuid.UUID:
    sid = (g["phone"] or f"{g['name'].lower()}")[:120]
    m = db.scalar(select(SourceIdMap).where(SourceIdMap.source_system == p.source_system, SourceIdMap.entity == "guardian",
                                            SourceIdMap.source_id == sid))
    if m:
        return m.target_id
    gu = Guardian(tenant_id=p.tenant_id, full_name=g["name"], phone=g["phone"], phone_verified=False)
    db.add(gu)
    db.flush()
    db.add(SourceIdMap(tenant_id=p.tenant_id, source_system=p.source_system, entity="guardian", source_id=sid,
                       target_id=gu.id, fingerprint=_fp(g), project_id=p.id))
    db.add(ImportLineage(tenant_id=p.tenant_id, project_id=p.id, entity="guardian", target_id=gu.id,
                         source_system=p.source_system, source_id=sid, action="created", batch_no=batch_no))
    return gu.id


def _import_row(db: Session, p: MigrationProject, r: StagingRow, batch_no: int) -> str:
    n = r.normalized
    m = db.scalar(select(SourceIdMap).where(SourceIdMap.source_system == p.source_system, SourceIdMap.entity == "student",
                                            SourceIdMap.source_id == r.source_id).with_for_update())
    if m is not None and m.fingerprint == r.fingerprint:
        r.status = "skipped"  # already imported (re-run / retry): idempotent
        return "skipped"
    dob = date.fromisoformat(n["date_of_birth"]) if n.get("date_of_birth") else None
    if m is not None:
        st = db.get(Student, m.target_id, with_for_update=True)
        st.first_name, st.last_name, st.date_of_birth = n["first_name"], n.get("last_name") or "", dob
        st.gender = n.get("gender")
        st.version += 1
        m.fingerprint, m.target_version = r.fingerprint, st.version
        db.add(ImportLineage(tenant_id=p.tenant_id, project_id=p.id, entity="student", target_id=st.id,
                             source_system=p.source_system, source_id=r.source_id, action="updated", batch_no=batch_no))
        r.status = "imported"
        return "updated"
    if db.scalar(select(Student.id).where(Student.admission_no == n["admission_no"])):
        r.status = "conflict"
        return "conflict"
    is_adult = p.source_system == "college_sheet"
    st = Student(tenant_id=p.tenant_id, campus_id=uuid.UUID(n["campus_id"]), admission_no=n["admission_no"],
                 first_name=n["first_name"], last_name=n.get("last_name") or "", date_of_birth=dob, gender=n.get("gender"),
                 is_adult=is_adult, guardian_visibility="summary" if is_adult else "full")
    db.add(st)
    db.flush()
    db.add(Enrollment(tenant_id=p.tenant_id, student_id=st.id, academic_year_id=uuid.UUID(n["academic_year_id"]),
                      section_id=uuid.UUID(n["section_id"]), source="migration"))
    db.add(SourceIdMap(tenant_id=p.tenant_id, source_system=p.source_system, entity="student", source_id=r.source_id,
                       target_id=st.id, fingerprint=r.fingerprint, target_version=st.version, project_id=p.id))
    db.add(ImportLineage(tenant_id=p.tenant_id, project_id=p.id, entity="student", target_id=st.id,
                         source_system=p.source_system, source_id=r.source_id, action="created", batch_no=batch_no))
    for i, g in enumerate(n.get("guardians") or []):
        gid = _guardian(db, p, g, batch_no)
        db.execute(insert(GuardianStudent).values(id=uuid.uuid4(), tenant_id=p.tenant_id, guardian_id=gid, student_id=st.id,
                                                  relationship=g["relation"], is_primary=i == 0, verified=False,
                                                  can_view=True, can_pay=True, created_at=datetime.now(UTC))
                   .on_conflict_do_nothing(index_elements=["tenant_id", "guardian_id", "student_id"]))
    amt = n.get("opening_balance_minor") or 0
    if amt:
        ref = f"{p.source_system}:{r.source_id}"
        db.execute(insert(OpeningBalance).values(id=uuid.uuid4(), tenant_id=p.tenant_id, project_id=p.id, student_id=st.id,
                                                 fee_head_code=n["fee_head_code"], amount_minor=amt, currency="INR",
                                                 source_ref=ref, created_at=datetime.now(UTC))
                   .on_conflict_do_nothing(index_elements=["tenant_id", "student_id", "fee_head_code", "source_ref"]))
        emit(db, "migration.opening_balance", f"ob:{st.id}:{n['fee_head_code']}:{ref}",
             {"student_id": str(st.id), "fee_head_code": n["fee_head_code"], "amount_minor": amt, "currency": "INR",
              "source_ref": ref, "source_key": opening_key(n["fee_head_code"], ref)}, tenant_id=p.tenant_id)
    r.status = "imported"
    from ..studios.automation import dispatch_event  # suppressed while tenant.migration_mode is on

    dispatch_event(db, p.tenant_id, "migration.record_imported", f"{p.id}:{r.source_id}", {"entity": "student"})
    return "created"


def execute(tenant_id, project_id, job_id, *, batch_size: int = DEFAULT_BATCH, max_batches: int | None = None) -> dict:
    batch_size = max(1, min(int(batch_size), MAX_BATCH))
    with scoped_session(tenant_id=tenant_id) as db:
        p = db.get(MigrationProject, project_id, with_for_update=True)
        p.status = "executing"
        _set_migration_mode(db, tenant_id, True)
        total = db.scalar(select(func.count()).select_from(StagingRow).where(
            StagingRow.project_id == p.id, StagingRow.entity.in_(["student", "fee_history"]),
            StagingRow.planned_action.in_(["create", "update"]), StagingRow.status.in_(["valid", "warning"])))
        job = db.get(Job, job_id)
        job.total = total
        run_label = str(job_id)[:8]
    stats = {"created": 0, "updated": 0, "skipped": 0, "conflict": 0}
    batches_run = 0
    while True:
        with scoped_session(tenant_id=tenant_id) as db:
            p = db.get(MigrationProject, project_id, with_for_update=True)
            if p.cancel_requested:  # safe boundary: between committed batches
                p.status, p.cancel_requested = "cancelled", False
                _set_migration_mode(db, tenant_id, False)
                return {**stats, "cancelled": True, "checkpoint": p.checkpoint}
            if max_batches is not None and batches_run >= int(max_batches):
                return {**stats, "paused": True, "checkpoint": p.checkpoint}
            cp = dict(p.checkpoint or {})
            last = int(cp.get("last_row_no", 0))
            rows = list(db.scalars(select(StagingRow).where(
                StagingRow.project_id == p.id, StagingRow.entity == "student", StagingRow.row_no > last,
                StagingRow.planned_action.in_(["create", "update"]), StagingRow.status.in_(["valid", "warning"]))
                .order_by(StagingRow.row_no).limit(batch_size).with_for_update()))
            phase = "student"
            if not rows:  # students done: then past receipts/refunds, which need their students to exist
                phase = "fee_history"
                rows = list(db.scalars(select(StagingRow).where(
                    StagingRow.project_id == p.id, StagingRow.entity == "fee_history",
                    StagingRow.row_no > int(cp.get("fee_last_row_no", 0)), StagingRow.planned_action == "create",
                    StagingRow.status == "valid").order_by(StagingRow.row_no).limit(batch_size).with_for_update()))
            if not rows:
                p.status = "executed"
                p.delta_watermark = datetime.now(UTC)
                _set_migration_mode(db, tenant_id, False)
                return {**stats, "completed": True, "checkpoint": cp}
            batch_no = int(cp.get("batches", 0)) + 1
            for r in rows:
                res = _import_row(db, p, r, batch_no) if phase == "student" else _import_fee_row(db, p, r, batch_no)
                stats[res] = stats.get(res, 0) + 1
            db.add(ImportBatch(tenant_id=tenant_id, project_id=p.id, batch_no=batch_no, run_label=run_label,
                               status="committed", rows=len(rows), first_row_no=rows[0].row_no, last_row_no=rows[-1].row_no))
            if phase == "student":
                p.checkpoint = {**cp, "phase": "student", "last_row_no": rows[-1].row_no, "batches": batch_no}
            else:
                p.checkpoint = {**cp, "phase": "fee_history", "fee_last_row_no": rows[-1].row_no, "batches": batch_no}
            job = db.get(Job, job_id)
            job.progress = (job.progress or 0) + len(rows)
        batches_run += 1


def opening_key(fee_head_code: str, source_ref: str) -> str:
    """Finance's idempotency key for one migrated opening balance (invoice OPB-<sha> or advance opb-adv:<sha>)."""
    return f"ob:{fee_head_code}:{source_ref}"


def _ledger_posted(db: Session, rows) -> tuple[int, int]:
    """How much of the project's opening balances finance has actually posted, and how many rows are still waiting."""
    from ..finance import service as fin
    from ..finance.models import Invoice, InvoiceLine, Payment
    posted, waiting = 0, 0
    for ob in rows:
        k = fin.stable_key(opening_key(ob.fee_head_code, ob.source_ref))
        if ob.amount_minor > 0:
            hit = db.scalar(select(func.sum(InvoiceLine.amount_minor)).join(Invoice, Invoice.id == InvoiceLine.invoice_id)
                            .where(Invoice.number == f"OPB-{k}"))
            posted += int(hit or 0)
        else:
            hit = db.scalar(select(Payment.amount_minor).where(Payment.reference == f"opb-adv:{k}"))
            posted -= int(hit or 0)
        waiting += hit is None
    return posted, waiting


def reconcile(db: Session, p: MigrationProject) -> dict:
    staged = list(db.scalars(select(StagingRow).where(StagingRow.project_id == p.id, StagingRow.entity == "student")))
    expected = [r for r in staged if r.status in ("imported", "skipped")]
    expected_ids = {r.source_id for r in expected}
    mapped = set(db.scalars(select(SourceIdMap.source_id).where(SourceIdMap.source_system == p.source_system,
                                                                SourceIdMap.entity == "student",
                                                                SourceIdMap.source_id.in_(expected_ids or {""}))))
    exp_bal = sum((r.normalized or {}).get("opening_balance_minor") or 0 for r in expected)
    act_bal = db.scalar(select(func.coalesce(func.sum(OpeningBalance.amount_minor), 0)).where(
        OpeningBalance.source_ref.in_([f"{p.source_system}:{s}" for s in expected_ids] or [""]))) or 0
    by_status: dict[str, int] = {}
    for r in staged:
        by_status[r.status] = by_status.get(r.status, 0) + 1
    data = {"source_rows": len(staged), "by_status": by_status, "expected_students": len(expected_ids),
            "mapped_students": len(mapped), "missing": sorted(expected_ids - mapped)[:50],
            "opening_balance_expected_minor": int(exp_bal), "opening_balance_imported_minor": int(act_bal),
            "rejected_rows": by_status.get("error", 0) + by_status.get("duplicate", 0) + by_status.get("conflict", 0)}
    obs = list(db.scalars(select(OpeningBalance).where(
        OpeningBalance.source_ref.in_([f"{p.source_system}:{s}" for s in expected_ids] or [""]))))
    posted, waiting = _ledger_posted(db, obs)
    data["opening_balance_ledger_minor"], data["opening_balances_not_posted"] = posted, waiting
    targets = list(db.scalars(select(SourceIdMap.target_id).where(SourceIdMap.source_system == p.source_system,
                                                                  SourceIdMap.entity == "student",
                                                                  SourceIdMap.source_id.in_(expected_ids or {""}))))
    data["enrolled_students"] = db.scalar(select(func.count(func.distinct(Enrollment.student_id))).where(
        Enrollment.student_id.in_(targets or [uuid.uuid4()]))) or 0
    fees = _reconcile_fees(db, p)
    data["fee_history"] = fees
    # V4-24.04.01: balanced only when counts and enrolments match, the ledger holds exactly the imported opening
    # balances, and every past receipt/refund arrived with the same totals and its receipt reference
    data["balanced"] = (data["expected_students"] == data["mapped_students"] == data["enrolled_students"]
                        and int(exp_bal) == int(act_bal) and posted == int(act_bal) and waiting == 0
                        and fees["matches"])
    return data


def _reconcile_fees(db: Session, p: MigrationProject) -> dict:
    staged = [r for r in db.scalars(select(StagingRow).where(StagingRow.project_id == p.id,
                                                             StagingRow.entity == "fee_history"))
              if r.status in ("imported", "skipped")]
    refs = {r.source_id for r in staged}
    src = {"payment": [0, 0], "refund": [0, 0]}
    for r in staged:
        k = src[(r.normalized or {}).get("kind") or "payment"]
        k[0] += 1
        k[1] += int((r.normalized or {}).get("amount_minor") or 0)
    got = {"payment": [0, 0], "refund": [0, 0]}
    present: set[str] = set()
    for h in db.scalars(select(LegacyFeeHistory).where(LegacyFeeHistory.source_system == p.source_system,
                                                       LegacyFeeHistory.legacy_receipt_no.in_(refs or {""}))):
        got[h.kind][0] += 1
        got[h.kind][1] += h.amount_minor
        present.add(h.legacy_receipt_no)
    out = {"source_payments": src["payment"][0], "source_payments_minor": src["payment"][1],
           "imported_payments": got["payment"][0], "imported_payments_minor": got["payment"][1],
           "source_refunds": src["refund"][0], "source_refunds_minor": src["refund"][1],
           "imported_refunds": got["refund"][0], "imported_refunds_minor": got["refund"][1],
           "missing_receipt_refs": sorted(refs - present)[:50]}
    out["matches"] = src == got and not out["missing_receipt_refs"]
    return out


def rollback_preview(db: Session, p: MigrationProject) -> dict:
    out = {"students": {"created": 0, "modified_since_import": 0, "safe_to_remove": 0},
           "guardians": {"created": 0}, "opening_balances": 0, "enrollments": 0}
    for lin in db.scalars(select(ImportLineage).where(ImportLineage.project_id == p.id, ImportLineage.action == "created")):
        if lin.entity == "student":
            out["students"]["created"] += 1
            st = db.get(Student, lin.target_id)
            m = db.scalar(select(SourceIdMap).where(SourceIdMap.target_id == lin.target_id))
            if st is not None and m is not None and st.version > m.target_version:
                out["students"]["modified_since_import"] += 1
            else:
                out["students"]["safe_to_remove"] += 1
        elif lin.entity == "guardian":
            out["guardians"]["created"] += 1
    out["opening_balances"] = db.scalar(select(func.count()).select_from(OpeningBalance).where(OpeningBalance.project_id == p.id))
    out["fee_history"] = db.scalar(select(func.count()).select_from(LegacyFeeHistory).where(LegacyFeeHistory.project_id == p.id))
    out["enrollments"] = db.scalar(select(func.count()).select_from(Enrollment).where(
        Enrollment.source == "migration", Enrollment.student_id.in_(
            select(ImportLineage.target_id).where(ImportLineage.project_id == p.id, ImportLineage.entity == "student"))))
    out["note"] = ("Preview only. Records modified after import need manual review; opening balances already "
                   "posted by finance must be reversed in finance.")
    return out
