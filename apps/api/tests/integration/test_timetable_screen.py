"""Timetable screen: named grids for a teacher and a class, version list, substitution with candidate names."""
from datetime import timedelta

from aakshara.core.clock import institution_today

A = "/api/v1/academics"


def test_named_grids_versions_and_substitution(login):
    p = login("principal@school-a.example")
    versions = p.get(f"{A}/timetable/versions").json()
    assert versions and {"version_no", "status", "academic_year", "slots"} <= set(versions[0])
    t = login("teacher@school-a.example")
    mine = t.get(f"{A}/timetable/mine").json()
    assert mine["slots"], "seed publishes a timetable"
    s = mine["slots"][0]
    assert s["subject"] and s["section"] and s["teacher"] and mine["periods_per_day"] >= 1
    sec = t.get(f"{A}/timetable/sections/{s['section_id']}").json()
    assert any(x["teacher"] for x in sec["slots"])
    d = institution_today() + timedelta(days=7)
    d += timedelta(days=(s["day"] - d.weekday()) % 7)
    r = p.post(f"{A}/timetable/substitutions", json={"slot_id": s["id"], "on_date": d.isoformat()})
    assert r.status_code == 201, r.text
    subs = p.get(f"{A}/timetable/substitutions", params={"on_date": d.isoformat()}).json()
    row = next(x for x in subs if x["id"] == r.json()["id"])
    assert row["absent"] and row["slot"]["subject"] and all(c["name"] for c in row["candidates"])
    assert t.get(f"{A}/timetable/versions").status_code == 403
