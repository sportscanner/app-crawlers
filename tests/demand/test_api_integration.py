from datetime import date, datetime, time
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from sportscanner.api.routers.demand import endpoints as demand_endpoints
from sportscanner.storage.postgres.dataset_transform import (
    sort_and_format_grouped_slots_for_ui,
)


def slot(start, spaces=1):
    return SimpleNamespace(
        composite_key="v1", date=date(2026, 12, 15), starting_time=time(*start),
        ending_time=time(start[0], 55), spaces=spaces, booking_url="u", price="£10",
        last_refreshed=datetime(2026, 12, 14, 12, 0),
    )


def test_formatter_adds_demand_per_availability_and_null_without_lookup():
    grouped = [[slot((18, 0)), slot((19, 0))]]
    venues = {"v1": {"venue_name": "V", "address": "A", "organisation": "O"}}
    seen = []

    def lookup(key, starts_at):
        seen.append((key, starts_at))
        return {"level": "high"} if starts_at.hour == 18 else None

    out = sort_and_format_grouped_slots_for_ui(grouped, {}, venues, demand_lookup=lookup)
    assert [a["demand"] for a in out[0]["availability"]] == [{"level": "high"}, None]
    assert seen[0] == ("v1", datetime(2026, 12, 15, 18, 0))

    out = sort_and_format_grouped_slots_for_ui(grouped, {}, venues)
    assert all(a["demand"] is None for a in out[0]["availability"])


def _client(monkeypatch, known=True, rows=()):
    monkeypatch.setattr(demand_endpoints.db, "get_all_rows", lambda *a: ["v1"] if known else [])
    monkeypatch.setattr(demand_endpoints, "load_venue_grid", lambda sport, key: list(rows))
    app = FastAPI()
    app.include_router(demand_endpoints.router, prefix="/demand")
    return TestClient(app)


def test_demand_endpoint_shape_404_and_empty_grid(monkeypatch):
    assert _client(monkeypatch, known=False).get("/demand/badminton/v1").status_code == 404
    assert _client(monkeypatch).get("/demand/curling/v1").status_code == 422

    empty = _client(monkeypatch).get("/demand/badminton/v1").json()
    assert empty == {
        "sport": "badminton", "compositeKey": "v1", "updatedAt": None,
        "grid": [], "typicalSellOutLeadMinutes": None, "leadTimes": [],
    }

    updated = datetime(2026, 12, 10, 3, 40)
    rows = [
        {"dow": 2, "hour": 18, "sell_out_chance": 0.8421, "level": "high", "samples_vth": 11.6,
         "median_lead_minutes": 60, "timing_scope": "venue", "checks": 12, "sold_outs": 9,
         "updated_at": updated},
        {"dow": 2, "hour": 9, "sell_out_chance": 0.03, "level": None, "samples_vth": 2.0,
         "median_lead_minutes": 87, "timing_scope": "sport", "updated_at": updated},
    ]
    body = _client(monkeypatch, rows=rows).get("/demand/badminton/v1").json()
    assert body["updatedAt"] == "2026-12-10T03:40:00"
    assert body["leadTimes"] == [{"weekend": False, "period": "evening", "minutes": 60}]
    assert body["grid"][0] == {
        "dow": 2, "hour": 18, "sellOutChance": 0.84, "level": "high", "samples": 12,
        "checks": 12, "soldOut": 9,
    }
    assert body["grid"][1]["level"] is None
    # A profile built before the counts existed.
    assert body["grid"][1]["checks"] is None
