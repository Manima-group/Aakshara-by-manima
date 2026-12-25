"""Migration Centre screen: project detail carries mapping, job history, issue counts and names. Synthetic data."""
from __future__ import annotations

import uuid
from pathlib import Path

from sqlalchemy import select

FIX = Path(__file__).resolve().parent.parent / "fixtures" / "migration"
BASE = "/api/v1/migration"


def test_project_detail_for_screen(login, owner_db):
    from aakshara.modules.migration.engine import run_job
    from aakshara.modules.tenancy.models import Tenant

    tid = owner_db.scalar(select(Tenant.id).where(Tenant.slug == "school-a"))
    m = login("migration@school-a.example")
    pid = m.post(f"{BASE}/projects", json={"name": "Screen check", "source_system": "legacy_school_erp_csv"}).json()["id"]
    up = m.c.post(f"{BASE}/projects/{pid}/files", files={"file": ("s.csv", (FIX / "legacy_school_erp.csv").read_bytes(), "text/csv")},
                  data={"batch_label": "initial"}, headers={"X-CSRF-Token": m.csrf})
    assert up.status_code == 201, up.text
    started = m.post(f"{BASE}/projects/{pid}/dry-run")
    assert started.status_code == 202, started.text
    job = started.json()["job_id"]
    run_job(tid, uuid.UUID(job))

    d = m.get(f"{BASE}/projects/{pid}").json()
    assert d["status"] == "dry_run_done" and d["requested_by_me"] is True and d["requester"]
    assert d["mapping"]["version_no"] == 1 and "admission_no" in d["mapping"]["rules"]["fields"]
    assert d["jobs"][0]["kind"] == "dry_run" and d["jobs"][0]["status"] == "succeeded"
    assert d["issue_counts"].get("error", 0) >= 1 and d["reconciliation"] is None

    o = login("owner@school-a.example")
    row = next(p for p in o.get(f"{BASE}/projects").json() if p["id"] == pid)
    assert row["requested_by_me"] is False and row["requester"] == d["requester"]
    assert m.post(f"{BASE}/projects/{pid}/cancel").json()["status"] == "cancelled"
