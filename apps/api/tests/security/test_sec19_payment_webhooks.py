"""SEC-19 / SEC-03: provider webhooks verified on the raw body, idempotent, amount-matched; server-derived amounts."""
from __future__ import annotations

import json
import threading
import uuid

from sqlalchemy import text

COUNT_TABLES = ("provider_event", "payment", "journal", "receipt", "outbox_event")


def _counts(owner_db, tid):
    owner_db.rollback()
    return {t: owner_db.execute(text(f"SELECT count(*) FROM {t} WHERE tenant_id = :t"), {"t": tid}).scalar()
            for t in COUNT_TABLES}


def _tid(owner_db, slug):
    owner_db.rollback()
    return owner_db.execute(text("SELECT id FROM tenant WHERE slug = :s"), {"s": slug}).scalar()


def _signed(account, body: dict, secret=None):
    from aakshara.modules.finance.providers import SandboxProvider, resolve_secret

    raw = json.dumps(body).encode()
    sig = SandboxProvider.sign(secret or resolve_secret("sandbox", account, None), raw)
    return raw, {"X-Aakshara-Signature": sig, "Content-Type": "application/json"}


def _event(order, *, amount=None, currency="INR", event_id=None, payment_id=None, kind="payment.captured"):
    return {"id": event_id or f"evt_{uuid.uuid4().hex[:12]}", "type": kind,
            "data": {"order_ref": order["number"], "payment_id": payment_id or f"sbx_pay_{order['number']}",
                     "amount_minor": order["amount_minor"] if amount is None else amount, "currency": currency}}


