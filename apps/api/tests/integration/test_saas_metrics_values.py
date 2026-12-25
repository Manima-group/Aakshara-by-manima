"""SaaS metrics (V4-05.04.04): outstanding and collections move by exactly the invoice issued and the verified
payment received, and a failed payment changes neither. Each test onboards its own synthetic tenant."""
from __future__ import annotations

from .test_saas_billing import _onboard, _webhook


def test_outstanding_and_collected_follow_invoices_and_verified_payments(login, app):
    po, tid = _onboard(login)
    bill = login("billing@manima.example", portal="platform")
    m0 = bill.get("/api/v1/platform/billing/metrics").json()
    inv = bill.post(f"/api/v1/platform/tenants/{tid}/invoices").json()
    number, total = inv["number"], inv["total_minor"]
    m1 = bill.get("/api/v1/platform/billing/metrics").json()
    assert m1["outstanding_minor"] - m0["outstanding_minor"] == total and m1["collected_minor"] == m0["collected_minor"]

    assert _webhook(app, "payment.failed", number, total)[0] in ("processed", "ignored")
    m2 = bill.get("/api/v1/platform/billing/metrics").json()
    assert (m2["outstanding_minor"], m2["collected_minor"]) == (m1["outstanding_minor"], m1["collected_minor"])

    part = total // 3
    assert _webhook(app, "payment.captured", number, part)[0] == "processed"
    m3 = bill.get("/api/v1/platform/billing/metrics").json()
    assert m3["outstanding_minor"] == m1["outstanding_minor"] - part and m3["collected_minor"] == m1["collected_minor"] + part
    assert _webhook(app, "payment.captured", number, total - part)[0] == "processed"
    m4 = bill.get("/api/v1/platform/billing/metrics").json()
    assert m4["outstanding_minor"] == m0["outstanding_minor"] and m4["collected_minor"] == m1["collected_minor"] + total
    assert set(m4["definitions"]) >= {"mrr", "outstanding", "collected"}
