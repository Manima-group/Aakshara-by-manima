"""Runtime policy on disable (V4-32.16.04, D-DRAIN-01): switching a feature off cancels its queued jobs and
suppresses queued messages on that channel before they start, keeps the records readable, and a worker that picks up
work after the switch refuses to start it. Synthetic data only."""
from __future__ import annotations

import uuid

from sqlalchemy import text

from aakshara.core.outbox import dispatch_tenant
from aakshara.db import scoped_session
from aakshara.modules.communications import service as connect
from aakshara.modules.communications.models import MessageDelivery
from aakshara.modules.documents.service import run_bulk_job

from .w4_support import set_features, tenant_id

ACC = "accounts@school-a.example"


def _queued_email(tid, guardian_id) -> uuid.UUID:
    with scoped_session(tenant_id=tid) as db:
        d = MessageDelivery(tenant_id=tid, event="drain_test", recipient_type="guardian", recipient_id=guardian_id,
                            channel="email", template_key="drain_test", purpose="transactional", status="queued",
                            dedupe_key=f"drain-test:{uuid.uuid4()}")
        db.add(d)
        db.flush()
        return d.id


def test_disable_cancels_queued_jobs_and_messages_but_keeps_records(login, owner_db):
    tid = tenant_id(owner_db, "school-a")
    guardian = owner_db.execute(text("SELECT g.id FROM guardian g WHERE g.tenant_id=:t LIMIT 1"), {"t": tid}).scalar()
    owner_db.rollback()
    dispatch_tenant(tid)  # start from an empty queue
    a = login(ACC)
    students = [s["id"] for s in login("principal@school-a.example").get("/api/v1/students", params={"limit": 2}).json()["items"]]
    job = a.post("/api/v1/documents/jobs", json={"doc_type": "hall_ticket", "subject_ids": students})
    assert job.status_code == 202, job.text
    jid = job.json()["job_id"]
    queued_msg = _queued_email(tid, guardian)
    try:
        set_features(login, "school-a", {"documents.bulk": "off", "connect.email": "off"}, reason="Drain test switch off")
        dispatch_tenant(tid)  # entitlements.changed drains first; the job event then finds the job cancelled
        owner_db.rollback()
        st, note = owner_db.execute(text("SELECT status, error_summary FROM job WHERE id=:i"), {"i": jid}).one()
        assert st == "cancelled" and "switched off" in note
        assert owner_db.execute(text("SELECT count(*) FROM document_issue WHERE source_key LIKE :k"),
                                {"k": f"job:{jid}:%"}).scalar() == 0
        assert owner_db.execute(text("SELECT status, suppressed_reason FROM message_delivery WHERE id=:i"),
                                {"i": queued_msg}).one() == ("suppressed", "feature_disabled")
        assert owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action='entitlement.drained' AND target_id=:t "
                                     "AND created_at > now() - interval '5 minutes'"), {"t": str(tid)}).scalar() >= 1
        # a message queued after the switch is refused by the worker itself
        late = _queued_email(tid, guardian)
        with scoped_session(tenant_id=tid) as db:
            connect.deliver(db, tid, late)
        owner_db.rollback()
        assert owner_db.execute(text("SELECT status FROM message_delivery WHERE id=:i"), {"i": late}).scalar() == "suppressed"
        # and a job event replayed later does not restart the cancelled job
        with scoped_session(tenant_id=tid) as db:
            run_bulk_job(db, uuid.UUID(jid))
        owner_db.rollback()
        assert owner_db.execute(text("SELECT status FROM job WHERE id=:i"), {"i": jid}).scalar() == "cancelled"
        # records are kept (the job row above is retained, not deleted) and history features stay readable
        assert a.get("/api/v1/receipts").status_code == 200
        # new bulk work is refused while off
        assert a.post("/api/v1/documents/jobs", json={"doc_type": "hall_ticket", "subject_ids": students}).status_code == 403
    finally:
        set_features(login, "school-a", {"documents.bulk": "inherit", "connect.email": "inherit"}, reason="Drain test restore")
        dispatch_tenant(tid)
    # switching back on does not resurrect cancelled work: a new job is needed
    owner_db.rollback()
    assert owner_db.execute(text("SELECT status FROM job WHERE id=:i"), {"i": jid}).scalar() == "cancelled"
    assert a.get(f"/api/v1/documents/jobs/{jid}").json()["status"] == "cancelled"
