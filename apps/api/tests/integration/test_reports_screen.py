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


def test_heavy_query_row_cap_and_statement_timeout(login, monkeypatch):
    """V4-22.01.05 / V4-22.04.03: a report never returns more than ROW_CAP rows, flags `capped`, and runs under a
    statement timeout so a slow query is cancelled by Postgres instead of holding a connection."""
    from aakshara.modules.studios import reports as rep

    principal = login("principal@school-a.example")
    spec = {"dataset": "students", "fields": ["admission_no"], "limit": 10_000_000}
    monkeypatch.setattr(rep, "ROW_CAP", 3)
    r = principal.post("/api/v1/reports/run", json={"spec": spec})
    assert r.status_code == 200, r.text
    assert r.json()["row_count"] == 3 and r.json()["capped"] is True
    assert principal.post("/api/v1/reports/run", json={"spec": {**spec, "limit": 0}}).status_code == 422

    # a query slower than the statement timeout is cancelled and reported as fixable, not a 500/503
    import dataclasses

    monkeypatch.setattr(rep, "ROW_CAP", 5000)
    monkeypatch.setattr(rep, "STATEMENT_TIMEOUT_MS", 20)
    slow = dataclasses.replace(rep.DATASETS["students"], base=_slow(rep.DATASETS["students"].base))
    monkeypatch.setitem(rep.DATASETS, "students", slow)
    r = principal.post("/api/v1/reports/run", json={"spec": {**spec, "limit": 10}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "report_too_heavy", r.text
    monkeypatch.setitem(rep.DATASETS, "students", dataclasses.replace(slow, base=rep._students_base))
    assert principal.post("/api/v1/reports/run", json={"spec": {**spec, "limit": 10}}).status_code == 200


def _slow(base):
    from sqlalchemy import func

    def wrapped(ctx):
        return base(ctx).where(func.pg_sleep(0.05).is_not(None))
    return wrapped
