"""V4-24 Migration Centre: two legacy formats, dry run, maker-checker approval, bounded/resumable execution,
interrupted batch + rerun without duplicates, delta import, reconciliation, cutover, migration-mode notification
suppression, malformed archives, error report CSV safety and cross-tenant isolation."""
from __future__ import annotations

import io
import uuid
import zipfile
from pathlib import Path

import pytest
from sqlalchemy import func, select, text

FIX = Path(__file__).resolve().parent.parent / "fixtures" / "migration"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
BASE = "/api/v1/migration"


def _tid(owner_db, slug):
    from aakshara.modules.tenancy.models import Tenant

    return owner_db.scalar(select(Tenant.id).where(Tenant.slug == slug))


def _upload(s, pid, name, data, ctype, label="initial"):
    return s.c.post(f"{BASE}/projects/{pid}/files", files={"file": (name, data, ctype)}, data={"batch_label": label},
                    headers={"X-CSRF-Token": s.csrf})


def _run(tid, job_id):
    from aakshara.modules.migration.engine import run_job

    run_job(tid, uuid.UUID(job_id))


def _job(s, job_id):
    return s.get(f"{BASE}/jobs/{job_id}").json()


def _dry_run(s, tid, pid):
    r = s.post(f"{BASE}/projects/{pid}/dry-run")
    assert r.status_code == 202, r.text
    _run(tid, r.json()["job_id"])
    j = _job(s, r.json()["job_id"])
    assert j["status"] == "succeeded", j
    return j["result"]


def _execute(s, tid, pid, **body):
    r = s.post(f"{BASE}/projects/{pid}/execute", json=body)
    assert r.status_code == 202, r.text
    return r.json()["job_id"]


