"""Reports screen: saved-report detail, recipients and 'sent to me' list. Synthetic data only."""
from __future__ import annotations

import uuid

SPEC = {"dataset": "students", "fields": ["admission_no", "first_name"], "limit": 10}


def test_saved_report_detail_schedule_and_my_exports(login):
    acc = login("accounts@school-a.example")
    key = f"screen-{uuid.uuid4().hex[:8]}"
    r = acc.post("/api/v1/reports/definitions", json={"key": key, "name": "Screen test list", "spec": SPEC})
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    row = next(d for d in acc.get("/api/v1/reports/definitions").json() if d["id"] == rid)
    assert row["dataset_label"] == "Students" and row["can_run"] and row["author"] and row["schedules"] == 0

    people = acc.get("/api/v1/reports/recipients").json()
    me = next(p for p in people if p["can_export"] and p["name"] == row["author"])
    s = acc.post(f"/api/v1/reports/definitions/{rid}/schedules", json={"frequency": "weekly", "recipient_user_ids": [me["id"]]})
    assert s.status_code == 201
    det = acc.get(f"/api/v1/reports/definitions/{rid}").json()
    assert det["spec"] == SPEC and det["versions"][0]["version_no"] == 1
    assert det["schedules"][0]["recipients"] == [row["author"]]

    run = acc.post(f"/api/v1/reports/schedules/{s.json()['id']}/run").json()
    assert run["exports"][0]["status"] == "ready"
    mine = acc.get("/api/v1/reports/exports/mine").json()
    assert mine[0]["report"] == "Screen test list" and mine[0]["available"] is True


def test_recipients_need_author_permission(login):
    t = login("teacher@school-a.example")
    assert t.get("/api/v1/reports/recipients").status_code == 403
    assert t.get("/api/v1/reports/exports/mine").status_code == 200


def test_summary_sorted_by_count_descending(login):
    o = login("owner@school-a.example")
    spec = {"dataset": "enrollments", "fields": [], "group_by": ["section"], "aggregations": [{"fn": "count"}],
            "sort": [{"field": "count", "dir": "desc"}]}
    r = o.post("/api/v1/reports/run", json={"spec": spec})
    assert r.status_code == 200, r.text
    counts = [x["count"] for x in r.json()["rows"]]
    assert counts == sorted(counts, reverse=True) and counts
    asc = o.post("/api/v1/reports/run", json={"spec": {**spec, "sort": [{"field": "section", "dir": "asc"}]}}).json()
    names = [x["section"] for x in asc["rows"]]
    assert names == sorted(names)
