from datetime import datetime, timedelta

import pytest

from sportscanner.demand import serve
from sportscanner.demand.serve import _cumulative_sold, demand_for

NOW = datetime(2026, 12, 14, 12, 0)  # a Monday


def profile(**overrides):
    row = {
        "composite_key": "v1", "dow": 2, "hour": 18, "samples": 3.0, "samples_vth": 12.4,
        "sell_out_raw": 0.5, "sell_out_chance": 0.5234, "level": "medium",
        "lead_bins": None, "lead_n": None, "median_lead_minutes": None, "timing_scope": None,
    }
    row.update(overrides)
    return row


def test_no_profile_or_past_slot_gives_none():
    assert demand_for(None, NOW + timedelta(hours=3), NOW) is None
    assert demand_for({}, NOW + timedelta(hours=3), NOW) is None
    assert demand_for(profile(), NOW - timedelta(minutes=1), NOW) is None


def test_history_basis():
    d = demand_for(profile(), NOW + timedelta(hours=5), NOW)
    assert d == {
        "level": "medium", "sellOutChance": 0.52, "nextHourChance": None,
        "typicalSellOutLeadMinutes": None, "basis": "history", "samples": 12,
    }


def test_history_without_evidence_gives_none_but_keeps_median_out_of_it():
    assert demand_for(profile(level=None), NOW + timedelta(hours=5), NOW) is None


def test_history_carries_typical_lead():
    d = demand_for(profile(median_lead_minutes=95), NOW + timedelta(hours=5), NOW)
    assert d["typicalSellOutLeadMinutes"] == 95


def test_cumulative_interpolates_inside_bins():
    bins = [10, 0, 0, 0, 0, 0, 0, 0, 0, 0]  # all sold within the last hour
    assert _cumulative_sold(bins, 0) == 0
    assert _cumulative_sold(bins, 0.5) == pytest.approx(5)
    assert _cumulative_sold(bins, 1) == pytest.approx(10)
    assert _cumulative_sold(bins, 500) == pytest.approx(10)
    wide = [0, 0, 0, 12, 0, 0, 0, 0, 0, 0]  # [3, 6) hours
    assert _cumulative_sold(wide, 4.5) == pytest.approx(6)


def timing_profile(bins, n_total, **kw):
    return profile(lead_bins=bins, lead_n=n_total, median_lead_minutes=40, timing_scope="venue", **kw)


def test_timing_basis_conditional_chances():
    # 100 watched slots, 60 sold: 30 in the final hour, 20 in hours 1-2, 10 in 3-6.
    bins = [30, 20, 0, 10, 0, 0, 0, 0, 0, 0]
    row = timing_profile(bins, 100)
    # 2h before start: sold from now on = 30 + 20 = 50; survivors = 100 - 10 = 90.
    d = demand_for(row, NOW + timedelta(hours=2), NOW)
    assert d["basis"] == "timing"
    assert d["sellOutChance"] == pytest.approx(50 / 90, abs=0.005)
    # next hour = leads (1, 2] = 20 of the 90 survivors.
    assert d["nextHourChance"] == pytest.approx(20 / 90, abs=0.005)
    assert d["typicalSellOutLeadMinutes"] == 40
    assert d["samples"] == 100 and d["level"] == "medium"

    # 30 minutes out: half of the final bin remains; survivors = 100 - 60 + 15.
    d = demand_for(row, NOW + timedelta(minutes=30), NOW)
    assert d["sellOutChance"] == pytest.approx(15 / 55, abs=0.005)
    assert d["nextHourChance"] == d["sellOutChance"]


def test_timing_chance_is_higher_late_for_a_slot_still_free():
    bins = [40, 10, 0, 0, 0, 0, 0, 0, 0, 0]
    row = timing_profile(bins, 100)
    far = demand_for(row, NOW + timedelta(hours=30), NOW)
    close = demand_for(row, NOW + timedelta(hours=1), NOW)
    assert far["sellOutChance"] == pytest.approx(50 / 100, abs=0.005)
    assert close["sellOutChance"] == pytest.approx(40 / 90, abs=0.005)
    assert close["nextHourChance"] == close["sellOutChance"]


def test_too_few_survivors_falls_back_to_history():
    bins = [30, 20, 0, 10, 0, 0, 0, 0, 0, 0]
    # 6h out: 60 sold in total but only 0 before now, so 100 survivors: usable.
    assert demand_for(timing_profile(bins, 100), NOW + timedelta(hours=6), NOW)["basis"] == "timing"
    # Everything that was ever watched sold, so at the start nobody survives.
    d = demand_for(timing_profile(bins, 60), NOW, NOW)
    assert d["basis"] == "history" and d["nextHourChance"] is None


def test_malformed_bins_fall_back_to_history():
    d = demand_for(timing_profile([1, 2, 3], 50), NOW + timedelta(hours=2), NOW)
    assert d["basis"] == "history"


def test_open_ended_last_bin_and_far_future():
    bins = [0, 0, 0, 0, 0, 0, 0, 0, 0, 20]  # all sold a week or more ahead
    d = demand_for(timing_profile(bins, 100), NOW + timedelta(hours=400), NOW)
    assert d["basis"] == "timing" and 0 <= d["sellOutChance"] <= 1


def test_lookup_uses_loaded_profiles_only(monkeypatch):
    calls = []

    def fake_load(sport, keys, dow):
        calls.append((sport, tuple(keys), dow))
        return {"v1": {18: profile()}}

    monkeypatch.setattr(serve, "load_profiles", fake_load)
    monkeypatch.setattr(serve, "london_now", lambda: NOW)
    tuesday = (NOW + timedelta(days=1)).date()
    lookup = serve.build_demand_lookup("badminton", ["v1", "v2"], tuesday)
    start = datetime(2026, 12, 15, 18, 20)
    assert lookup("v1", start)["level"] == "medium"
    assert lookup("v2", start) is None  # no profile
    assert lookup("v1", datetime(2026, 12, 15, 9, 0)) is None  # no profile for that hour
    assert lookup("v1", datetime(2026, 12, 16, 18, 0)) is None  # different weekday
    assert calls == [("badminton", ("v1", "v2"), 2)]  # one load, not per item


def test_loader_caches_and_survives_a_missing_table(monkeypatch):
    serve.clear_cache()
    from sportscanner.storage.postgres import database as db

    class Boom:
        def connect(self):
            raise RuntimeError("db down")

    monkeypatch.setattr(db, "engine", Boom())
    assert serve.load_profiles("badminton", ["v1"], 2) == {}
    serve.clear_cache()