def test_school_csv_full_lifecycle_with_interrupt_delta_and_cutover(login, owner_db, monkeypatch):
    from aakshara.core.models import OutboxEvent
    from aakshara.modules.migration import engine
    from aakshara.modules.migration.models import ImportBatch, OpeningBalance, SourceIdMap
    from aakshara.modules.students.models import Student
    from aakshara.modules.studios.models import AutomationRule, AutomationRun
    from aakshara.modules.tenancy.models import Tenant

    tid = _tid(owner_db, "school-a")
    m = login("migration@school-a.example")
    owner = login("owner@school-a.example")
    studio = login("studio@school-a.example")

    # automation listening for imported records must be suppressed while migration_mode is on
    rr = studio.post("/api/v1/automations", json={"key": "mig-welcome", "name": "Welcome imported student",
                                                   "trigger_topic": "migration.record_imported",
                                                   "actions": [{"type": "notify", "template": "welcome", "to_role": "principal"}]})
    assert rr.status_code == 201, rr.text
    assert owner.post(f"/api/v1/automations/{rr.json()['id']}/publish").status_code == 200

    p = m.post(f"{BASE}/projects", json={"name": "LegacySchoolERP 2026", "source_system": "legacy_school_erp_csv"}).json()
    pid = p["id"]
    up = _upload(m, pid, "students.csv", (FIX / "legacy_school_erp.csv").read_bytes(), "text/csv")
    assert up.status_code == 201, up.text
    assert up.json()["rows_staged"] == 7

    res = _dry_run(m, tid, pid)
    inv = res["summary"]
    assert (inv["create"], inv["error"], inv["duplicate"]) == (4, 2, 1), inv
    assert owner_db.scalar(select(func.count()).select_from(Student).where(Student.admission_no.like("LSE-%"))) == 0  # dry run writes nothing
    issues = m.get(f"{BASE}/projects/{pid}/issues").json()
    assert any(i["message"] == "Invalid calendar date" for i in issues)
    assert any("not in lookup grade" in i["message"] for i in issues)
    rep = m.get(f"{BASE}/projects/{pid}/error-report")
    assert rep.status_code == 200 and rep.headers["content-type"].startswith("text/csv")
    assert "'=1+2" in rep.text and "\n=1+2" not in rep.text  # formula injection neutralised

    # maker-checker: requester cannot approve; executing before approval is refused
    assert m.post(f"{BASE}/projects/{pid}/approve", json={}).json()["error"]["code"] == "maker_checker"
    assert m.post(f"{BASE}/projects/{pid}/execute", json={}).status_code == 409
    ap = owner.post(f"{BASE}/projects/{pid}/approve", json={"note": "Reviewed dry run"})
    assert ap.status_code == 200 and ap.json()["status"] == "approved"
    assert owner.post(f"{BASE}/projects/{pid}/execute", json={}).status_code == 403  # owner lacks execute

    # bounded batch: 2 rows then pause
    j1 = _execute(m, tid, pid, batch_size=2, max_batches=1)
    _run(tid, j1)
    assert _job(m, j1)["result"]["paused"] is True
    assert owner_db.scalar(select(Tenant.migration_mode).where(Tenant.id == tid)) is True

    # interrupted batch: crash on the 2nd row of the next batch -> whole batch rolls back, checkpoint unchanged
    real = engine._import_row
    calls = {"n": 0}

    def flaky(db, p, r, batch_no):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("simulated worker crash")
        return real(db, p, r, batch_no)

    monkeypatch.setattr(engine, "_import_row", flaky)
    j2 = _execute(m, tid, pid, batch_size=2)
    _run(tid, j2)
    assert _job(m, j2)["status"] == "failed"
    monkeypatch.setattr(engine, "_import_row", real)
    owner_db.expire_all()
    assert owner_db.scalar(select(func.count()).select_from(Student).where(Student.admission_no.like("LSE-%"))) == 2

    # rerun resumes from the checkpoint; no duplicates
    j3 = _execute(m, tid, pid, batch_size=2)
    _run(tid, j3)
    assert _job(m, j3)["result"]["completed"] is True
    assert m.get(f"{BASE}/projects/{pid}").json()["status"] == "executed"
    owner_db.expire_all()
    adm = sorted(owner_db.scalars(select(Student.admission_no).where(Student.admission_no.like("LSE-%"))))
    assert adm == ["LSE-1001", "LSE-1002", "LSE-1003", "LSE-1006"]
    assert owner_db.scalar(select(func.count()).select_from(SourceIdMap).where(
        SourceIdMap.tenant_id == tid, SourceIdMap.entity == "student", SourceIdMap.source_id.like("LSE-%"))) == 4
    assert owner_db.scalar(select(Tenant.migration_mode).where(Tenant.id == tid)) is False
    batches = list(owner_db.scalars(select(ImportBatch).where(ImportBatch.project_id == uuid.UUID(pid))))
    assert sum(b.rows for b in batches) == 4

    # opening balances: stored in migration table + outbox event, amounts parsed from "₹12,500.00" etc.
    obs = {o.source_ref: o.amount_minor for o in owner_db.scalars(select(OpeningBalance).where(OpeningBalance.project_id == uuid.UUID(pid)))}
    assert obs == {"legacy_school_erp_csv:LSE-1001": 1250000, "legacy_school_erp_csv:LSE-1002": 125000,
                   "legacy_school_erp_csv:LSE-1006": 275050}
    evs = list(owner_db.scalars(select(OutboxEvent).where(OutboxEvent.tenant_id == tid, OutboxEvent.topic == "migration.opening_balance")))
    # other suites may emit opening balances for this tenant; scope to this project's source refs
    evs = [e for e in evs if str(e.payload.get("source_ref", "")).startswith("legacy_school_erp_csv:LSE-")]
    assert len(evs) == 3
    assert set(evs[0].payload) == {"student_id", "fee_head_code", "amount_minor", "currency", "source_ref", "source_key"}
    assert {e.payload["fee_head_code"] for e in evs} == {"OPENING_BAL"}

    # notification suppression during migration_mode: no connect.* from the automation rule
    rule_id = owner_db.scalar(select(AutomationRule.id).where(AutomationRule.tenant_id == tid, AutomationRule.key == "mig-welcome"))
    runs = {r.status for r in owner_db.scalars(select(AutomationRun).where(AutomationRun.rule_id == rule_id))}
    assert runs == {"suppressed_migration"}
    assert not [e for e in owner_db.scalars(select(OutboxEvent).where(OutboxEvent.tenant_id == tid, OutboxEvent.topic.like("connect.%")))
                if (e.payload or {}).get("rule") == "mig-welcome"]

    rec = m.post(f"{BASE}/projects/{pid}/reconcile")
    assert rec.status_code == 200 and rec.json()["balanced"] is False  # finance has not posted the balances yet
    assert rec.json()["opening_balances_not_posted"] == 3
    from aakshara.core.outbox import dispatch_tenant
    dispatch_tenant(tid)  # the finance worker posts each opening balance once
    rec = m.post(f"{BASE}/projects/{pid}/reconcile")
    assert rec.status_code == 200 and rec.json()["balanced"] is True, rec.json()
    assert rec.json()["opening_balance_imported_minor"] == 1650050 and rec.json()["rejected_rows"] == 3
    assert rec.json()["opening_balance_ledger_minor"] == 1650050 and rec.json()["opening_balances_not_posted"] == 0
    owner_db.rollback()
    opb = owner_db.execute(text("SELECT count(*), coalesce(sum(l.amount_minor), 0) FROM fee_invoice i JOIN fee_invoice_line l "
                                "ON l.invoice_id = i.id WHERE i.source = 'migration' AND i.provenance->>'source_ref' LIKE "
                                "'legacy_school_erp_csv:LSE-%'")).one()
    assert tuple(opb) == (3, 1650050)  # one invoice per balance, no receipt, nothing dead-lettered
    assert not owner_db.execute(text("SELECT count(*) FROM outbox_event WHERE topic = 'migration.opening_balance' AND "
                                     "status = 'dead' AND tenant_id = :t"), {"t": tid}).scalar()
    dispatch_tenant(tid)  # a second delivery posts nothing more
    assert m.post(f"{BASE}/projects/{pid}/reconcile").json()["opening_balance_ledger_minor"] == 1650050

    # delta import (migration.delta enabled for school-a): unchanged row skipped, new row created
    up2 = _upload(m, pid, "delta.csv", (FIX / "legacy_school_erp_delta.csv").read_bytes(), "text/csv", "delta-1")
    assert up2.status_code == 201, up2.text
    inv2 = _dry_run(m, tid, pid)["summary"]
    assert (inv2["create"], inv2["skip"]) == (1, 1), inv2
    assert owner.post(f"{BASE}/projects/{pid}/approve", json={}).status_code == 200
    j5 = _execute(m, tid, pid)
    _run(tid, j5)
    assert _job(m, j5)["result"]["created"] == 1
    owner_db.expire_all()
    assert owner_db.scalar(select(func.count()).select_from(Student).where(Student.admission_no.like("LSE-%"))) == 5
    dispatch_tenant(tid)
    rec2 = m.post(f"{BASE}/projects/{pid}/reconcile").json()
    assert rec2["balanced"] is True and rec2["mapped_students"] == 5

    rb = m.get(f"{BASE}/projects/{pid}/rollback-preview").json()
    assert rb["students"]["created"] == 5 and rb["opening_balances"] == 4 and "Preview only" in rb["note"]
    assert m.post(f"{BASE}/projects/{pid}/cutover", json={"confirm": "CUTOVER"}).status_code == 200  # migration_admin may sign off
    assert m.get(f"{BASE}/projects/{pid}").json()["status"] == "cut_over"

    # cross-tenant isolation: another tenant's migration admin cannot see or act on this project
    other = login("migration@school-b.example")
    assert other.get(f"{BASE}/projects/{pid}").status_code == 404
    assert other.post(f"{BASE}/projects/{pid}/dry-run").status_code == 404
    assert all(x["id"] != pid for x in other.get(f"{BASE}/projects").json())


