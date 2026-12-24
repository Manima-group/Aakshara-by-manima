"""Retention matrix (V4-34.02.02/04/05): no built-in durations, rules per data area need a policy reference and a
different approver, only approved rules take effect, and the preview never deletes anything. Synthetic data only."""
from __future__ import annotations

from sqlalchemy import text

R = "/api/v1/institution/retention"


def test_retention_rules_need_a_second_approver_and_ship_without_durations(login, owner_db):
    o = login("owner@school-a.example")
    p = login("principal@school-a.example")
    m = p.get(R).json()
    assert m["deletion_enabled"] is False and len(m["items"]) >= 9
    assert all(i["current"] is None and i["effective"] == "keep indefinitely" for i in m["items"])  # nothing hardcoded
    assert login("teacher@school-a.example").get(R).status_code == 403
    assert p.post(R, json={"domain": "communications", "keep_months": 24, "basis": "short"}).status_code == 422
    body = {"domain": "communications", "keep_months": 24,
            "basis": "Synthetic policy ref MSG-01: delivery logs kept two years"}
    r = p.post(R, json=body)
    assert r.status_code == 201 and r.json()["status"] == "proposed", r.text
    assert p.post(R, json=body).json()["error"]["code"] == "proposal_pending"
    # not in effect while only proposed
    assert p.get(f"{R}/preview").json()["items"] == []
    assert p.post(f"{R}/{r.json()['id']}/decide", json={"approve": True}).status_code == 403  # principal cannot approve
    # the owner cannot approve their own proposal
    own = o.post(R, json={"domain": "security", "keep_months": 12, "basis": "Synthetic policy ref SEC-04: one year"})
    assert o.post(f"{R}/{own.json()['id']}/decide", json={"approve": True}).json()["error"]["code"] == \
        "separation_of_duties"
    ok = o.post(f"{R}/{r.json()['id']}/decide", json={"approve": True, "note": "Matches policy MSG-01"})
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
    cur = next(i for i in p.get(R).json()["items"] if i["domain"] == "communications")
    assert cur["effective"] == "24 months" and cur["current"]["approved_by"]
    pv = p.get(f"{R}/preview").json()
    assert pv["deletion_enabled"] is False
    assert [i["domain"] for i in pv["items"]] == ["communications"] and "message_delivery" in pv["items"][0]["records"]
    # a new approved rule supersedes the old one
    r2 = p.post(R, json={**body, "keep_months": 36, "basis": "Synthetic policy ref MSG-02: three years"})
    o.post(f"{R}/{r2.json()['id']}/decide", json={"approve": True})
    hist = {h["id"]: h["status"] for h in p.get(f"{R}/history").json()}
    assert hist[r.json()["id"]] == "superseded" and hist[r2.json()["id"]] == "approved"
    n = owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action LIKE 'retention.%' AND target_id IN "
                              "(:a, :b)"), {"a": r.json()["id"], "b": r2.json()["id"]}).scalar()
    assert n >= 4
    owner_db.execute(text("DELETE FROM retention_rule"))
    owner_db.commit()
