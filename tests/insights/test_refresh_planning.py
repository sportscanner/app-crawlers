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