def test_college_xlsx_and_guardian_json(login, owner_db):
    from aakshara.modules.migration.models import OpeningBalance
    from aakshara.modules.students.models import Guardian, GuardianStudent, Student

    tid = _tid(owner_db, "college-c")
    m = login("migration@college-c.example")
    owner = login("owner@college-c.example")
    pid = m.post(f"{BASE}/projects", json={"name": "CollegeSheet", "source_system": "college_sheet"}).json()["id"]
    assert _upload(m, pid, "students.xlsx", (FIX / "college_sheet.xlsx").read_bytes(), XLSX).status_code == 201
    r = _upload(m, pid, "guardians.json", (FIX / "college_guardians.json").read_bytes(), "application/json")
    assert r.status_code == 201, r.text
    from aakshara.core.outbox import dispatch_tenant

    jd = m.post(f"{BASE}/projects/{pid}/dry-run")
    assert jd.status_code == 202 and jd.json()["status"] == "queued"
    dispatch_tenant(tid)  # job runs through the transactional outbox worker path
    inv = _job(m, jd.json()["job_id"])["result"]["summary"]
    assert (inv["create"], inv["error"]) == (3, 2), inv
    assert owner.post(f"{BASE}/projects/{pid}/approve", json={}).status_code == 200
    j = _execute(m, tid, pid, batch_size=500)
    _run(tid, j)
    assert _job(m, j)["result"]["created"] == 3
    owner_db.expire_all()
    st = owner_db.scalar(select(Student).where(Student.tenant_id == tid, Student.admission_no == "CS-2025-002"))
    assert st.is_adult is True and str(st.date_of_birth) == "2006-07-22"
    g = list(owner_db.execute(select(Guardian.full_name, Guardian.phone, GuardianStudent.relationship)
                              .join(GuardianStudent, GuardianStudent.guardian_id == Guardian.id).where(GuardianStudent.student_id == st.id)))
    assert sorted(x[0] for x in g) == ["Kalyani Devi", "Raghu Ram"]
    assert ("Kalyani Devi", "+917000012345", "mother") in g
    s1 = owner_db.scalar(select(Student).where(Student.tenant_id == tid, Student.admission_no == "CS-2025-001"))
    assert str(s1.date_of_birth) == "2006-03-14"  # Excel date cell
    amt = owner_db.scalar(select(func.sum(OpeningBalance.amount_minor)).where(OpeningBalance.project_id == uuid.UUID(pid)))
    assert amt == 1500000 + 750025
    dispatch_tenant(tid)  # finance posts the opening balances
    rec = m.post(f"{BASE}/projects/{pid}/reconcile").json()
    assert rec["balanced"] is True and rec["opening_balance_ledger_minor"] == 1500000 + 750025
    # college-c has no migration.delta: a second file after execution is refused
    r = _upload(m, pid, "more.json", (FIX / "college_guardians.json").read_bytes(), "application/json")
    assert r.status_code == 403


