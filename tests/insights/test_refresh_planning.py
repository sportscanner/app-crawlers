from datetime import date
from types import SimpleNamespace

import pytest

from sportscanner.insights import refresh_planning


def _limited(seconds):
    return SimpleNamespace(status_code=429, headers={"Retry-After": str(seconds)})


@pytest.fixture
def sleeps(monkeypatch):
    slept = []
    monkeypatch.setattr(refresh_planning, "_waited_seconds", 0.0)
    monkeypatch.setattr(refresh_planning.time, "sleep", slept.append)
    return slept


def test_waits_out_the_full_cool_off(monkeypatch, sleeps):
    ok = SimpleNamespace(status_code=200, headers={})
    replies = iter([_limited(1200), ok])
    monkeypatch.setattr(refresh_planning, "_get_page", lambda *_: next(replies))
    assert refresh_planning._get_page_with_wait({}) is ok
    assert sleeps == [1205]


def test_gives_up_once_the_wait_budget_is_spent(monkeypatch, sleeps):
    monkeypatch.setattr(refresh_planning, "_get_page", lambda *_: _limited(3000))
    with pytest.raises(refresh_planning.PlanItRateLimited):
        refresh_planning._get_page_with_wait({})
    assert sum(sleeps) <= refresh_planning._MAX_TOTAL_WAIT_SECONDS


def _application(url, status="Undecided", description="Two padel courts", **extra):
    return {
        "url": url,
        "status": status,
        "borough": "Camden",
        "submitted": "2026-11-01",
        "description": description,
        **extra,
    }


def test_merge_replaces_changed_and_keeps_the_rest():
    existing = [
        _application("a"),
        _application("b", description="Tennis lights", submitted="2026-10-01"),
    ]
    changed = [
        _application("a", status="Permitted"),
        _application("c", description="New hall", submitted="2026-12-01"),
        # The same scheme registered twice counts once.
        _application("d", description="new  HALL", submitted="2026-12-01"),
    ]
    merged = refresh_planning._merge(changed, existing)
    assert [(a["url"], a["status"]) for a in merged] == [
        ("c", "Undecided"),
        ("a", "Permitted"),
        ("b", "Undecided"),
    ]


def test_fetch_asks_only_for_changes_and_continues_short_pages(monkeypatch):
    rows = [{"uid": i} for i in range(5)]
    asked = []

    def reply(params):
        asked.append(params)
        batch = rows[params["index"] : params["index"] + 2]
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"total": 5, "records": batch},
        )

    monkeypatch.setattr(refresh_planning, "_get_page_with_wait", reply)
    assert refresh_planning._fetch_nationwide("padel", date(2026, 12, 18)) == rows
    assert [p["index"] for p in asked] == [0, 2, 4]
    assert {p["different_start"] for p in asked} == {"2026-12-18"}


def test_incomplete_download_is_an_error(monkeypatch):
    empty = SimpleNamespace(
        status_code=200,
        raise_for_status=lambda: None,
        json=lambda: {"total": 5, "records": []},
    )
    monkeypatch.setattr(refresh_planning, "_get_page_with_wait", lambda _: empty)
    with pytest.raises(RuntimeError):
        refresh_planning._fetch_nationwide("padel")
