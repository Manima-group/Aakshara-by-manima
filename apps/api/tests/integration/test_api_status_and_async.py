"""V4-29.01.06 status classes share one error envelope; V4-29.09.01 receipt send targets the family on record and
returns 202 + job_id; V4-29.13.04 async jobs return 202 + job_id and are polled within the tenant."""
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.integration.w4_support import set_features

ACC = "accounts@school-a.example"


def _envelope(r, status, code=None):
    assert r.status_code == status, r.text
    e = r.json()["error"]
    assert set(e) >= {"code", "message", "request_id"}, e
    if code:
        assert e["code"] == code, e
    assert "Traceback" not in r.text and "sqlalchemy" not in r.text.lower()
    return e


def test_status_code_classes_share_one_envelope(app, login):
    anon = TestClient(app)
    _envelope(anon.get("/api/v1/me"), 401)
    teacher = login("teacher@school-a.example")
    _envelope(teacher.get("/api/v1/finance/ledger/journals"), 403)
    a = login(ACC)
    _envelope(a.get(f"/api/v1/receipts/{uuid.uuid4()}"), 404)
    p = login("principal@school-a.example")
    sid = p.get("/api/v1/students", params={"limit": 1}).json()["items"][0]["id"]
    _envelope(p.c.patch(f"/api/v1/students/{sid}", json={"version": 999, "house": "Blue"},
                        headers={"X-CSRF-Token": p.csrf}), 409, "stale_version")
    e = _envelope(a.post(f"/api/v1/receipts/{uuid.uuid4()}/send", json={"channel": "fax", "recipient": "x"}), 422)
    assert e["code"] == "validation_failed" and any(f["field"] == "channel" for f in e["details"])
    codes = [anon.post("/api/v1/auth/password/forgot", json={"email": "accounts@school-b.example"}) for _ in range(7)]
    limited = next(r for r in codes if r.status_code == 429)
    _envelope(limited, 429, "rate_limited")
    assert int(limited.headers["Retry-After"]) > 0
    # 503 for an unavailable provider is proved in tests/security/test_sec16_clamav_protocol.py (scanner outage).


def test_receipt_send_goes_only_to_family_on_record(login, owner_db):
    a = login(ACC)
    owner_db.rollback()
    rid = owner_db.execute(text(
        "SELECT r.id FROM receipt r JOIN tenant t ON t.id=r.tenant_id JOIN guardian_student gs ON gs.student_id=r.student_id "
        "WHERE t.slug='school-a' AND gs.verified AND gs.can_view ORDER BY r.created_at LIMIT 1")).scalar()
    r = a.get(f"/api/v1/receipts/{rid}").json()
    links = owner_db.execute(text(
        "SELECT g.id, g.email, gs.verified, gs.can_view FROM guardian_student gs JOIN guardian g ON g.id=gs.guardian_id "
        "WHERE gs.student_id=:s"), {"s": r["student_id"]}).all()
    good = next(x for x in links if x.verified and x.can_view)
    if not good.email:
        owner_db.execute(text("UPDATE guardian SET email='family.synthetic@example.test' WHERE id=:g"), {"g": good.id})
        owner_db.commit()
    out = a.post(f"/api/v1/receipts/{r['id']}/send", json={"channel": "email", "recipient_id": str(good.id)})
    assert out.status_code == 202, out.text
    job = out.json()
    assert job["job_id"] and job["status"] == "queued" and "@" in job["recipient"] and "*" in job["recipient"]
    listed = {d["job_id"] for d in a.get(f"/api/v1/receipts/{r['id']}/deliveries").json()}
    assert job["job_id"] in listed
    # someone who is not this student's guardian, or a typed stranger's address, is refused
    other = owner_db.execute(text(
        "SELECT g.id FROM guardian g WHERE g.tenant_id=(SELECT tenant_id FROM receipt WHERE id=:r) AND g.id NOT IN "
        "(SELECT guardian_id FROM guardian_student WHERE student_id=:s) LIMIT 1"), {"r": r["id"], "s": r["student_id"]}).scalar()
    bad = a.post(f"/api/v1/receipts/{r['id']}/send", json={"channel": "email", "recipient_id": str(other)})
    _envelope(bad, 422, "recipient_not_linked")
    _envelope(a.post(f"/api/v1/receipts/{r['id']}/send", json={"channel": "email", "recipient": "stranger@example.test"}),
              422, "recipient_not_linked")
    _envelope(a.post(f"/api/v1/receipts/{r['id']}/send", json={"channel": "email"}), 422)
    # another institution's accounts user cannot send (or see) this receipt
    _envelope(login("accounts@school-b.example").post(f"/api/v1/receipts/{r['id']}/send",
                                                      json={"channel": "email", "recipient_id": str(good.id)}), 404)


def test_async_jobs_return_202_job_id_and_tenant_scoped_status(login):
    a = login(ACC)
    students = [s["id"] for s in login("principal@school-a.example").get("/api/v1/students", params={"limit": 2}).json()["items"]]
    r = a.post("/api/v1/documents/jobs", json={"doc_type": "hall_ticket", "subject_ids": students})
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["job_id"] == job["id"] and {"status", "progress", "total", "error_summary"} <= set(job)
    assert a.get(f"/api/v1/documents/jobs/{job['job_id']}").json()["job_id"] == job["job_id"]
    # polling is scoped: another institution cannot read this job
    set_features(login, "school-b", {"documents.bulk": "on"}, reason="Scoped polling test")
    try:
        other = login("accounts@school-b.example").get(f"/api/v1/documents/jobs/{job['job_id']}")
        assert other.status_code == 404, other.text
    finally:
        set_features(login, "school-b", {"documents.bulk": "inherit"}, reason="Scoped polling test done")


def test_capabilities_list_permitted_actions_for_the_ui(login):
    t = login("teacher@school-a.example").get("/api/v1/me/capabilities").json()
    a = login(ACC).get("/api/v1/me/capabilities").json()
    assert isinstance(t["config_version"], int) and t["config_version"] == a["config_version"]
    assert "finance.invoice.create" not in t["permissions"] and "finance.invoice.create" in a["permissions"]
    assert all(v["reason"] for v in a["features"].values())