def test_cancel_at_batch_boundary_and_bad_inputs(login, owner_db):
    from aakshara.modules.tenancy.models import Tenant

    tid = _tid(owner_db, "school-b")
    m = login("migration@school-b.example")
    owner = login("owner@school-b.example")
    pid = m.post(f"{BASE}/projects", json={"name": "Cancel me", "source_system": "legacy_school_erp_csv"}).json()["id"]

    # malformed / disallowed archives and unparsable files are rejected before staging
    assert _upload(m, pid, "bad.zip", b"PK\x03\x04" + b"\x00garbage" * 20, "application/zip").status_code == 422
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("students.csv", (FIX / "legacy_school_erp.csv").read_text())
        zf.writestr("payload.exe", "MZ")
    r = _upload(m, pid, "mixed.zip", buf.getvalue(), "application/zip")
    assert r.status_code == 422 and r.json()["error"]["code"] == "archive_member_not_allowed"
    r = _upload(m, pid, "ragged.csv", b"Adm No,Student Name\nX1,A,B,C\n", "text/csv")
    assert r.status_code == 422 and r.json()["error"]["code"] == "file_malformed"
    r = _upload(m, pid, "evil.json", b'{"not": "a list"}', "application/json")
    assert r.status_code == 422
    assert m.get(f"{BASE}/projects/{pid}").json()["status"] == "draft"
    bad_map = m.post(f"{BASE}/projects/{pid}/mappings", json={"rules": {"source_id": "x", "fields": {"admission_no": {"from": "x", "transform": ["eval"]}}}})
    assert bad_map.status_code == 422

    # a zip of a valid CSV is accepted
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("export/students.csv", (FIX / "legacy_school_erp.csv").read_text())
    assert _upload(m, pid, "export.zip", buf.getvalue(), "application/zip").status_code == 201
    _dry_run(m, tid, pid)
    assert owner.post(f"{BASE}/projects/{pid}/approve", json={}).status_code == 200
    j1 = _execute(m, tid, pid, batch_size=1, max_batches=1)
    _run(tid, j1)
    j2 = _execute(m, tid, pid, batch_size=1)
    assert m.post(f"{BASE}/projects/{pid}/execute", json={}).json()["error"]["code"] == "migration_busy"
    assert m.post(f"{BASE}/projects/{pid}/cancel").status_code == 200
    _run(tid, j2)
    assert _job(m, j2)["status"] == "cancelled"
    assert m.get(f"{BASE}/projects/{pid}").json()["status"] == "cancelled"
    owner_db.expire_all()
    assert owner_db.scalar(select(Tenant.migration_mode).where(Tenant.id == tid)) is False


def test_migration_permissions(login):
    t = login("teacher@school-a.example")
    assert t.get(f"{BASE}/projects").status_code == 403
    s = login("studio@school-a.example")
    assert s.post(f"{BASE}/projects", json={"name": "x" * 5, "source_system": "college_sheet"}).status_code == 403


@pytest.mark.parametrize("raw,expected", [("₹12,500.00", 1250000), ("1,250", 125000), ("Rs. 99.5", 9950), ("", 0)])
def test_money_and_date_transforms(raw, expected):
    from aakshara.modules.migration.engine import _apply

    assert _apply("money_inr_to_minor", raw, {}) == expected
    assert _apply("date_dmy", "05/08/2013", {}) == "2013-08-05"
