"""Research & OBE screen: project names/team flags, team-only updates, OBE options, outcomes with mappings and
attainment history. Synthetic data only."""
from __future__ import annotations


def test_project_team_updates_and_names(login, owner_db):
    from .w4_support import add_member

    add_member(owner_db, "college-c", "research@college-c.example", "research_coordinator")
    o = login("owner@college-c.example")
    people = o.get("/api/v1/career/research/people").json()
    assert people and all("name" in p for p in people)
    hod_id = owner_db.execute(__import__("sqlalchemy").text(
        "select id from app_user where email='hod@college-c.example'")).scalar_one()
    rid = o.post("/api/v1/career/research", json={"title": "Screen water study", "ethics_required": True,
                                                  "member_user_ids": [str(hod_id)]}).json()["id"]
    row = next(r for r in o.get("/api/v1/career/research").json() if r["id"] == rid)
    assert row["is_pi"] and row["pi"] and row["members"] == 1
    d = o.get(f"/api/v1/career/research/{rid}").json()
    assert d["members"] and d["can_update"] and d["can_decide_ethics"] is False  # lead cannot decide own ethics

    hod = login("hod@college-c.example")
    assert hod.post(f"/api/v1/career/research/{rid}/updates", json={"kind": "milestone", "title": "Samples collected"}).status_code == 201
    rc = login("research@college-c.example", mfa=False)
    assert rc.get(f"/api/v1/career/research/{rid}").json()["can_decide_ethics"] is True
    r = rc.post(f"/api/v1/career/research/{rid}/updates", json={"kind": "publication", "title": "Not on team"})
    assert r.status_code == 403
    assert o.get(f"/api/v1/career/research/{rid}").json()["milestones"][0]["title"] == "Samples collected"


def test_obe_options_outcomes_and_attainment_list(login):
    p = login("principal@college-c.example")
    opts = p.get("/api/v1/obe/options").json()
    assert opts["programs"] and opts["subjects"] and "sessions" in opts
    outs = p.get("/api/v1/obe/outcomes").json()
    for o in outs:
        assert "mappings" in o and "target_pct" in o
        if o["kind"] == "CO":
            assert o["subject"]
    if opts["sessions"]:
        comps = p.get(f"/api/v1/obe/components?session_id={opts['sessions'][0]['id']}")
        assert comps.status_code == 200 and all("max" in c for c in comps.json())
    runs = p.get("/api/v1/obe/attainment").json()
    for r in runs:
        assert "prepared_by_me" in r and "result" in r
