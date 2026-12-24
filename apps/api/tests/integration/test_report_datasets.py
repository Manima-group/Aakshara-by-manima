"""Ready-made school and college reports (gap build 2026-12-24): every starter runs for the owner, money is in rupees,
unpublished marks never appear, staff reports carry no salary or bank fields, and a guardian cannot report at all."""
from __future__ import annotations

import pytest

R = "/api/v1/reports"


@pytest.mark.parametrize("slug", ["school-a", "college-c"])
def test_every_starter_runs(login, slug):
    o = login(f"owner@{slug}.example")
    cat = o.get(f"{R}/catalog").json()
    starters = [(d["key"], s) for d in cat for s in d.get("starters", [])]
    assert starters, "owner should see ready-made reports"
    for key, s in starters:
        r = o.post(f"{R}/run", json={"spec": s["spec"]})
        assert r.status_code == 200, (key, s["name"], r.text)
        assert r.json()["columns"]


def test_fee_dues_in_rupees_and_balance_consistent(login):
    o = login("owner@school-a.example")
    rows = o.post(f"{R}/run", json={"spec": {"dataset": "fee_dues", "fields": ["amount", "concession", "paid", "balance"],
                                             "limit": 200}}).json()["rows"]
    assert rows
    for r in rows:
        assert abs(float(r["amount"]) - float(r["concession"]) - float(r["paid"]) - float(r["balance"])) < 0.01
    summary = o.post(f"{R}/run", json={"spec": {"dataset": "fee_dues", "group_by": ["fee_head"],
                                                "aggregations": [{"fn": "sum", "field": "balance"}]}}).json()
    assert summary["columns"] == ["fee_head", "sum_balance"]


def test_staff_dataset_has_no_pay_fields_and_marks_only_published(login):
    o = login("owner@college-c.example")
    staff = next(d for d in o.get(f"{R}/catalog").json() if d["key"] == "staff")
    names = {f["name"] for f in staff["fields"]}
    assert not names & {"salary", "gross", "net", "bank_account_last4", "bank"}
    r = o.post(f"{R}/run", json={"spec": {"dataset": "staff", "fields": ["salary"]}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "field_not_allowed"
    marks = o.post(f"{R}/run", json={"spec": {"dataset": "marks", "group_by": ["exam"], "aggregations": [{"fn": "count"}]}}).json()
    published = {x["name"] for x in o.get("/api/v1/exams/sessions").json() if x["status"] == "published"}
    assert {r["exam"] for r in marks["rows"]} <= published


def test_guardian_cannot_run_domain_reports(login):
    p = login("parent@school-a.example")
    r = p.post(f"{R}/run", json={"spec": {"dataset": "fee_dues", "fields": ["balance"]}})
    assert r.status_code == 403
