"""Configurable enquiry funnel (V4-06.01.03, D-FUNNEL-01): an institution names, orders and adds its own stages and
keeps its own lost/waitlist reasons; the system stages cannot be removed, a stage with enquiries in it cannot be
removed, counsellors cannot change the funnel, and moves use the institution's stages and reasons."""
from __future__ import annotations

from sqlalchemy import text

L = "/api/v1/admissions"


def test_institution_funnel_stages_and_reasons(login, owner_db):
    o, c = login("owner@school-a.example"), login("admissions@school-a.example")
    base = o.get(f"{L}/funnel-config").json()
    assert [s["key"] for s in base["stages"]][0] == "new" and set(base["system_stages"]) == {
        "new", "applied", "won", "lost", "waitlisted"}
    stages = [{"key": "new", "label": "Enquiry received"}, {"key": "contacted", "label": "Called back"},
              {"key": "entrance_test", "label": "Entrance test"}, {"key": "visit", "label": "Campus visit"},
              {"key": "applied", "label": "Applied"}, {"key": "won", "label": "Joined"},
              {"key": "waitlisted", "label": "Waitlisted"}, {"key": "lost", "label": "Did not join"}]
    body = {"stages": stages, "lost_reasons": ["Fees too high", "Distance", "Chose another school"],
            "waitlist_reasons": ["Class full"]}
    try:
        assert c.put(f"{L}/funnel-config", json=body).status_code == 403  # counsellors work the funnel, not define it
        bad = o.put(f"{L}/funnel-config", json={**body, "stages": [s for s in stages if s["key"] != "lost"]})
        assert bad.status_code == 422 and bad.json()["error"]["code"] == "funnel_system_stage"
        bad = o.put(f"{L}/funnel-config", json={**body, "stages": [stages[1], stages[0], *stages[2:]]})
        assert bad.status_code == 422 and bad.json()["error"]["code"] == "funnel_system_stage"
        bad = o.put(f"{L}/funnel-config", json={**body, "stages": [*stages, {"key": "Bad Key!", "label": "x"}]})
        assert bad.status_code == 422 and bad.json()["error"]["code"] == "funnel_invalid"
        ok = o.put(f"{L}/funnel-config", json=body)
        assert ok.status_code == 200, ok.text

        lead = c.post(f"{L}/leads", json={"source": "walk_in", "contact_name": "Funnel Parent", "student_name": "Funnel Child",
                                         "consent_contact": True}).json()["id"]
        mv = lambda st, reason=None: c.post(f"{L}/leads/{lead}/activities",  # noqa: E731
                                            json={"kind": "note", "stage": st, "lost_reason": reason})
        assert mv("entrance_test").status_code == 201
        r = mv("interview")
        assert r.status_code == 422 and r.json()["error"]["code"] == "stage_unknown"
        r = mv("applied")
        assert r.status_code == 422 and r.json()["error"]["code"] == "stage_system_only"
        r = mv("lost", "Just because")
        assert r.status_code == 422 and r.json()["error"]["code"] == "reason_not_in_list"
        assert mv("waitlisted", "Class full").status_code == 201
        owner_db.rollback()
        assert owner_db.execute(text("SELECT stage, waitlist_reason FROM adm_lead WHERE id=:i"), {"i": lead}).one() == (
            "waitlisted", "Class full")
        assert mv("lost", "Distance").status_code == 201

        # the funnel report follows the institution's order and names, with lost reasons counted
        f = o.get(f"{L}/funnel").json()
        assert [s["key"] for s in f["stages"]] == [s["key"] for s in stages]
        assert next(s for s in f["stages"] if s["key"] == "entrance_test")["label"] == "Entrance test"
        assert any(x["reason"] == "Distance" and x["leads"] >= 1 for x in f["lost_by_reason"])

        # a stage still holding enquiries cannot be removed
        assert mv("entrance_test").status_code == 201
        gone = o.put(f"{L}/funnel-config", json={**body, "stages": [s for s in stages if s["key"] != "entrance_test"]})
        assert gone.status_code == 409 and gone.json()["error"]["code"] == "stage_in_use"
        owner_db.rollback()
        n = owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action='admissions.funnel_configured'")).scalar()
        assert n >= 1
        mv("lost", "Distance")
    finally:
        owner_db.rollback()
        owner_db.execute(text("UPDATE tenant SET settings = settings::jsonb - 'admissions_funnel' WHERE slug='school-a'"))
        owner_db.commit()
