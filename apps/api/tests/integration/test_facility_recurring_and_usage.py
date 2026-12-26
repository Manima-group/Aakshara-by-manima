"""Facilities (V4-17.01.02, D-FAC-03): weekly recurring reservations are booked for every week or none, a clash names
the week; turnaround buffers apply between bookings; cancelling one week keeps the rest, or every remaining week can
be released; hire charges are recorded per slot; the usage report counts hours, cancellations and charges.
Synthetic data only."""
from __future__ import annotations

from .w4_support import set_features

F = "/api/v1/campus/facilities"


def _slot(month, day, h1, h2, m2=0):
    return {"starts_at": f"2027-{month:02d}-{day:02d}T{h1:02d}:00:00+05:30",
            "ends_at": f"2027-{month:02d}-{day:02d}T{h2:02d}:{m2:02d}:00+05:30"}


def test_recurring_bookings_buffer_cancellation_fee_and_usage(login):
    set_features(login, "college-c", {"campus.facilities": "on"})
    o, t = login("owner@college-c.example"), login("teacher@college-c.example")
    hall = o.post(f"{F}/resources", json={"name": "Seminar Hall S-2", "kind": "auditorium", "capacity": 120,
                                          "buffer_minutes": 30, "hourly_fee_minor": 50000}).json()["id"]
    # someone already holds the hall on the third Monday of the series
    o.post(f"{F}/bookings", json={"resource_id": hall, "purpose": "Guest talk", **_slot(3, 15, 9, 10)})
    clash = t.post(f"{F}/bookings", json={"resource_id": hall, "purpose": "Weekly seminar", "repeat_weeks": 3,
                                          **_slot(3, 1, 10, 12)})  # 10:00 is inside the 30-minute turnaround
    assert clash.status_code == 409 and clash.json()["error"]["details"]["clash_on"].startswith("2027-03-15"), clash.text
    assert t.get(f"{F}/bookings", params={"on_date": "2027-03-01"}).json() == [] or all(
        b["resource_id"] != hall for b in t.get(f"{F}/bookings", params={"on_date": "2027-03-01"}).json())  # none booked

    ok = t.post(f"{F}/bookings", json={"resource_id": hall, "purpose": "Weekly seminar", "repeat_weeks": 3,
                                       **_slot(3, 1, 11, 13)})
    assert ok.status_code == 201, ok.text
    body = ok.json()
    assert body["occurrences"] == 4 and body["series_id"] and body["fee_minor"] == 4 * 100000
    weeks = [i["starts_at"][:10] for i in body["items"]]
    assert weeks == ["2027-03-01", "2027-03-08", "2027-03-15", "2027-03-22"]

    # cancel one week: the others stay
    second = body["items"][1]["id"]
    assert t.post(f"{F}/bookings/{second}/cancel").json()["released"] == 1
    assert any(b["resource_id"] == hall for b in t.get(f"{F}/bookings", params={"on_date": "2027-03-15"}).json())
    assert all(b["resource_id"] != hall for b in t.get(f"{F}/bookings", params={"on_date": "2027-03-08"}).json())
    assert t.post(f"{F}/bookings/{second}/cancel").status_code == 409

    usage = o.get(f"{F}/usage", params={"from_date": "2027-03-01", "to_date": "2027-03-31"}).json()
    row = next(r for r in usage["resources"] if r["resource_id"] == hall)
    assert row["bookings"] == 4 and row["hours"] == 7.0 and row["cancelled"] == 1  # 3 seminar weeks + the guest talk
    assert row["fees_minor"] == 3 * 100000 + 50000 and row["utilisation_pct"] == round(100 * 7 / (8 * 31), 1)
    assert t.get(f"{F}/usage", params={"from_date": "2027-03-01", "to_date": "2027-03-31"}).status_code == 403

    # release every remaining week at once
    rest = t.post(f"{F}/bookings/{body['items'][0]['id']}/cancel", params={"all_weeks": "true"}).json()
    assert rest["released"] == 3
    after = o.get(f"{F}/usage", params={"from_date": "2027-03-01", "to_date": "2027-03-31"}).json()
    assert next(r for r in after["resources"] if r["resource_id"] == hall)["bookings"] == 1
