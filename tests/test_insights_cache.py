"""Regression tests for insights report caching and the venue list cache.

The insights reports cost 0.5 to 4 seconds of aggregation each, and
`/insights/` builds all five. Serving an expired body while a background thread
rebuilds it is what keeps that off the request path, so it is tested directly.
"""

import threading
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sportscanner import cache
from sportscanner.api.routers.venues import endpoints as venues_endpoints
from sportscanner.cache import clear_local_cache
from sportscanner.insights import service


@pytest.fixture(autouse=True)
def isolated_cache(monkeypatch):
    """No real Valkey, no process-local leftovers, no background threads leaking."""
    store = {}

    monkeypatch.setattr(cache, "cache_get_json", lambda key: store.get(key))
    monkeypatch.setattr(
        cache,
        "cache_set_json",
        lambda key, value, ttl_seconds=None: store.__setitem__(key, value),
    )
    clear_local_cache()
    service._cache.clear()
    service._cache_in_flight.clear()
    yield store
    service._cache.clear()
    service._cache_in_flight.clear()


def _age(key, seconds):
    created, *rest = service._cache[key]
    service._cache[key] = (created - seconds, *rest)


def test_fresh_entry_is_returned_without_building():
    calls = []

    def build():
        calls.append(1)
        return {"value": 1}

    first = service._cached("k", build)
    second = service._cached("k", build)
    assert first == second == {"value": 1}
    assert len(calls) == 1


def test_expired_entry_is_served_immediately_and_refreshed_in_background():
    built = threading.Event()
    release = threading.Event()

    def slow_build():
        release.wait(timeout=5)
        built.set()
        return {"value": 2}

    service._cached("k", lambda: {"value": 1})
    _age("k", service._CACHE_TTL_SECONDS + 1)

    started = time.perf_counter()
    value = service._cached("k", slow_build)
    elapsed = time.perf_counter() - started

    # The stale body comes back at once, not after the rebuild.
    assert value == {"value": 1}
    assert elapsed < 0.5
    assert "k" in service._cache_in_flight

    release.set()
    assert built.wait(timeout=5)
    for _ in range(50):
        if "k" not in service._cache_in_flight:
            break
        time.sleep(0.02)
    assert service._cache["k"][1] == {"value": 2}


def test_entry_beyond_stale_window_is_rebuilt_synchronously():
    service._cached("k", lambda: {"value": 1})
    _age("k", service._CACHE_STALE_SECONDS + 1)

    value = service._cached("k", lambda: {"value": 3})
    assert value == {"value": 3}


def test_only_one_refresh_per_key_runs_at_a_time():
    release = threading.Event()
    builds = []

    def build():
        builds.append(1)
        release.wait(timeout=5)
        return {"value": 9}

    service._cached("k", lambda: {"value": 1})
    _age("k", service._CACHE_TTL_SECONDS + 1)

    for _ in range(5):
        service._cached("k", build)
    release.set()

    for _ in range(50):
        if "k" not in service._cache_in_flight:
            break
        time.sleep(0.02)
    assert len(builds) == 1


def test_failed_background_refresh_keeps_serving_the_previous_body():
    def failing():
        raise RuntimeError("boom")

    service._cached("k", lambda: {"value": 1})
    _age("k", service._CACHE_TTL_SECONDS + 1)
    assert service._cached("k", failing) == {"value": 1}

    for _ in range(50):
        if "k" not in service._cache_in_flight:
            break
        time.sleep(0.02)
    assert service._cache["k"][1] == {"value": 1}


class FakeVenueList:
    organisation = "Better"

    def __init__(self):
        self.calls = 0

    def __call__(self, sports=None, limit=None):
        self.calls += 1
        return [
            SimpleNamespace(
                composite_key="abc12345",
                venue_name="Test Centre",
                address="1 Test Street",
                sports=["badminton", "padel"],
                latitude=51.5,
                longitude=-0.1,
                organisation=self.organisation,
            )
        ]


@pytest.fixture
def venues_client(monkeypatch):
    fake = FakeVenueList()
    monkeypatch.setattr(venues_endpoints, "get_venues_from_database", fake)
    app = FastAPI()
    app.include_router(venues_endpoints.router, prefix="/venues")
    return TestClient(app), fake


def test_venue_list_is_cached_and_shape_is_stable(venues_client):
    client, fake = venues_client

    first = client.get("/venues/")
    assert first.status_code == 200
    assert first.json() == [
        {
            "composite_key": "abc12345",
            "venue_name": "Test Centre",
            "address": "1 Test Street",
            "sports": ["badminton", "padel"],
            "latitude": 51.5,
            "longitude": -0.1,
            "games_only": False,
            "members_only": None,
            "opening_soon": False,
        }
    ]
    assert "max-age" in first.headers["cache-control"]

    second = client.get("/venues/")
    assert second.json() == first.json()
    assert fake.calls == 1  # second request never touched the database


def test_venue_list_flags_venues_that_only_sell_group_sessions(venues_client):
    """The website's sitemap drops these: /courts/venue answers 404 for them."""
    client, fake = venues_client
    fake.organisation = "Lemon Pickleball"
    assert client.get("/venues/").json()[0]["games_only"] is True


def test_venue_list_limit_slices_the_cached_list(venues_client):
    client, _ = venues_client
    assert len(client.get("/venues/?limit=1").json()) == 1
    assert len(client.get("/venues/").json()) == 1


def test_venues_by_sport_is_cached_per_sport(venues_client):
    client, fake = venues_client
    first = client.get("/venues/sports/padel")
    assert first.status_code == 200
    client.get("/venues/sports/padel")
    assert fake.calls == 1

    client.get("/venues/sports/squash")
    assert fake.calls == 2