def _new_order(login, slug="school-a"):
    g = login(f"parent@{slug}.example")
    summ = g.get("/api/v1/finance/guardian/fee-summary").json()["students"]
    kid = next(s for s in summ if s["can_pay"] and s["open_lines"])
    line = kid["open_lines"][-1]
    r = g.post("/api/v1/finance/orders", json={"student_id": kid["student_id"], "invoice_line_ids": [line["id"]],
                                               "amount_minor": 1}, headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 201, r.text
    o = r.json()
    assert o["amount_minor"] == line["collectible_minor"]  # SEC-03: client amount ignored, server derives
    assert o["mode_label"].startswith("SANDBOX")
    return g, o


def _post(app, account, raw, headers):
    from fastapi.testclient import TestClient

    return TestClient(app).post(f"/api/v1/webhooks/payments/sandbox/{account}", content=raw, headers=headers)


def _dispatch(tid):
    from aakshara.core.outbox import dispatch_tenant

    while dispatch_tenant(tid):
        pass


def test_invalid_signature_writes_nothing(app, login, owner_db):
    tid = _tid(owner_db, "school-a")
    _, order = _new_order(login)
    before = _counts(owner_db, tid)
    raw, h = _signed("sandbox-school-a", _event(order), secret=b"wrong-secret")
    r = _post(app, "sandbox-school-a", raw, h)
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_signature"
    # tampered body with a once-valid signature
    raw2, h2 = _signed("sandbox-school-a", _event(order))
    r = _post(app, "sandbox-school-a", raw2.replace(b"payment.captured", b"payment.capturex"), h2)
    assert r.status_code == 401
    # unknown account and missing header
    assert _post(app, "no-such-account", raw2, h2).status_code == 401
    assert _post(app, "sandbox-school-a", raw2, {"Content-Type": "application/json"}).status_code == 401
    assert _counts(owner_db, tid) == before


def test_duplicate_and_concurrent_deliveries_post_once(app, login, owner_db):
    tid = _tid(owner_db, "school-a")
    g, order = _new_order(login)
    body = _event(order)
    raw, h = _signed("sandbox-school-a", body)
    for _ in range(5):
        assert _post(app, "sandbox-school-a", raw, h).status_code == 200
    # concurrent: same event + different event ids carrying the same provider payment id
    bodies = [body] * 3 + [_event(order, payment_id=body["data"]["payment_id"]) for _ in range(3)]
    errs = []

    def send(b):
        rr, hh = _signed("sandbox-school-a", b)
        resp = _post(app, "sandbox-school-a", rr, hh)
        if resp.status_code != 200:
            errs.append(resp.text)

    ts = [threading.Thread(target=send, args=(b,)) for b in bodies]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs
    th = [threading.Thread(target=_dispatch, args=(tid,)) for _ in range(3)]
    [t.start() for t in th]
    [t.join() for t in th]
    owner_db.rollback()
    pid = body["data"]["payment_id"]
    pays = owner_db.execute(text("SELECT id FROM payment WHERE provider_payment_id = :p"), {"p": pid}).scalars().all()
    assert len(pays) == 1
    assert owner_db.execute(text("SELECT count(*) FROM journal WHERE ref = :r"), {"r": f"pay:{pays[0]}"}).scalar() == 1
    assert owner_db.execute(text("SELECT count(*) FROM receipt WHERE payment_id = :p"), {"p": pays[0]}).scalar() == 1
    assert g.get(f"/api/v1/finance/orders/{order['id']}").json()["status"] == "paid"
    assert owner_db.execute(text("SELECT count(*) FROM provider_event WHERE tenant_id=:t AND external_event_id=:e"),
                            {"t": tid, "e": body["id"]}).scalar() == 1


def test_amount_or_currency_mismatch_is_flagged(app, login, owner_db):
    tid = _tid(owner_db, "school-a")
    _, order = _new_order(login)
    for ev in (_event(order, amount=order["amount_minor"] - 100), _event(order, currency="USD")):
        raw, h = _signed("sandbox-school-a", ev)
        assert _post(app, "sandbox-school-a", raw, h).status_code == 200
    _dispatch(tid)
    owner_db.rollback()
    rows = owner_db.execute(text("SELECT status, detail FROM provider_event WHERE tenant_id=:t AND payload->'raw'->'data'->>'order_ref'=:o"),
                            {"t": tid, "o": order["number"]}).all()
    assert len(rows) == 2 and all(r.status == "flagged" and "mismatch" in r.detail for r in rows)
    assert owner_db.execute(text("SELECT count(*) FROM payment WHERE order_id=:o"), {"o": order["id"]}).scalar() == 0


def test_migration_mode_parks_events(app, login, owner_db):
    tid = _tid(owner_db, "school-a")
    _, order = _new_order(login)
    owner_db.execute(text("UPDATE tenant SET migration_mode = true WHERE id = :t"), {"t": tid})
    owner_db.commit()
    try:
        ev = _event(order)
        raw, h = _signed("sandbox-school-a", ev)
        r = _post(app, "sandbox-school-a", raw, h)
        assert r.status_code == 200 and r.json()["status"] == "parked"
        _dispatch(tid)
        owner_db.rollback()
        assert owner_db.execute(text("SELECT status FROM provider_event WHERE external_event_id=:e"), {"e": ev["id"]}).scalar() == "parked"
        assert owner_db.execute(text("SELECT count(*) FROM payment WHERE order_id=:o"), {"o": order["id"]}).scalar() == 0
    finally:
        owner_db.execute(text("UPDATE tenant SET migration_mode = false WHERE id = :t"), {"t": tid})
        owner_db.commit()


def test_order_requires_idempotency_key_and_replays(login):
    g = login("parent@school-a.example")
    kid = next(s for s in g.get("/api/v1/finance/guardian/fee-summary").json()["students"] if s["open_lines"])
    body = {"student_id": kid["student_id"], "invoice_line_ids": [kid["open_lines"][0]["id"]]}
    r = g.post("/api/v1/finance/orders", json=body)
    assert r.status_code == 422 and r.json()["error"]["code"] == "idempotency_key_required"
    k = uuid.uuid4().hex
    a = g.post("/api/v1/finance/orders", json=body, headers={"Idempotency-Key": k}).json()
    b = g.post("/api/v1/finance/orders", json=body, headers={"Idempotency-Key": k}).json()
    assert a["id"] == b["id"]
    body2 = {**body, "channel": "qr"}
    assert g.post("/api/v1/finance/orders", json=body2, headers={"Idempotency-Key": k}).status_code == 409


def test_guardian_cannot_order_for_other_child(login, owner_db):
    g = login("parent@school-a.example")
    mine = {s["student_id"] for s in g.get("/api/v1/finance/guardian/fee-summary").json()["students"]}
    owner_db.rollback()
    other = owner_db.execute(text("SELECT s.id FROM student s JOIN tenant t ON t.id=s.tenant_id WHERE t.slug='school-a' "
                                  "AND NOT (s.id = ANY(:m)) LIMIT 1"), {"m": [uuid.UUID(m) for m in mine]}).scalar()
    r = g.post("/api/v1/finance/orders", json={"student_id": str(other)}, headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 404


def test_razorpay_signature_contract():
    """Razorpay: X-Razorpay-Signature = hex HMAC-SHA256(webhook secret, raw body).
    Source: https://razorpay.com/docs/webhooks/validate-test/ (contract implemented; sandbox verification pending credentials)."""
    import hashlib
    import hmac

    import pytest

    from aakshara.modules.finance.providers import RazorpayProvider, SignatureError

    raw = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {
        "id": "pay_1", "order_id": "order_1", "amount": 5000, "currency": "INR"}}}}).encode()
    sig = hmac.new(b"s3cret", raw, hashlib.sha256).hexdigest()
    p = RazorpayProvider()
    p.verify(b"s3cret", raw, {"x-razorpay-signature": sig})
    ev = p.normalize(raw, {"x-razorpay-event-id": "evt_1"})
    assert (ev.event_id, ev.provider_payment_id, ev.amount_minor, ev.status) == ("evt_1", "pay_1", 5000, "captured")
    with pytest.raises(SignatureError):
        p.verify(b"s3cret", raw + b" ", {"x-razorpay-signature": sig})


def test_saas_billing_webhook_verifies_signature(app):
    from fastapi.testclient import TestClient

    from aakshara.modules.finance.providers import SandboxProvider, resolve_secret

    c = TestClient(app)
    raw = json.dumps({"id": f"evt_{uuid.uuid4().hex[:8]}", "type": "payment.captured",
                      "data": {"invoice_number": "MAN-INV-NOPE", "payment_id": "p1", "amount_minor": 100, "currency": "INR"}}).encode()
    bad = c.post("/api/v1/webhooks/saas-billing/sandbox", content=raw, headers={"X-Aakshara-Signature": "t=1,v1=00"})
    assert bad.status_code == 401
    sig = SandboxProvider.sign(resolve_secret("sandbox", "manima-saas", None), raw)
    ok = c.post("/api/v1/webhooks/saas-billing/sandbox", content=raw, headers={"X-Aakshara-Signature": sig})
    assert ok.status_code == 200 and ok.json()["status"] == "flagged"
    again = c.post("/api/v1/webhooks/saas-billing/sandbox", content=raw, headers={"X-Aakshara-Signature": sig})
    assert again.json()["status"] == "duplicate"
