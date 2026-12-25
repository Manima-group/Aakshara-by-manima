"""W1 finance + documents: ledger invariants, counter, cheques, refunds, Flex, reconciliation, receipts, Studio, T-02."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from aakshara.core.clock import institution_today

ACC = "accounts@school-a.example"


def _q(owner_db, sql, **kw):
    owner_db.rollback()
    return owner_db.execute(text(sql), kw)


def _tid(owner_db, slug):
    return _q(owner_db, "SELECT id FROM tenant WHERE slug=:s", s=slug).scalar()


def _dispatch(tid):
    from aakshara.core.outbox import dispatch_tenant

    while dispatch_tenant(tid):
        pass


def _student(owner_db, slug, n=0):
    return str(_q(owner_db, "SELECT s.id FROM student s JOIN tenant t ON t.id=s.tenant_id WHERE t.slug=:s "
                            "ORDER BY s.admission_no OFFSET :n LIMIT 1", s=slug, n=n).scalar())


def _emit(owner_db, tid, topic, payload):
    owner_db.rollback()
    owner_db.execute(text("INSERT INTO outbox_event (id, tenant_id, topic, dedupe_key, payload, status, attempts, "
                          "available_at, created_at) VALUES (:i, :t, :tp, :k, CAST(:p AS json), 'pending', 0, now(), now())"),
                     {"i": uuid.uuid4(), "t": tid, "tp": topic, "k": uuid.uuid4().hex, "p": json.dumps(payload)})
    owner_db.commit()
    _dispatch(tid)


def _invoice(s, sid, amount, head="TUITION"):
    r = s.post("/api/v1/finance/invoices", json={"student_id": sid, "lines": [{"fee_head": head, "amount_minor": amount,
                                                                              "description": "Test fee"}]})
    assert r.status_code == 201, r.text
    return r.json()


# ------------------------------------------------------------------------------------------ ledger invariants
def test_unbalanced_journal_rejected_and_lines_append_only(login, owner_db):
    a = login(ACC)
    r = a.post("/api/v1/finance/ledger/journal-requests", json={"memo": "bad", "lines": [
        {"account": "1110", "debit_minor": 100}, {"account": "4150", "credit_minor": 90}]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "unbalanced_journal"
    tid = _tid(owner_db, "school-a")
    jid = uuid.uuid4()
    owner_db.execute(text("INSERT INTO journal (id, tenant_id, created_at, ref, entry_date, period, memo, source_type) "
                          "VALUES (:j, :t, now(), :r, CURRENT_DATE, 'FY', 'x', 'manual')"), {"j": jid, "t": tid, "r": f"t:{jid}"})
    owner_db.execute(text("INSERT INTO journal_line (id, tenant_id, created_at, journal_id, account_code, debit_minor, credit_minor, currency)"
                          " VALUES (:i, :t, now(), :j, '1110', 100, 0, 'INR')"), {"i": uuid.uuid4(), "t": tid, "j": jid})
    with pytest.raises(Exception, match="does not balance"):
        owner_db.commit()
    owner_db.rollback()
    with pytest.raises(Exception, match="append-only|append only"):
        owner_db.execute(text("UPDATE journal_line SET debit_minor = debit_minor + 1 WHERE debit_minor > 0 "
                              "AND id = (SELECT id FROM journal_line WHERE debit_minor > 0 LIMIT 1)"))
    owner_db.rollback()
    # maker-checker manual journal
    m = a.post("/api/v1/finance/ledger/journal-requests", json={"memo": "Bank charges", "lines": [
        {"account": "5100", "debit_minor": 500}, {"account": "1110", "credit_minor": 500}]}).json()
    assert a.post(f"/api/v1/finance/ledger/journal-requests/{m['id']}/approve").json()["error"]["code"] == "self_approval"
    o = login("owner@school-a.example")
    assert o.post(f"/api/v1/finance/ledger/journal-requests/{m['id']}/approve").json()["status"] == "posted"
    tb = a.get("/api/v1/finance/ledger/trial-balance").json()
    assert tb["balanced"] is True
    csv = a.get("/api/v1/finance/ledger/export/tally")
    assert csv.status_code == 200 and csv.text.startswith("Date,Voucher No")


# ------------------------------------------------------------------------------------------ counter + cheques
def test_split_tender_shift_and_cheque_bounce(login, owner_db):
    sid = _student(owner_db, "school-a", 3)
    a = login(ACC)
    inv = _invoice(a, sid, 500000)
    line = inv["lines"][0]["id"]
    c = login("cashier@school-a.example")
    r = c.post("/api/v1/finance/collections", json={"student_id": sid, "tenders": [{"mode": "cash", "amount_minor": 100}]},
               headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 409 and r.json()["error"]["code"] == "shift_not_open"
    shift = c.post("/api/v1/finance/shifts", json={"opening_float_minor": 10000}).json()
    key = uuid.uuid4().hex
    body = {"student_id": sid, "tenders": [{"mode": "cash", "amount_minor": 100000},
                                           {"mode": "transfer", "amount_minor": 50000, "reference": "UTR123"}],
            "allocations": [{"invoice_line_id": line, "amount_minor": 150000}]}
    r = c.post("/api/v1/finance/collections", json=body, headers={"Idempotency-Key": key})
    assert r.status_code == 201, r.text
    pays = r.json()["payments"]
    assert len(pays) == 2 and all(p["receipt"]["number"] for p in pays)
    assert c.post("/api/v1/finance/collections", json=body, headers={"Idempotency-Key": key}).json() == r.json()
    # over-allocation refused (allocations never exceed collectible)
    r = c.post("/api/v1/finance/collections", json={**body, "allocations": [{"invoice_line_id": line, "amount_minor": 400000}],
                                                     "tenders": [{"mode": "cash", "amount_minor": 400000}]},
               headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 422 and r.json()["error"]["code"] == "allocation_exceeds_due"
    # cheque: pending clearance -> no receipt; clear -> receipt; bounce -> reversed and dues reopen
    r = c.post("/api/v1/finance/collections", json={"student_id": sid, "tenders": [
        {"mode": "cheque", "amount_minor": 200000, "reference": "CHQ-0001"}],
        "allocations": [{"invoice_line_id": line, "amount_minor": 200000}]}, headers={"Idempotency-Key": uuid.uuid4().hex})
    chq = r.json()["payments"][0]
    assert chq["status"] == "pending_clearance" and chq["receipt"] is None
    assert c.post(f"/api/v1/finance/payments/{chq['payment_id']}/clear-cheque").status_code == 403
    due_before = a.get(f"/api/v1/finance/students/{sid}/balance").json()["due_minor"]
    cl = a.post(f"/api/v1/finance/payments/{chq['payment_id']}/clear-cheque").json()
    assert cl["receipt"]["number"]
    assert a.get(f"/api/v1/finance/students/{sid}/balance").json()["due_minor"] == due_before - 200000
    b = a.post(f"/api/v1/finance/payments/{chq['payment_id']}/bounce-cheque", json={"reason": "Insufficient funds"}).json()
    assert b["status"] == "reversed"
    assert a.get(f"/api/v1/finance/students/{sid}/balance").json()["due_minor"] == due_before
    rc = a.get(f"/api/v1/receipts/{cl['receipt']['id']}").json()
    assert rc["financial_status"] == "reversed"
    # shift close with variance; cashier cannot self-approve
    closed = c.post(f"/api/v1/finance/shifts/{shift['id']}/close", json={"counted_cash_minor": 109900}).json()
    assert closed["variance_minor"] == -100
    assert a.post(f"/api/v1/finance/shifts/{shift['id']}/approve").json()["status"] == "approved"


# ------------------------------------------------------------------------------------------ refunds
def test_refund_cap_and_maker_checker(login, owner_db):
    a = login(ACC)
    row = _q(owner_db, "SELECT p.id, al.invoice_line_id, al.amount_minor FROM payment p JOIN payment_allocation al "
                       "ON al.payment_id=p.id JOIN tenant t ON t.id=p.tenant_id WHERE t.slug='school-a' "
                       "AND p.provider_payment_id LIKE 'sbx_seed_%' AND p.refunded_minor=0 LIMIT 1").first()
    base = {"payment_id": str(row.id), "invoice_line_id": str(row.invoice_line_id), "reason": "Withdrawal"}
    r = a.post("/api/v1/finance/refunds", json={**base, "amount_minor": row.amount_minor + 1})
    assert r.status_code == 422 and r.json()["error"]["code"] == "refund_exceeds_refundable"
    rf = a.post("/api/v1/finance/refunds", json={**base, "amount_minor": 100000}).json()
    r = a.post(f"/api/v1/finance/refunds/{rf['id']}/approve", json={"version": rf["version"]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "self_approval"
    p = login("principal@school-a.example")
    assert p.post(f"/api/v1/finance/refunds/{rf['id']}/approve", json={"version": 99}).json()["error"]["code"] == "stale_version"
    done = p.post(f"/api/v1/finance/refunds/{rf['id']}/approve", json={"version": rf["version"]}).json()
    assert done["status"] == "succeeded" and done["acknowledgement_no"].startswith("REF-")
    assert _q(owner_db, "SELECT count(*) FROM journal WHERE ref=:r", r=f"refund:{rf['id']}").scalar() == 1
    assert _q(owner_db, "SELECT count(*) FROM document_issue WHERE source_key=:k AND doc_type='refund_ack' AND status='issued'",
              k=f"refund:{rf['id']}").scalar() == 1
    r = a.post("/api/v1/finance/refunds", json={**base, "amount_minor": row.amount_minor - 100000 + 1})
    assert r.status_code == 422


# ------------------------------------------------------------------------------------------ Flex
def test_flex_plan_spec_example(login, owner_db):
    sid = _student(owner_db, "school-a", 5)
    a = login(ACC)
    inv = _invoice(a, sid, 12_000_000)
    plan = a.post("/api/v1/finance/flex/plans", json={"invoice_id": inv["id"], "deposit_minor": 2_000_000, "count": 10,
                                                      "first_due": "2027-01-10"}).json()
    assert [i["amount_minor"] for i in plan["installments"]] == [2_000_000] + [1_000_000] * 10
    tid = _tid(owner_db, "school-a")
    for inst in plan["installments"][:2]:
        o = a.post("/api/v1/finance/orders", json={"student_id": sid, "installment_id": inst["id"]},
                   headers={"Idempotency-Key": uuid.uuid4().hex}).json()
        assert o["amount_minor"] == inst["amount_minor"]
        assert a.post(f"/api/v1/finance/orders/{o['id']}/sandbox-complete", json={}).status_code == 200
        _dispatch(tid)
    got = a.get(f"/api/v1/finance/flex/plans/{plan['id']}").json()
    assert (got["paid_minor"], got["due_minor"]) == (3_000_000, 9_000_000)
    inv2 = _invoice(a, sid, 1_000_001)
    p2 = a.post("/api/v1/finance/flex/plans", json={"invoice_id": inv2["id"], "deposit_minor": 0, "count": 3,
                                                    "first_due": "2027-01-10"}).json()
    assert [i["amount_minor"] for i in p2["installments"]] == [333333, 333333, 333335]


def test_credit_and_mandates_gated(login, owner_db):
    a = login(ACC)
    sid = _student(owner_db, "school-a", 0)
    r = a.post("/api/v1/finance/credit/applications", json={"student_id": sid, "lender": "x", "amount_minor": 100})
    assert r.status_code == 403 and r.json()["error"]["code"] == "feature_not_enabled"
    r = a.post(f"/api/v1/finance/flex/plans/{uuid.uuid4()}/mandates", json={"kind": "enach", "max_amount_minor": 100})
    assert r.status_code == 403


# ------------------------------------------------------------------------------------------ concessions / quotations
def test_concession_maker_checker_and_quotation_expiry(login, owner_db):
    sid = _student(owner_db, "school-a", 6)
    a = login(ACC)
    inv = _invoice(a, sid, 300000)
    c = a.post("/api/v1/finance/concessions", json={"invoice_line_id": inv["lines"][0]["id"], "kind": "sibling",
                                                    "amount_minor": 50000, "reason": "Sibling discount"}).json()
    assert a.post(f"/api/v1/finance/concessions/{c['id']}/decide", json={"approve": True}).status_code == 409
    p = login("principal@school-a.example")
    assert p.post(f"/api/v1/finance/concessions/{c['id']}/decide", json={"approve": True}).json()["status"] == "approved"
    assert a.get(f"/api/v1/finance/invoices/{inv['id']}").json()["lines"][0]["collectible_minor"] == 250000
    v = a.get("/api/v1/finance/fee-templates").json()[0]["versions"][0]
    q = a.post("/api/v1/finance/quotations", json={"template_version_id": v["id"], "applicant_ref": "APP-77"}).json()
    owner_db.rollback()
    owner_db.execute(text("UPDATE fee_quotation SET expires_at = now() - interval '1 day' WHERE id=:i"), {"i": q["id"]})
    owner_db.commit()
    r = a.post(f"/api/v1/finance/quotations/{q['id']}/accept")
    assert r.status_code == 409 and r.json()["error"]["code"] == "quotation_expired"


# ------------------------------------------------------------------------------------------ reconciliation
def test_settlement_dedupe_variance_and_bank_suspense(login, owner_db):
    a = login(ACC)
    pid = _q(owner_db, "SELECT provider_payment_id, amount_minor FROM payment WHERE provider_payment_id='sbx_seed_school-a_1'").first()
    item = {"settlement_ref": "SET-001", "provider_account": "sandbox-school-a", "gross_minor": pid.amount_minor,
            "fee_minor": 100, "tax_minor": 18, "settled_on": "2026-07-01",
            "payments": [{"provider_payment_id": pid.provider_payment_id, "amount_minor": pid.amount_minor}]}
    r1 = a.post("/api/v1/finance/settlements/import", json={"items": [item]}).json()
    r2 = a.post("/api/v1/finance/settlements/import", json={"items": [item]}).json()
    assert r1["imported"] == ["SET-001"] and r2["duplicates"] == ["SET-001"]
    var = a.get("/api/v1/finance/reconciliation/variance").json()
    assert next(s for s in var["settlements"] if s["settlement_ref"] == "SET-001")["variance_minor"] == 0
    b = a.post("/api/v1/finance/bank-lines/import", json={"items": [{"bank_ref": "NEFT-9", "amount_minor": 70000,
                                                                     "value_date": "2026-07-02"}]}).json()
    assert a.get("/api/v1/finance/reconciliation/variance").json()["suspense"]
    m = a.post(f"/api/v1/finance/bank-lines/{b['imported'][0]['id']}/match", json={"student_id": _student(owner_db, "school-a", 7)})
    assert m.status_code == 200 and m.json()["receipt"]["number"]


def test_period_close_and_reopen_needs_second_person(login, owner_db):
    tid = _tid(owner_db, "school-a")
    pid = uuid.uuid4()
    owner_db.execute(text("INSERT INTO fiscal_period (id, tenant_id, created_at, code, start_date, end_date, status, checklist) "
                          "VALUES (:i, :t, now(), 'FY2023-24', '2023-04-01', '2024-03-31', 'open', '{}')"), {"i": pid, "t": tid})
    owner_db.commit()
    a = login(ACC)
    p = a.post(f"/api/v1/finance/periods/{pid}/close", json={}).json()
    assert p["status"] == "closed" and "trial_balance_balanced" in p["checklist"]
    until = (institution_today() + timedelta(days=3)).isoformat()
    assert a.post(f"/api/v1/finance/periods/{pid}/reopen", json={"until": until, "reason": "fix"}).status_code == 409
    o = login("owner@school-a.example")
    assert o.post(f"/api/v1/finance/periods/{pid}/reopen", json={"until": until, "reason": "Audit fix"}).json()["reopen_until"] == until


# ------------------------------------------------------------------------------------------ outbox contracts
def test_outbox_finance_handlers(login, owner_db):
    tid = _tid(owner_db, "school-a")
    sid = _student(owner_db, "school-a", 8)
    for _ in range(2):
        _emit(owner_db, tid, "finance.charge_requested", {"student_id": sid, "fee_head": "TRANSPORT", "amount_minor": 120000,
                                                          "source_key": "transport:route7:2026-07", "module": "campus"})
    assert _q(owner_db, "SELECT count(*) FROM fee_invoice WHERE tenant_id=:t AND source='charge' AND student_id=:s",
              t=tid, s=sid).scalar() == 1
    before_out = _q(owner_db, "SELECT count(*) FROM outbox_event WHERE tenant_id=:t", t=tid).scalar()
    _emit(owner_db, tid, "migration.opening_balance", {"student_id": sid, "amount_minor": 45000, "source_key": "legacy:1",
                                                       "as_of": "2026-06-01"})
    inv = _q(owner_db, "SELECT id, provenance FROM fee_invoice WHERE tenant_id=:t AND source='migration' AND student_id=:s",
             t=tid, s=sid).first()
    assert inv.provenance["provenance"] == "migration"
    assert _q(owner_db, "SELECT count(*) FROM receipt WHERE student_id=:s AND created_at > now() - interval '1 minute'", s=sid).scalar() == 0
    assert _q(owner_db, "SELECT count(*) FROM outbox_event WHERE tenant_id=:t", t=tid).scalar() == before_out + 1  # only itself
    _emit(owner_db, tid, "finance.payroll_posting_requested", {"run_ref": "2026-07", "gross_minor": 9_000_000})
    assert _q(owner_db, "SELECT count(*) FROM journal WHERE ref='payroll:2026-07'").scalar() == 1
    _emit(owner_db, tid, "admissions.fee_due", {"applicant_ref": "APP-1", "source_key": "adm:APP-1",
                                                "lines": [{"fee_head": "ADMISSION", "amount_minor": 1_000_000}]})
    assert _q(owner_db, "SELECT count(*) FROM fee_invoice WHERE applicant_ref='APP-1'").scalar() == 1


# ------------------------------------------------------------------------------------------ receipts / verify / SEC-09
def test_guardian_receipt_access_only_own_child_and_verify(login, owner_db, app):
    from fastapi.testclient import TestClient

    g = login("parent@school-a.example")
    mine = g.get("/api/v1/receipts").json()["items"]
    assert mine
    pdf = g.get(f"/api/v1/receipts/{mine[0]['id']}/pdf").json()
    assert pdf["url"] and pdf["expires_in"] <= 300 and len(pdf["checksum"]) == 64
    kids = [s["student_id"] for s in g.get("/api/v1/finance/guardian/fee-summary").json()["students"]]
    foreign = _q(owner_db, "SELECT r.id FROM receipt r JOIN tenant t ON t.id=r.tenant_id WHERE t.slug='school-a' "
                           "AND NOT (r.student_id = ANY(:k)) LIMIT 1", k=[uuid.UUID(k) for k in kids]).scalar()
    assert g.get(f"/api/v1/receipts/{foreign}/pdf").status_code == 404
    other_tenant = _q(owner_db, "SELECT r.id FROM receipt r JOIN tenant t ON t.id=r.tenant_id WHERE t.slug='school-b' LIMIT 1").scalar()
    assert login(ACC).get(f"/api/v1/receipts/{other_tenant}").status_code == 404
    token = _q(owner_db, "SELECT verification_token FROM receipt WHERE id=:i", i=mine[0]["id"]).scalar()
    v = TestClient(app).get(f"/api/v1/verify/{token}").json()
    assert v["valid"] is True and set(v) == {"valid", "status", "document_type", "number", "issued_on", "institution"}
    assert TestClient(app).get("/api/v1/verify/not-a-token").status_code == 404


def test_reprint_marked_copy_and_receipt_immutable(login, owner_db):
    a = login(ACC)
    r = a.get("/api/v1/receipts").json()["items"][0]
    first = a.post(f"/api/v1/receipts/{r['id']}/print", json={}).json()
    second = a.post(f"/api/v1/receipts/{r['id']}/print", json={}).json()
    assert (first["copy_kind"], second["copy_kind"]) == ("original" if r["print_count"] == 0 else "duplicate", "duplicate")
    assert second["checksum"] != a.get(f"/api/v1/receipts/{r['id']}/pdf").json()["checksum"]
    owner_db.rollback()
    with pytest.raises(Exception, match="immutable"):
        owner_db.execute(text("UPDATE receipt SET amount_minor = amount_minor + 1 WHERE id=:i"), {"i": r["id"]})
    owner_db.rollback()
    with pytest.raises(Exception, match="never deleted"):
        owner_db.execute(text("DELETE FROM receipt WHERE id=:i"), {"i": r["id"]})
    owner_db.rollback()
    corr = a.post(f"/api/v1/receipts/{r['id']}/correct", json={"reason": "Name spelling"}).json()
    assert corr["corrects_receipt_id"] == r["id"] and corr["number"] != r["number"]
    assert a.get(f"/api/v1/receipts/{r['id']}").json()["financial_status"] == "superseded"


def test_delivery_failure_never_touches_payment(login, owner_db):
    tid = _tid(owner_db, "school-a")
    a = login(ACC)
    r = a.get("/api/v1/receipts").json()["items"][-1]
    # receipts go to the family on record (V4-29.09.01): give the student's guardian a sandbox-failing email
    gid = _q(owner_db, "SELECT gs.guardian_id FROM guardian_student gs JOIN receipt r ON r.student_id = gs.student_id "
                       "WHERE r.id=:r AND gs.verified AND gs.can_view LIMIT 1", r=r["id"]).scalar()
    old = _q(owner_db, "SELECT email, phone FROM guardian WHERE id=:g", g=gid).one()
    owner_db.execute(text("UPDATE guardian SET email='fail@example.test', phone='+919800000001' WHERE id=:g"), {"g": gid})
    owner_db.commit()
    d = a.post(f"/api/v1/receipts/{r['id']}/send", json={"channel": "email", "recipient_id": str(gid)}).json()
    ok = a.post(f"/api/v1/receipts/{r['id']}/send", json={"channel": "whatsapp", "recipient": "+919800000001"}).json()
    assert d["recipient"].startswith("f***@")
    for _ in range(4):
        owner_db.rollback()
        owner_db.execute(text("UPDATE outbox_event SET available_at = now() WHERE tenant_id=:t AND status='pending'"), {"t": tid})
        owner_db.commit()
        _dispatch(tid)
    ds = {x["id"]: x for x in a.get(f"/api/v1/receipts/{r['id']}/deliveries").json()}
    assert ds[d["id"]]["status"] == "retry_exhausted" and ds[d["id"]]["attempts"] == 3
    assert ds[ok["id"]]["status"] == "sent"
    assert a.get(f"/api/v1/receipts/{r['id']}").json()["financial_status"] == "valid"
    owner_db.rollback()
    owner_db.execute(text("UPDATE guardian SET email=:e, phone=:p WHERE id=:g"), {"e": old[0], "p": old[1], "g": gid})
    owner_db.commit()


# ------------------------------------------------------------------------------------------ Document Studio
def test_new_template_does_not_change_old_receipt(login, owner_db):
    tid = _tid(owner_db, "school-a")
    _dispatch(tid)
    a = login(ACC)
    old = a.get("/api/v1/receipts").json()["items"][-1]
    old_full = a.get(f"/api/v1/receipts/{old['id']}").json()
    old_pdf = a.get(f"/api/v1/receipts/{old['id']}/pdf").json()
    tpl = next(t for t in a.get("/api/v1/documents/templates").json() if t["doc_type"] == "fee_receipt")
    schema = {"page": "A4", "blocks": [{"type": "heading", "text": "NEW LAYOUT 2027"}, {"type": "table", "rows_path": "lines"},
                                       {"type": "qr", "caption": "Verify"}]}
    bad = a.post(f"/api/v1/documents/templates/{tpl['id']}/versions", json={"schema": {"blocks": [{"type": "text", "text": "<script>"}]}})
    assert bad.status_code == 422
    v = a.post(f"/api/v1/documents/templates/{tpl['id']}/versions", json={"schema": schema}).json()
    assert a.post(f"/api/v1/documents/template-versions/{v['id']}/approve").json()["error"]["code"] == "self_approval"
    p = login("owner@school-a.example")
    assert p.post(f"/api/v1/documents/template-versions/{v['id']}/approve").json()["status"] == "approved"
    assert p.post(f"/api/v1/documents/template-versions/{v['id']}/publish").json()["status"] == "published"
    assert a.get(f"/api/v1/documents/template-versions/{v['id']}/preview").content[:4] == b"%PDF"
    after = a.get(f"/api/v1/receipts/{old['id']}").json()
    assert after["snapshot"] == old_full["snapshot"] and after["template_version_id"] == old_full["template_version_id"]
    assert a.get(f"/api/v1/receipts/{old['id']}/pdf").json()["checksum"] == old_pdf["checksum"]
    sid = _student(owner_db, "school-a", 9)
    _invoice(a, sid, 1000)
    c = login("cashier@school-a.example")
    c.post("/api/v1/finance/shifts", json={})
    res = c.post("/api/v1/finance/collections", json={"student_id": sid, "tenders": [{"mode": "cash", "amount_minor": 1000}]},
                 headers={"Idempotency-Key": uuid.uuid4().hex}).json()
    new = a.get(f"/api/v1/receipts/{res['payments'][0]['receipt']['id']}").json()
    assert new["template_version_id"] == v["id"]


def test_document_issue_approval_revoke_and_bulk_retry(login, owner_db, app):
    from fastapi.testclient import TestClient

    tid = _tid(owner_db, "school-a")
    p = login("principal@school-a.example")
    sid = _student(owner_db, "school-a", 2)
    di = p.post("/api/v1/documents/issues", json={"doc_type": "bonafide", "subject_id": sid, "data": {"purpose": "Passport"}}).json()
    assert di["status"] == "pending"
    assert p.post(f"/api/v1/documents/issues/{di['id']}/approve").status_code == 409
    o = login("owner@school-a.example")
    done = o.post(f"/api/v1/documents/issues/{di['id']}/approve").json()
    assert done["status"] == "issued" and done["number"].startswith("BON/")
    _dispatch(tid)
    assert p.get(f"/api/v1/documents/issues/{di['id']}/pdf").json()["url"]
    token = _q(owner_db, "SELECT verification_token FROM document_issue WHERE id=:i", i=di["id"]).scalar()
    p.post(f"/api/v1/documents/issues/{di['id']}/revoke", json={"reason": "Issued in error"})
    assert TestClient(app).get(f"/api/v1/verify/{token}").json()["valid"] is False
    r = p.post("/api/v1/documents/issues", json={"doc_type": "report_card", "subject_id": sid})
    assert r.status_code == 409 and r.json()["error"]["code"] == "results_not_published"
    a = login(ACC)
    job = a.post("/api/v1/documents/jobs", json={"doc_type": "hall_ticket", "subject_ids": [
        _student(owner_db, "school-a", 0), _student(owner_db, "school-a", 1), str(uuid.uuid4())]}).json()
    _dispatch(tid)
    j = a.get(f"/api/v1/documents/jobs/{job['id']}").json()
    assert j["result"] == {"succeeded": 2, "failed": 1}
    a.post(f"/api/v1/documents/jobs/{job['id']}/retry")
    _dispatch(tid)
    j = a.get(f"/api/v1/documents/jobs/{job['id']}").json()
    assert sorted(i["attempts"] for i in j["items"]) == [1, 1, 2]
    _emit(owner_db, tid, "documents.issue_requested", {"doc_type": "payslip", "subject_type": "employee",
                                                      "subject_id": str(uuid.uuid4()), "source_key": "payslip:2026-07:e1",
                                                      "auto_issue": True})
    # an employee document needs a real employee record (issued payslips are covered in test_w4_people)
    assert _q(owner_db, "SELECT status FROM document_issue WHERE source_key='payslip:2026-07:e1'").scalar() is None


# ------------------------------------------------------------------------------------------ T-02 feature off
def test_t02_disable_pay_blocks_new_orders_keeps_callbacks_and_refunds(login, owner_db, app):
    from fastapi.testclient import TestClient

    from aakshara.modules.finance.providers import SandboxProvider, resolve_secret

    tid = _tid(owner_db, "school-b")
    g = login("parent@school-b.example")
    kid = next(s for s in g.get("/api/v1/finance/guardian/fee-summary").json()["students"] if s["can_pay"] and s["open_lines"])
    order = g.post("/api/v1/finance/orders", json={"student_id": kid["student_id"]},
                   headers={"Idempotency-Key": uuid.uuid4().hex}).json()

    def change(mode):
        o = login("owner@manima.example", portal="platform")
        t = next(t for t in o.get("/api/v1/platform/tenants").json() if t["slug"] == "school-b")
        pv = o.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes/preview",
                    json={"changes": [{"feature_key": "finance.pay", "mode": mode}], "expected_version": t["config_version"]}).json()
        r = o.post(f"/api/v1/platform/tenants/{t['id']}/entitlement-changes", json={"preview_id": pv["preview_id"], "reason": "T-02 feature off test"})
        assert r.status_code == 200, (pv, r.text)
        if r.json()["status"] == "pending_approval":
            login("approver@manima.example", portal="platform").post(f"/api/v1/platform/entitlement-changes/{pv['preview_id']}/approve")
        return pv

    pv = change("off")
    try:
        assert pv["impacts"]["open_obligations"].get("finance.pay", {}).get("pending_orders", 0) >= 1
        r = g.post("/api/v1/finance/orders", json={"student_id": kid["student_id"]}, headers={"Idempotency-Key": uuid.uuid4().hex})
        assert r.status_code == 403 and r.json()["error"]["code"] == "feature_not_enabled"
        assert g.get(f"/api/v1/finance/orders/{order['id']}").status_code == 200  # history preserved
        raw = json.dumps({"id": f"evt_{uuid.uuid4().hex[:10]}", "type": "payment.captured", "data": {
            "order_ref": order["number"], "payment_id": f"sbx_{order['number']}", "amount_minor": order["amount_minor"],
            "currency": "INR"}}).encode()
        sig = SandboxProvider.sign(resolve_secret("sandbox", "sandbox-school-b", None), raw)
        assert TestClient(app).post("/api/v1/webhooks/payments/sandbox/sandbox-school-b", content=raw,
                                    headers={"X-Aakshara-Signature": sig}).status_code == 200
        _dispatch(tid)
        assert g.get(f"/api/v1/finance/orders/{order['id']}").json()["status"] == "paid"
        a = login("accounts@school-b.example")
        pay = _q(owner_db, "SELECT p.id, al.invoice_line_id FROM payment p JOIN payment_allocation al ON al.payment_id=p.id "
                           "WHERE p.order_id=:o LIMIT 1", o=order["id"]).first()
        rf = a.post("/api/v1/finance/refunds", json={"payment_id": str(pay.id), "invoice_line_id": str(pay.invoice_line_id),
                                                     "amount_minor": 100, "reason": "Excess"})
        assert rf.status_code == 201, rf.text
        assert g.get("/api/v1/receipts").status_code == 200
    finally:
        change("inherit")
    assert isinstance(datetime.now(), datetime)


# ------------------------------------------------------------------------------------------ T-05
def test_t05_partial_refund_before_settlement_balances_and_single_receipt(login, owner_db):
    """T-05: partial refund while settlement lags: balances stay correct, no duplicate receipt, journals balance."""
    sid = _student(owner_db, "school-a", 11)
    tid = _tid(owner_db, "school-a")
    a = login(ACC)
    inv = _invoice(a, sid, 5_000_000)
    line_id = inv["lines"][0]["id"]
    o = a.post("/api/v1/finance/orders", json={"student_id": sid, "invoice_line_ids": [line_id]},
               headers={"Idempotency-Key": uuid.uuid4().hex}).json()
    assert o["amount_minor"] == 5_000_000
    assert a.post(f"/api/v1/finance/orders/{o['id']}/sandbox-complete", json={}).status_code == 200
    _dispatch(tid)
    pay = _q(owner_db, "SELECT p.id, p.provider_payment_id FROM payment p JOIN payment_allocation al ON al.payment_id = p.id "
                       "WHERE al.invoice_line_id = :l", l=line_id).first()
    assert pay is not None
    receipts = lambda: _q(owner_db, "SELECT count(*) FROM receipt WHERE payment_id = :p", p=pay.id).scalar()  # noqa: E731
    assert receipts() == 1

    # partial refund (maker-checker) before the provider settlement arrives
    rf = a.post("/api/v1/finance/refunds", json={"payment_id": str(pay.id), "invoice_line_id": line_id,
                                                  "amount_minor": 2_000_000, "reason": "Partial withdrawal"}).json()
    done = login("principal@school-a.example").post(f"/api/v1/finance/refunds/{rf['id']}/approve",
                                                    json={"version": rf["version"]}).json()
    assert done["status"] == "succeeded"
    ln = next(x for x in a.get(f"/api/v1/finance/invoices/{inv['id']}").json()["lines"] if x["id"] == line_id)
    # paid is net of refunds; a refunded portion is not re-billed to the guardian (no phantom dues), so
    # amount = net paid + refunded + concession + collectible
    assert (ln["paid_minor"], ln["refunded_minor"], ln["collectible_minor"]) == (3_000_000, 2_000_000, 0)
    assert ln["amount_minor"] == ln["paid_minor"] + ln["refunded_minor"] + ln["concession_minor"] + ln["collectible_minor"]
    assert receipts() == 1  # a refund issues an acknowledgement, never a second fee receipt

    # settlement lands later (gross of the original capture, provider fee deducted), imported twice
    item = {"settlement_ref": f"SET-T05-{pay.id.hex[:8]}", "provider_account": "sandbox-school-a",
            "gross_minor": 5_000_000, "fee_minor": 1_000, "tax_minor": 180, "settled_on": "2026-12-20",
            "payments": [{"provider_payment_id": pay.provider_payment_id, "amount_minor": 5_000_000}]}
    assert a.post("/api/v1/finance/settlements/import", json={"items": [item]}).json()["imported"] == [item["settlement_ref"]]
    assert a.post("/api/v1/finance/settlements/import", json={"items": [item]}).json()["duplicates"] == [item["settlement_ref"]]
    var = a.get("/api/v1/finance/reconciliation/variance").json()
    assert next(s for s in var["settlements"] if s["settlement_ref"] == item["settlement_ref"])["variance_minor"] == 0
    assert receipts() == 1
    # every journal in the tenant still balances
    unbalanced = _q(owner_db, "SELECT count(*) FROM (SELECT j.id FROM journal j JOIN journal_line l ON l.journal_id = j.id "
                              "WHERE j.tenant_id = :t GROUP BY j.id HAVING sum(l.debit_minor) <> sum(l.credit_minor)) x",
                    t=tid).scalar()
    assert unbalanced == 0