def test_concurrent_cold_requests_build_once():
    """Cold misses for one key share a single build instead of each running one."""
    service._build_locks.clear()
    calls = []
    started = threading.Event()

    def build():
        calls.append(1)
        started.set()
        time.sleep(0.2)
        return {"built": len(calls)}

    results = []
    threads = [
        threading.Thread(
            target=lambda: results.append(service._cached("cold:key", build))
        )
        for _ in range(5)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 1
    assert results == [{"built": 1}] * 5


def test_per_key_ttl_keeps_long_lived_entries_fresh():
    calls = []

    def build():
        calls.append(1)
        return {"value": len(calls)}

    service._cached("h", build, ttl=3600, stale_after=86400)
    # Past the default 30 minute TTL but inside its own hour: still fresh.
    _age("h", service._CACHE_TTL_SECONDS + 1)
    assert service._cached("h", build, ttl=3600, stale_after=86400) == {"value": 1}
    assert calls == [1]


def test_keep_warm_rebuilds_only_reports_close_to_expiry(monkeypatch):
    built = []
    monkeypatch.setattr(service, "_SPORTS", ("padel", "squash"))
    monkeypatch.setattr(
        service, "_build_market_report", lambda s: built.append(("market", s)) or {}
    )
    monkeypatch.setattr(
        service, "_build_history", lambda s, d: built.append(("history", s)) or {}
    )
    monkeypatch.setattr(
        service, "_build_overview", lambda: built.append("overview") or {}
    )

    # Absent entries are due.
    assert service.refresh_due_reports() == 4
    assert "overview" in built

    # Freshly stored entries are not.
    built.clear()
    assert service.refresh_due_reports() == 0
    assert built == []

    # One expired market report is rebuilt, nothing else.
    _age("market:squash:None", service._CACHE_TTL_SECONDS)
    assert service.refresh_due_reports() == 1
    assert built[0] == ("market", "squash")


def test_keep_warm_rebuilds_well_before_a_report_goes_stale():
    # A report past the stale limit makes a visitor wait for the whole build.
    oldest = service._CACHE_TTL_SECONDS + 2 * service._KEEP_WARM_INTERVAL_SECONDS
    assert oldest < service._CACHE_STALE_SECONDS


def test_keep_warm_survives_a_failing_build(monkeypatch):
    monkeypatch.setattr(service, "_SPORTS", ("padel",))

    def boom(*_):
        raise RuntimeError("database down")

    monkeypatch.setattr(service, "_build_market_report", boom)
    monkeypatch.setattr(service, "_build_history", lambda s, d: {"ok": True})
    monkeypatch.setattr(service, "_build_overview", lambda: {})
    assert service.refresh_due_reports() == 1
    assert "market:padel:None" not in service._cache


def test_catchment_is_cached_per_pin(monkeypatch):
    from sportscanner.insights import planner

    calls = []
    monkeypatch.setattr(
        planner,
        "_build_catchment",
        lambda *args: calls.append(args) or {"venues": []},
    )
    planner.catchment("padel", 51.54651, -0.05531, 3)
    planner.catchment("padel", 51.54651, -0.05531, 3)
    planner.catchment("padel", 51.54651, -0.05531, 5)
    assert len(calls) == 2


def test_has_venue_reads_the_market_report(monkeypatch):
    monkeypatch.setattr(
        service, "market_report", lambda sport: {"venues": [{"composite_key": "abc"}]}
    )
    monkeypatch.setattr(
        service, "_build_venue_report", lambda *a: pytest.fail("built the venue report")
    )
    assert service.has_venue("padel", "abc")
    assert not service.has_venue("padel", "zzz")


def test_keep_warm_skips_a_report_a_request_is_already_rebuilding(monkeypatch):
    monkeypatch.setattr(service, "_SPORTS", ("padel",))
    built = []
    monkeypatch.setattr(
        service, "_build_market_report", lambda s: built.append(s) or {}
    )
    monkeypatch.setattr(service, "_build_history", lambda s, d: {})
    monkeypatch.setattr(service, "_build_overview", lambda: {})

    service._cache_in_flight.add("market:padel:None")
    service.refresh_due_reports()
    assert built == []
    assert "market:padel:None" in service._cache_in_flight

    service._cache_in_flight.discard("market:padel:None")
    service.refresh_due_reports()
    assert built == ["padel"]
    assert "market:padel:None" not in service._cache_in_flight


def test_a_request_does_not_start_a_second_rebuild_while_keep_warm_builds(monkeypatch):
    service._cached("k", lambda: {"value": 1})
    _age("k", service._CACHE_TTL_SECONDS + 1)
    assert service._claim("k")
    started = []
    monkeypatch.setattr(
        service.threading,
        "Thread",
        lambda *a, **kw: started.append(kw) or SimpleNamespace(start=lambda: None),
    )
    # Stale value still served instantly, but no second build is started.
    assert service._cached("k", lambda: {"value": 2}) == {"value": 1}
    assert started == []
    service._release("k")


def test_entries_past_their_stale_limit_are_dropped_on_the_next_store():
    service._store("old", {"value": 1}, 10, 20)
    _age("old", 30)
    service._store("new", {"value": 2}, 10, 20)
    assert "old" not in service._cache
    assert "new" in service._cache


def test_market_reports_are_built_one_at_a_time(monkeypatch):
    import threading
    import time

    running, most = [], []

    def build(sport, borough=None):
        running.append(sport)
        most.append(len(running))
        time.sleep(0.05)
        running.remove(sport)
        return {}

    monkeypatch.setattr(service, "_market_report_now", build)
    threads = [
        threading.Thread(target=service.market_report, args=(sport,))
        for sport in service._SPORTS
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert max(most) == 1
