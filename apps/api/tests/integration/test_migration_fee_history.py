"""Migration acceptance (V4-24.04.01, D-MIG-03): past receipts and refunds come over with their receipt references,
are validated (student in the import, unique number, real date, positive amount), never touch the ledger, and
reconciliation compares source and target counts, enrolments, opening balances, payments and refunds."""
from __future__ import annotations

from sqlalchemy import text

from .test_w5_migration import BASE, FIX, _dry_run, _execute, _job, _run, _tid, _upload


def test_fee_history_is_validated_imported_and_reconciled(login, owner_db):
    from aakshara.core.outbox import dispatch_tenant

    tid = _tid(owner_db, "school-a")
    m, owner = login("migration@school-a.example"), login("owner@school-a.example")
    pid = m.post(f"{BASE}/projects", json={"name": "Fee history 2026", "source_system": "legacy_school_erp_csv"}).json()["id"]
    assert _upload(m, pid, "students.csv", (FIX / "legacy_fee_students.csv").read_bytes(), "text/csv").json()["rows_staged"] == 2
    assert _upload(m, pid, "receipts.csv", (FIX / "legacy_fee_history.csv").read_bytes(), "text/csv").json()["rows_staged"] == 7

    res = _dry_run(m, tid, pid)
    fee = res["summary"]["fee_history"]
    assert (fee["create"], fee["error"], fee["duplicate"]) == (3, 3, 1), fee
    msgs = {i["message"] for i in m.get(f"{BASE}/projects/{pid}/issues").json()}
    assert {"This student is not in the import and was not migrated before", "Invalid calendar date",
            "Amount must be more than zero", "Duplicate receipt number in this import"} <= msgs
    owner_db.rollback()
    assert owner_db.execute(text("SELECT count(*) FROM migration_fee_history WHERE legacy_receipt_no LIKE 'OLD-9%'")).scalar() == 0

    assert owner.post(f"{BASE}/projects/{pid}/approve", json={"note": "Reviewed"}).status_code == 200
    j = _execute(m, tid, pid, batch_size=2)
    _run(tid, j)
    assert _job(m, j)["result"]["completed"] is True
    dispatch_tenant(tid)  # finance posts the opening balance

    rec = m.post(f"{BASE}/projects/{pid}/reconcile").json()
    fh = rec["fee_history"]
    assert (fh["source_payments"], fh["imported_payments"], fh["imported_payments_minor"]) == (2, 2, 3500000), fh
    assert (fh["source_refunds"], fh["imported_refunds_minor"]) == (1, 200000) and fh["missing_receipt_refs"] == []
    assert rec["expected_students"] == rec["mapped_students"] == rec["enrolled_students"] == 2
    assert rec["opening_balance_ledger_minor"] == 500000 and rec["balanced"] is True and rec["status"] == "balanced"

    # history is reference only: no payments, receipts or journals were created for the past receipts
    owner_db.rollback()
    sid = owner_db.execute(text("SELECT id FROM student WHERE admission_no='FH-2001' AND tenant_id=:t"), {"t": tid}).scalar()
    assert owner_db.execute(text("SELECT count(*) FROM payment WHERE student_id=:s"), {"s": sid}).scalar() == 0
    assert owner_db.execute(text("SELECT count(*) FROM receipt WHERE student_id=:s"), {"s": sid}).scalar() == 0

    # staff can look up the old receipt numbers; another institution cannot
    acc = login("accounts@school-a.example")
    hist = acc.get(f"/api/v1/students/{sid}/legacy-fee-history").json()
    assert [(h["legacy_receipt_no"], h["kind"], h["amount_minor"]) for h in hist["items"]] == [
        ("OLD-9002", "refund", 200000), ("OLD-9001", "payment", 1500000)]
    assert login("accounts@school-b.example").get(f"/api/v1/students/{sid}/legacy-fee-history").status_code == 404

    # a lost receipt reference shows as a variance, never as balanced
    owner_db.execute(text("DELETE FROM migration_fee_history WHERE legacy_receipt_no='OLD-9001' AND tenant_id=:t"), {"t": tid})
    owner_db.commit()
    bad = m.post(f"{BASE}/projects/{pid}/reconcile").json()
    assert bad["balanced"] is False and bad["fee_history"]["missing_receipt_refs"] == ["OLD-9001"]
    assert bad["fee_history"]["imported_payments_minor"] == 2000000

    # rerunning the import never duplicates history
    owner_db.rollback()
    before = owner_db.execute(text("SELECT count(*) FROM migration_fee_history WHERE project_id=:p"), {"p": pid}).scalar()
    from aakshara.db import scoped_session
    from aakshara.modules.migration import engine
    from aakshara.modules.migration.models import MigrationProject, StagingRow
    with scoped_session(tenant_id=tid) as db:
        p = db.get(MigrationProject, pid)
        r = db.query(StagingRow).filter(StagingRow.project_id == p.id, StagingRow.source_id == "OLD-9002").one()
        assert engine._import_fee_row(db, p, r, 99) == "skipped"
    owner_db.rollback()
    assert owner_db.execute(text("SELECT count(*) FROM migration_fee_history WHERE project_id=:p"), {"p": pid}).scalar() == before
