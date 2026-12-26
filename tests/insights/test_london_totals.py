"""Totals labelled London must not include the rest of the UK."""

from datetime import datetime, timedelta

import pytest

from sportscanner.insights import boroughs, service
from sportscanner.insights.metrics import Bucket

NOW = datetime(2026, 12, 21, 12)
BOROUGHS = {
    "hack": "Hackney",
    "sutt": "Sutton",
    "leed": boroughs.OUTSIDE_LONDON,
    "lost": None,
}
PRICES = {"hack": 20.0, "sutt": 30.0, "leed": 90.0, "lost": 90.0}


@pytest.fixture(autouse=True)
def market(monkeypatch):
    monkeypatch.setattr(service, "_cache", {})
    monkeypatch.setattr(service, "_SPORTS", ("padel",))
    monkeypatch.setattr(service, "_now_london", lambda: NOW)
    monkeypatch.setattr(service, "_history_exists", lambda: True)
    monkeypatch.setattr(service, "resolve_boroughs", lambda venues: BOROUGHS)
    monkeypatch.setattr(
        service,
        "_venues",
        lambda sport: [
            dict(
                composite_key=key,
                venue_name=key,
                organisation=f"{key} org",
                organisation_website=None,
                postcode=None,
                address=None,
                latitude=51.5,
                longitude=-0.1,
            )
            for key in BOROUGHS
        ],
    )
    # London venues are a quarter booked and the others full, over ten days.
    buckets = [
        Bucket(
            composite_key=key,
            day=(NOW - timedelta(days=back)).date(),
            dow=(NOW - timedelta(days=back)).isoweekday(),
            hour=18,
            realised=True,
            free=3.0 if key in ("hack", "sutt") else 0.0,
            cap=4.0,
            pph=PRICES[key],
            indoor=True,
        )
        for key in BOROUGHS
        for back in range(1, 11)
    ]
    monkeypatch.setattr(
        service, "_load_buckets", lambda *a: (buckets, dict.fromkeys(BOROUGHS, 4))
    )
    seen = {key: NOW - timedelta(days=10) for key in BOROUGHS}
    seen["leed"] = NOW - timedelta(days=99)
    monkeypatch.setattr(
        service,
        "_coverage",
        lambda *a: {k: {"first_seen": d, "last_seen": NOW} for k, d in seen.items()},
    )


def test_every_total_is_london_only():
    report = service.market_report("padel")
    summary = report["summary"]
    assert (summary["venues"], summary["courts"]) == (2, 8)
    assert summary["venues_measured"] == 2
    assert summary["occupancy"] == 0.25
    assert summary["median_price_per_hour"] == 25
    assert {d["occupancy"] for d in report["daily"]} == {0.25}
    assert {d["court_hours"] for d in report["daily"]} == {8}
    assert {h["occupancy"] for h in report["hourly"]} == {0.25}
    for field in ("providers", "coverage", "settings", "price_bands", "club_sizes"):
        assert sum(row["venues"] for row in report[field]) == 2, field
    assert report["history_started"] == NOW - timedelta(days=10)
    assert service.overview()["sports"][0]["venues"] == 2


def test_venue_list_still_covers_the_uk():
    report = service.market_report("padel")
    assert {v["composite_key"] for v in report["venues"]} == set(BOROUGHS)
    assert boroughs.OUTSIDE_LONDON in {b["borough"] for b in report["boroughs"]}
    assert service.has_venue("padel", "leed")


def test_borough_report_is_unchanged():
    report = service.market_report("padel", "hackney")
    assert [v["composite_key"] for v in report["venues"]] == ["hack"]
    assert (report["summary"]["venues"], report["summary"]["courts"]) == (1, 4)


def test_history_is_london_unless_a_venue_is_named(monkeypatch):
    asked = []

    def rows(sql, **params):
        if "keys" in params:
            asked.append(set(params["keys"]))
            if "daily_supply_snapshot" in sql:
                return []
            return [{"first_day": None, "last_day": None, "observed_days": 0}]
        return [{"ok": True}]

    monkeypatch.setattr(service, "_rows", rows)
    service.historical_report("padel")
    assert asked and all(keys == {"hack", "sutt"} for keys in asked)
    asked.clear()
    service.historical_report("padel", composite_key="leed")
    assert asked and all(keys == {"leed"} for keys in asked)


def test_boroughs_survive_a_postcodes_outage(monkeypatch):
    def down(*args, **kwargs):
        raise RuntimeError("postcodes.io down")

    monkeypatch.setattr(boroughs, "_borough_cache", {})
    monkeypatch.setattr(boroughs.httpx, "post", down)
    found = boroughs.resolve_boroughs(
        [("hackney", 51.5450, -0.0553), ("leeds", 53.80, -1.55), ("nowhere", None, None)]
    )
    assert found == {
        "hackney": "Hackney",
        "leeds": boroughs.OUTSIDE_LONDON,
        "nowhere": None,
    }
    assert boroughs._borough_cache == {}  # asked again next time


def test_market_occupancy_sits_between_its_peak_and_offpeak_parts():
    def stats(key, peak_free, offpeak_free, cap):
        buckets = [
            Bucket(key, datetime(2026, 12, d).date(), 1, hour, True, free, cap, 20.0, True)
            for d in (7, 8, 9, 10)
            for hour, free in ((18, peak_free), (12, offpeak_free))
        ]
        return service.venue_stats(buckets, {key: int(cap)})[key]

    # One big busy club and one small empty one: averaging the clubs' own rates
    # used to put both parts below the pooled total.
    both = {"big": stats("big", 2.0, 4.0, 20.0), "small": stats("small", 4.0, 4.0, 4.0)}
    rows = [
        service._venue_row(
            dict(composite_key=k, venue_name=k, organisation="o", postcode=None, latitude=0, longitude=0),
            s, "Hackney", "padel",
        )
        for k, s in both.items()
    ]
    summary = service._summary(rows, both)
    assert summary["peak_occupancy"] == 0.75
    assert summary["offpeak_occupancy"] == round(16 / 24, 4)
    assert summary["offpeak_occupancy"] < summary["occupancy"] < summary["peak_occupancy"]
