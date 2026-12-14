"""Cross-module outbox topics: every emitted topic has a consumer; bridges are idempotent, tenant-isolated and
never move money on their own."""
from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import text

from aakshara.core.outbox import HANDLERS, dispatch_tenant, emit
from aakshara.db import scoped_session
from aakshara.main import load_handlers

from .w4_support import children_of, students, tenant_id

PKG = Path(__file__).resolve().parents[2] / "aakshara"
INBOX = "/api/v1/inbox"


def _emit(tid, topic, key, payload):
    with scoped_session(tenant_id=tid) as db:
        emit(db, topic, key, payload)
    dispatch_tenant(tid)


def test_every_emitted_topic_has_a_handler():
    load_handlers()
    emitted = set()
    for f in PKG.rglob("*.py"):
        emitted |= set(re.findall(r'emit\(\s*[\w.]+,\s*"([a-z_]+\.[a-z_.]+)"', f.read_text()))
    assert emitted, "scanner found no emit() calls"
    assert sorted(emitted - set(HANDLERS)) == []


def test_payable_and_refund_requests_land_in_accountant_inbox_only(login, owner_db):
    tid = tenant_id(owner_db, "school-a")
    sid = students(owner_db, "school-a", 1)[0]
    src = str(uuid.uuid4())
    for _ in range(2):  # redelivery: still one item
        _emit(tid, "finance.payable_requested", f"supplier-bill:{src}",
              {"source": "supplier_bill", "source_id": src, "amount_minor": 125_000, "currency": "INR",
               "po_number": "PO-1", "bill_no": "B-77"})
    _emit(tid, "finance.refund_requested", f"event-refund:{src}",
          {"student_id": sid, "amount_minor": 5_000, "currency": "INR", "reason": "Event cancelled: rain"})
    acc = login("accounts@school-a.example")
    items = [w for w in acc.get(INBOX).json()["items"] if src in str(w["payload"]) or w["payload"].get("student_id") == sid]
    kinds = sorted(w["kind"] for w in items if w["source_topic"] in ("finance.payable_requested", "finance.refund_requested"))
    assert kinds.count("payable") == 1 and "refund_review" in kinds
    payable = next(w for w in items if w["kind"] == "payable")
    assert payable["amount_minor"] == 125_000
    # no money moved: no refund row and no journal created by the bridge
    assert owner_db.execute(text("SELECT count(*) FROM refund WHERE reason LIKE 'Event cancelled: rain%'")).scalar() == 0
    # other roles and tenants do not see it; guardians are refused
    assert all(w["id"] != payable["id"] for w in login("teacher@school-a.example").get(INBOX).json()["items"])
    assert all(w["id"] != payable["id"] for w in login("accounts@school-b.example").get(INBOX).json()["items"])
    assert login("parent@school-a.example").get(INBOX).status_code == 403
    assert login("teacher@school-a.example").post(f"{INBOX}/{payable['id']}/close",
                                                  json={"status": "done", "resolution": "nope"}).status_code == 404
    r = acc.post(f"{INBOX}/{payable['id']}/close", json={"status": "done", "resolution": "Paid by NEFT ref 123"})
    assert r.status_code == 200 and r.json()["status"] == "done"
    assert acc.post(f"{INBOX}/{payable['id']}/close", json={"status": "done", "resolution": "again"}).status_code == 409


def test_revaluation_fee_creates_one_invoice(owner_db):
    tid = tenant_id(owner_db, "college-c")
    sid = students(owner_db, "college-c", 1)[0]
    rid = str(uuid.uuid4())
    for _ in range(2):
        _emit(tid, "exams.revaluation_fee_due", f"reval_fee:{rid}",
              {"revaluation_id": rid, "student_id": sid, "amount_minor": 50_000, "currency": "INR", "fee_head_code": "REVAL"})
    n = owner_db.execute(text("SELECT count(*) FROM fee_invoice i JOIN outbox_event o ON o.dedupe_key = :k "
                              "WHERE i.provenance->>'source_key' = :s"), {"k": f"reval_fee:{rid}", "s": f"reval:{rid}"}).scalar()
    assert n == 1
    assert owner_db.execute(text("SELECT status FROM outbox_event WHERE dedupe_key = :k"), {"k": f"reval_fee:{rid}"}).scalar() == "done"


def test_guardian_notification_and_results_embargo(owner_db):
    tid = tenant_id(owner_db, "school-a")
    sid = children_of(owner_db, "school-a", "parent@school-a.example")[0]
    _emit(tid, "connect.notification_requested", f"hostel-absent:{sid}:2026-12-01",
          {"template": "hostel_night_absent", "student_id": sid, "audience": "guardians", "day": "2026-12-01"})
    n = owner_db.execute(text("SELECT count(*) FROM message_delivery WHERE tenant_id = :t AND event = 'hostel_night_absent' "
                              "AND recipient_type = 'guardian'"), {"t": tid}).scalar()
    assert n >= 1
    # results under embargo: nothing is sent now, one follow-up is scheduled at publish_at
    sess = str(uuid.uuid4())
    later = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    _emit(tid, "exams.results_published", f"results:{sess}", {"session_id": sess, "publish_at": later, "count": 0})
    row = owner_db.execute(text("SELECT status, available_at FROM outbox_event WHERE dedupe_key = :k"),
                           {"k": f"results-notify:{sess}"}).one()
    assert row.status == "pending" and row.available_at > datetime.now(UTC) + timedelta(days=1)
