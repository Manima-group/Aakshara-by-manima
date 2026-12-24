"""Modules that request governed documents send what the document service accepts (hall tickets, payslips,
course and internship certificates). Before 2026-12-24 these requests were rejected and dead-lettered."""
from __future__ import annotations

from sqlalchemy import text

from tests.integration.test_w1_finance import _dispatch


def test_internship_completion_issues_certificate(login, owner_db):
    tid = owner_db.execute(text("SELECT id FROM tenant WHERE slug = 'college-c'")).scalar()
    student = str(owner_db.execute(text("SELECT id FROM student WHERE tenant_id = :t ORDER BY admission_no LIMIT 1"),
                                   {"t": tid}).scalar())
    p = login("placements@college-c.example", mfa=False)
    r = p.post("/api/v1/career/internships", json={"student_id": student, "organisation": "Synthetic Labs Pvt Ltd",
                                                   "start_date": "2026-06-01", "end_date": "2026-07-31"})
    assert r.status_code == 201, r.text
    iid = r.json()["id"]
    done = p.post(f"/api/v1/career/internships/{iid}/complete", json={"employer_feedback": "Reliable"})
    assert done.status_code == 200 and done.json()["certificate"] == "requested", done.text
    _dispatch(tid)
    owner_db.expire_all()
    doc = owner_db.execute(text("SELECT status, doc_type, data FROM document_issue WHERE source_key = :k"),
                           {"k": f"internship:{iid}"}).one()
    assert doc.doc_type == "internship_certificate" and doc.status == "pending"  # needs approval before issue
    assert doc.data["organisation"] == "Synthetic Labs Pvt Ltd"
