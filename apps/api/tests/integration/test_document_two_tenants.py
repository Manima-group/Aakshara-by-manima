"""Two institutions, two receipt layouts (V4-13.05.03): each institution's published template is used only for its
own receipts, one institution cannot read or preview the other's template, and a long student name still renders.
Synthetic data only."""
from __future__ import annotations

import uuid

from sqlalchemy import text

from .test_w1_finance import _dispatch, _invoice, _student, _tid

D = "/api/v1/documents"


def _publish(login, slug, heading):
    a = login(f"accounts@{slug}.example")
    o = login(f"owner@{slug}.example")
    got = a.get(f"{D}/templates")
    assert got.status_code == 200, got.text
    tpl = next(t for t in got.json() if t["doc_type"] == "fee_receipt")
    schema = {"page": "A4", "blocks": [{"type": "heading", "text": heading}, {"type": "fields", "paths": ["student.name"]},
                                       {"type": "table", "rows_path": "lines"}, {"type": "total"},
                                       {"type": "qr", "caption": "Verify"}, {"type": "signature"}]}
    v = a.post(f"{D}/templates/{tpl['id']}/versions", json={"schema": schema}).json()
    assert o.post(f"{D}/template-versions/{v['id']}/approve").json()["status"] == "approved"
    assert o.post(f"{D}/template-versions/{v['id']}/publish").json()["status"] == "published"
    return a, v["id"]


def _collect(login, owner_db, slug, a, n=0):
    sid = _student(owner_db, slug, n)
    _invoice(a, sid, 1500)
    c = login(f"cashier@{slug}.example")
    shift = c.post("/api/v1/finance/shifts", json={"opening_float_minor": 0}).json()
    res = c.post("/api/v1/finance/collections", json={"student_id": sid, "tenders": [{"mode": "cash", "amount_minor": 1500}]},
                 headers={"Idempotency-Key": uuid.uuid4().hex})
    assert res.status_code == 201, res.text
    c.post(f"/api/v1/finance/shifts/{shift['id']}/close", json={"counted_cash_minor": 1500})
    return sid, res.json()["payments"][0]["receipt"]["id"]


def test_each_institution_uses_only_its_own_published_receipt_template(login, owner_db):
    a_acc, va = _publish(login, "school-a", "SCHOOL A LAYOUT")
    b_acc, vb = _publish(login, "college-c", "COLLEGE C LAYOUT")
    assert va != vb
    # a student with a very long name (wraps rather than being cut off)
    sid_a = _student(owner_db, "school-a", 11)
    first = "Venkata Satya Sai Lakshmi Narasimha Subrahmanya Bhaskara Rama Chandra Mouli Varaprasada"
    last = "Rao Chakravarthula"
    long = f"{first} {last}"
    owner_db.execute(text("UPDATE student SET first_name = :f, last_name = :l WHERE id = :s"),
                     {"f": first, "l": last, "s": sid_a})
    owner_db.commit()
    _, ra = _collect(login, owner_db, "school-a", a_acc, 11)
    _, rb = _collect(login, owner_db, "college-c", b_acc, 2)
    for slug in ("school-a", "college-c"):
        _dispatch(_tid(owner_db, slug))
    ga, gb = a_acc.get(f"/api/v1/receipts/{ra}").json(), b_acc.get(f"/api/v1/receipts/{rb}").json()
    assert ga["template_version_id"] == va and gb["template_version_id"] == vb
    assert ga["snapshot"]["student"]["name"] == long
    pdf = a_acc.get(f"/api/v1/receipts/{ra}/pdf").json()
    assert pdf["url"] and len(pdf["checksum"]) == 64
    # neither institution can see or preview the other's template or receipt
    assert a_acc.get(f"{D}/template-versions/{vb}/preview").status_code == 404
    assert b_acc.get(f"{D}/template-versions/{va}/preview").status_code == 404
    assert all(t.get("id") != vb for t in a_acc.get(f"{D}/templates").json())
    assert a_acc.get(f"/api/v1/receipts/{rb}").status_code == 404
    rv = owner_db.execute(text("SELECT renderer_version FROM receipt WHERE id = :r"), {"r": ra}).scalar()
    assert rv == "rl-2"
