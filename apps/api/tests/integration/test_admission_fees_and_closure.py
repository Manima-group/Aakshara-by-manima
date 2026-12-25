"""Admission fees and closing an application (V4-06.02.06): the application fee becomes an applicant invoice (public
and staff entry), moves to the student's account on admission, a cancellation tells finance exactly what was paid and
what is unpaid, and original documents are recorded as returned. Synthetic data only."""
from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import text

from .test_w1_finance import _dispatch
from .test_w2_admissions import _ids, _pool, _section, _staff_app

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def _no(db, app_id):
    return db.execute(text("SELECT application_no FROM adm_application WHERE id = :a"), {"a": app_id}).scalar()


def test_application_fee_invoice_moves_to_student_and_cancellation_details(login, app, owner_db):
    p = login("principal@school-a.example")
    o = login("owner@school-a.example")
    tid, _, _ = _ids(owner_db, "school-a")
    pool = _pool(p, owner_db, capacity=3, fee=60000)
    # public submission
    c = TestClient(app)
    r = c.post("/api/v1/public/applications", json={
        "tenant_slug": "school-a", "seat_pool_id": pool, "student_first_name": "Feeya", "student_last_name": "Test",
        "contact_email": "feeya.parent@example.org", "guardian_name": "F Test", "consent": True,
        "captcha_token": "sandbox-pass", "submit": True})
    assert r.status_code == 201, r.text
    pub_no = r.json()["application_no"]
    # staff entry raises the fee too
    a2 = _staff_app(p, pool, "Staffy")
    _dispatch(tid)
    assert owner_db.execute(text("SELECT count(*) FROM outbox_event WHERE topic = 'admissions.fee_due' AND "
                                 "status <> 'done'")).scalar() == 0  # consumed, nothing failed or dead-lettered
    for no in (pub_no, _no(owner_db, a2)):
        inv = owner_db.execute(text("""SELECT i.source, i.student_id, sum(l.amount_minor) FROM fee_invoice i
            JOIN fee_invoice_line l ON l.invoice_id = i.id WHERE i.applicant_ref = :n GROUP BY i.id"""), {"n": no}).all()
        assert len(inv) == 1 and inv[0][0] == "admission" and inv[0][1] is None and inv[0][2] == 60000
    _dispatch(tid)
    assert owner_db.execute(text("SELECT count(*) FROM fee_invoice WHERE applicant_ref = :n"), {"n": pub_no}).scalar() == 1

    # the staff applicant is admitted: the application fee now sits on the student's account
    assert p.post(f"/api/v1/admissions/applications/{a2}/reserve").status_code == 200
    off = p.post(f"/api/v1/admissions/applications/{a2}/offers").json()["id"]
    assert o.post(f"/api/v1/admissions/offers/{off}/approve").status_code == 200
    assert p.post(f"/api/v1/admissions/offers/{off}/respond", json={"accept": True}).status_code == 200
    sec = str(_section(owner_db, tid, "Class 7-A"))
    conv = p.post(f"/api/v1/admissions/applications/{a2}/convert", json={"section_id": sec, "admission_no": "SVA-FEE-0001"})
    assert conv.status_code == 200, conv.text
    sid = conv.json()["student_id"]
    got = owner_db.execute(text("""SELECT i.student_id::text, l.student_id::text FROM fee_invoice i
        JOIN fee_invoice_line l ON l.invoice_id = i.id WHERE i.applicant_ref = :n"""), {"n": _no(owner_db, a2)}).one()
    assert got == (sid, sid)
    due = login("accounts@school-a.example").get(f"/api/v1/finance/students/{sid}/balance").json()["due_minor"]
    assert due >= 60000

    # the public applicant withdraws: finance gets the invoice, paid and unpaid amounts; documents are returned
    pub_id = owner_db.execute(text("SELECT id FROM adm_application WHERE application_no = :n"), {"n": pub_no}).scalar()
    up = p.c.post(f"/api/v1/admissions/applications/{pub_id}/documents", data={"doc_type": "transfer_certificate"},
                  files={"file": ("tc.pdf", PDF, "application/pdf")}, headers={"X-CSRF-Token": p.csrf})
    assert up.status_code == 201, up.text
    doc = up.json()["id"]
    early = p.post(f"/api/v1/admissions/documents/{doc}/return", json={"note": "Handed back"})
    assert early.status_code == 409 and early.json()["error"]["code"] == "application_open"
    cn = p.post(f"/api/v1/admissions/applications/{pub_id}/cancel", json={"reason": "Family moved to another city"})
    assert cn.status_code == 200, cn.text
    assert cn.json()["paid_minor"] == 0 and cn.json()["documents_to_return"] == 1
    ev = owner_db.execute(text("SELECT payload FROM outbox_event WHERE topic = 'admissions.refund_requested' AND "
                               "dedupe_key = :k"), {"k": f"cancel:{pub_id}"}).scalar()
    assert ev["application_no"] == pub_no and ev["unpaid_minor"] == 60000 and ev["amount_minor"] == 0
    assert [i["number"] for i in ev["invoices"]] and ev["invoices"][0]["unpaid_minor"] == 60000
    _dispatch(tid)
    item, title = owner_db.execute(text("SELECT payload, title FROM work_item WHERE source_topic = 'admissions.refund_requested' AND "
                                 "payload->>'application_id' = :a"), {"a": str(pub_id)}).one()
    assert item["unpaid_minor"] == 60000 and "cancel unpaid admission fees" in title and pub_no in title
    assert login("teacher@school-a.example").post(f"/api/v1/admissions/documents/{doc}/return",
                                                   json={"note": "x y z"}).status_code == 403
    ret = p.post(f"/api/v1/admissions/documents/{doc}/return", json={"note": "Original TC handed to guardian, signed"})
    assert ret.status_code == 200 and ret.json()["review_status"] == "returned"
    assert p.post(f"/api/v1/admissions/documents/{doc}/return", json={"note": "again"}).json()["duplicate"] is True
    assert owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action = 'application.document_returned' AND "
                                 "target_id = :d"), {"d": doc}).scalar() == 1


