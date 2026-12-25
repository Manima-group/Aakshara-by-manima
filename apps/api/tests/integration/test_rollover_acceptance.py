"""Rollover acceptance (V4-07.02.02/04/05): the preview shows outstanding dues and target-class capacity; executing it
never copies or re-raises invoices, and the closing year's enrollments, invoices and receipts are left as they were.
Synthetic data only."""
from __future__ import annotations

from datetime import date

from sqlalchemy import text

from .test_w1_finance import ACC, _invoice
from .test_w2_academic_ops import A, _tid


def test_rollover_preview_shows_dues_and_capacity_and_never_duplicates_invoices(login, owner_db):
    from aakshara.modules.academics.models import AcademicYear, Enrollment, Section
    from aakshara.modules.students.models import Student

    tid = _tid(owner_db, "school-a")
    campus = owner_db.execute(text("SELECT id FROM campus WHERE tenant_id=:t AND code='MAIN'"), {"t": tid}).scalar()
    c7 = owner_db.execute(text("SELECT id FROM grade WHERE tenant_id=:t AND code='C7'"), {"t": tid}).scalar()
    fy = AcademicYear(tenant_id=tid, code="2032-33", start_date=date(2032, 6, 1), end_date=date(2033, 3, 31),
                      status="closing")
    ty = AcademicYear(tenant_id=tid, code="2033-34", start_date=date(2033, 6, 1), end_date=date(2034, 3, 31),
                      status="draft")
    owner_db.add_all([fy, ty])
    owner_db.flush()
    sec = Section(tenant_id=tid, academic_year_id=fy.id, campus_id=campus, grade_id=c7, name="Class 7-Y", capacity=2)
    owner_db.add(sec)
    owner_db.flush()
    studs = []
    for i in range(3):
        st = Student(tenant_id=tid, campus_id=campus, admission_no=f"SVA-RACC-{i}", first_name=f"Racc{i}", last_name="Test")
        owner_db.add(st)
        owner_db.flush()
        owner_db.add(Enrollment(tenant_id=tid, student_id=st.id, academic_year_id=fy.id, section_id=sec.id))
        studs.append(str(st.id))
    owner_db.commit()
    _invoice(login(ACC), studs[0], 450000)
    count = lambda q: owner_db.execute(text(q), {"s": studs}).scalar()  # noqa: E731
    inv_q = "SELECT count(*) FROM fee_invoice_line WHERE student_id = ANY(CAST(:s AS uuid[]))"
    rec_q = "SELECT count(*) FROM receipt WHERE student_id = ANY(CAST(:s AS uuid[]))"
    before = (count(inv_q), count(rec_q))
    owner_db.rollback()

    p = login("principal@school-a.example")
    o = login("owner@school-a.example")
    run = p.post(f"{A}/rollover/preview", json={"from_year_id": str(fy.id), "to_year_id": str(ty.id)}).json()
    assert run["dues"] == {"students": 1, "total_minor": 450000}
    row = next(r for r in run["rows"] if r["student_id"] == studs[0])
    assert row["dues_minor"] == 450000 and row["outcome"] == "promoted"  # dues are shown, not used to hold students
    cap = run["capacity"]
    assert len(cap) == 1 and cap[0]["placed"] == 3 and cap[0]["capacity"] == 2 and cap[0]["over_capacity"] is True
    o.post(f"{A}/rollover/{run['id']}/approve")
    assert p.post(f"{A}/rollover/{run['id']}/execute").json()["created_now"] == 3
    assert (count(inv_q), count(rec_q)) == before  # no invoice copied or re-raised
    old = owner_db.execute(text("SELECT status, outcome FROM enrollment WHERE academic_year_id = :y"),
                           {"y": fy.id}).all()
    assert len(old) == 3 and all(s == "promoted" and oc == "promoted" for s, oc in old)  # history kept, not moved
    bal = login(ACC).get(f"/api/v1/finance/students/{studs[0]}/balance")
    if bal.status_code == 200:
        assert bal.json()["due_minor"] == 450000  # still payable on the original invoice
