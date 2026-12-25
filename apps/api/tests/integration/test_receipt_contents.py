"""Receipt contents (V4-13.01.01-07, D-DOC-04): one collection across tuition, transport and exam fees gives one
receipt with the institution name, receipt number, the learner and class, the academic year, each fee head with its
amount, the total in words, an A4 print, thermal print only when that feature is on, and an emailed copy to the family
on record. Synthetic data only."""
from __future__ import annotations

import uuid

from sqlalchemy import text

from aakshara.db import scoped_session
from aakshara.modules.documents.models import Receipt
from aakshara.modules.documents.receipts import render_receipt_bytes
from aakshara.modules.documents.renderer import DEFAULT_RECEIPT_SCHEMA

from .test_w1_finance import ACC
from .w4_support import tenant_id

HEADS = [("TUITION", "Tuition fee", 1500000), ("TRANSPORT", "Transport fee", 300000), ("EXAM", "Exam / library", 200000)]


def _publish_standard_layout(login):
    """Publish the standard receipt layout (other tests publish trimmed layouts for the same institution)."""
    a, o = login(ACC), login("owner@school-a.example")
    tpl = next(t for t in a.get("/api/v1/documents/templates").json() if t["doc_type"] == "fee_receipt")
    v = a.post(f"/api/v1/documents/templates/{tpl['id']}/versions", json={"schema": DEFAULT_RECEIPT_SCHEMA}).json()
    assert o.post(f"/api/v1/documents/template-versions/{v['id']}/approve").json()["status"] == "approved"
    assert o.post(f"/api/v1/documents/template-versions/{v['id']}/publish").json()["status"] == "published"


def test_receipt_shows_institution_learner_class_year_and_each_fee_head(login, owner_db):
    tid = tenant_id(owner_db, "school-a")
    _publish_standard_layout(login)
    # a Class 8-A learner (synthetic) who has a verified guardian email on record
    sid, cls, year = owner_db.execute(text(
        "SELECT s.id::text, sec.name, y.code FROM student s JOIN enrollment e ON e.student_id=s.id AND e.status='active' "
        "JOIN section sec ON sec.id=e.section_id JOIN academic_year y ON y.id=e.academic_year_id AND y.status='active' "
        "JOIN guardian_student gs ON gs.student_id=s.id JOIN guardian g ON g.id=gs.guardian_id "
        "WHERE s.tenant_id=:t AND sec.name LIKE '%8%' AND g.email IS NOT NULL AND gs.verified "
        "ORDER BY s.admission_no DESC LIMIT 1"), {"t": tid}).one()
    owner_db.rollback()
    a = login(ACC)
    inv = a.post("/api/v1/finance/invoices", json={"student_id": sid, "lines": [
        {"fee_head": h, "amount_minor": amt, "description": d} for h, d, amt in HEADS]})
    assert inv.status_code == 201, inv.text
    total = sum(x[2] for x in HEADS)
    c = login("cashier@school-a.example")
    shift = c.post("/api/v1/finance/shifts", json={"opening_float_minor": 0}).json()
    try:
        res = c.post("/api/v1/finance/collections", json={
            "student_id": sid, "tenders": [{"mode": "cash", "amount_minor": total}],
            "allocations": [{"invoice_line_id": ln["id"], "amount_minor": ln["amount_minor"]} for ln in inv.json()["lines"]]},
            headers={"Idempotency-Key": uuid.uuid4().hex})
        assert res.status_code == 201, res.text
    finally:
        c.post(f"/api/v1/finance/shifts/{shift['id']}/close", json={"counted_cash_minor": total})
    rid = res.json()["payments"][0]["receipt"]["id"]
    r = a.get(f"/api/v1/receipts/{rid}").json()
    snap = r["snapshot"]
    assert snap["institution"]["name"] == "Sri Vidya School A (Demo)"
    assert r["number"].startswith("SA/") and snap["document"]["title"] == "Fee Receipt"
    assert snap["student"]["class"] == cls and snap["academic_year"] == year  # year was blank before D-DOC-04
    assert sorted((ln["fee_head"], ln["amount_minor"]) for ln in snap["lines"]) == sorted((h, amt) for h, _, amt in HEADS)
    assert "Twenty Thousand" in snap["payment"]["amount_words"]

    with scoped_session(tenant_id=tid) as db:
        pdf = render_receipt_bytes(db, db.get(Receipt, uuid.UUID(rid)))
    assert pdf.startswith(b"%PDF")
    for needle in (b"Sri Vidya School A", r["number"].encode(), cls.encode(), year.encode(), b"INR 20,000", b"Tuition fee",
                   b"Transport fee", b"Exam / library"):
        assert needle in pdf, needle

    assert a.get(f"/api/v1/receipts/{rid}/pdf").json()["url"]
    assert a.post(f"/api/v1/receipts/{rid}/print", json={"layout": "A4"}).json()["copy_kind"] == "original"
    thermal = a.post(f"/api/v1/receipts/{rid}/print", json={"layout": "80mm"})
    assert thermal.status_code == 403 and thermal.json()["error"]["details"]["feature"] == "documents.thermal"
    owner_db.rollback()
    gid = owner_db.execute(text("SELECT g.id::text FROM guardian g JOIN guardian_student gs ON gs.guardian_id=g.id "
                                "WHERE gs.student_id=:s AND g.email IS NOT NULL AND gs.verified LIMIT 1"),
                           {"s": sid}).scalar()
    owner_db.rollback()
    sent = a.post(f"/api/v1/receipts/{rid}/send", json={"channel": "email", "recipient_id": gid})
    assert sent.status_code == 202 and sent.json()["job_id"], sent.text