def test_seat_deposit_is_held_not_income_and_listed_for_refund(login, owner_db):
    p = login("principal@school-a.example")
    o = login("owner@school-a.example")
    tid, yid, cid = _ids(owner_db, "school-a")
    grade = owner_db.execute(text("SELECT id FROM grade WHERE tenant_id=:t AND code='C7'"), {"t": tid}).scalar()
    r = p.post("/api/v1/admissions/seat-pools", json={"academic_year_id": str(yid), "campus_id": str(cid),
                                                      "grade_id": str(grade), "capacity": 2, "deposit_minor": 250000,
                                                      "category": "general"})
    assert r.status_code == 201, r.text
    pool = r.json()["id"]
    a = _staff_app(p, pool, "Depositta")
    assert p.post(f"/api/v1/admissions/applications/{a}/reserve").status_code == 200
    off = p.post(f"/api/v1/admissions/applications/{a}/offers").json()["id"]
    assert o.post(f"/api/v1/admissions/offers/{off}/approve").status_code == 200
    assert p.post(f"/api/v1/admissions/offers/{off}/respond", json={"accept": True}).status_code == 200
    _dispatch(tid)
    no = _no(owner_db, a)
    inv = owner_db.execute(text("SELECT id, journal_id FROM fee_invoice WHERE applicant_ref = :n"), {"n": no}).all()
    assert len(inv) == 1  # deposit only (this pool has no application fee)
    credit = owner_db.execute(text("SELECT account_code FROM journal_line WHERE journal_id = :j AND credit_minor > 0"),
                              {"j": inv[0][1]}).scalars().all()
    assert credit == ["2300"]  # held as a liability, not booked as income
    cn = p.post(f"/api/v1/admissions/applications/{a}/cancel", json={"reason": "Family chose a nearer school"})
    assert cn.status_code == 200
    ev = owner_db.execute(text("SELECT payload FROM outbox_event WHERE topic = 'admissions.refund_requested' AND "
                               "dedupe_key = :k"), {"k": f"cancel:{a}"}).scalar()
    assert ev["unpaid_minor"] == 250000 and len(ev["invoices"]) == 1
    row = owner_db.execute(text("SELECT reserved, filled FROM adm_seat_pool WHERE id = :p"), {"p": pool}).one()
    assert tuple(row) == (0, 0)  # seat released on cancellation
