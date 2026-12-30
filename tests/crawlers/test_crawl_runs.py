"""Each Playtomic run leaves a record of what it reached."""

from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from sportscanner.crawlers import local_residential
from sportscanner.crawlers.crawl_runs import KEEP_DAYS, recent_runs, record_run
from sportscanner.storage.postgres.tables import CrawlRun

TODAY = date(2026, 12, 30)


@pytest.fixture()
def engine():
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as conn:
        conn.exec_driver_sql("ATTACH ':memory:' AS public")
    return engine


def _run(started_at, **counts):
    return CrawlRun(
        provider="playtomic", sport="padel", started_at=started_at,
        finished_at=started_at, outcome="ok", **counts,
    )


def test_runs_are_saved_newest_first_and_old_ones_dropped(engine):
    now = datetime.now(timezone.utc)
    assert recent_runs(engine, "playtomic", 48) == []
    record_run(engine, _run(now - timedelta(days=KEEP_DAYS + 1)))
    record_run(engine, _run(now - timedelta(hours=2), venues_reached=240))
    record_run(engine, _run(now, venues_reached=10))

    assert [r["venues_reached"] for r in recent_runs(engine, "playtomic", 720)] == [10, 240]
    assert len(recent_runs(engine, "playtomic", 1)) == 1
    assert recent_runs(engine, "matchi", 720) == []


def _refresh(monkeypatch, answers, state):
    """Run the paced refresh with one canned answer per venue slug."""
    venues = [
        SimpleNamespace(slug=slug, venue_name=slug, latitude=53.5, longitude=-2.2)
        for slug in answers
    ]

    class _Crawler:
        def __init__(self, **kwargs):
            pass

        def get_venues_by_sport_offering(self, sport):
            return venues

        async def crawl_venue_dates(self, client, venue, tenant_id, dates, semaphore):
            answer = answers[venue.slug]
            if answer == "slow":
                raise asyncio.TimeoutError
            return answer

    monkeypatch.setattr(local_residential, "PlaytomicPadelCrawler", _Crawler)
    monkeypatch.setattr(local_residential, "_playtomic_freshness", dict)
    monkeypatch.setattr(
        local_residential, "SLUG_TO_TENANT_ID",
        {slug: "id" for slug in answers if slug != "unknown"},
    )
    asyncio.run(
        local_residential._playtomic_padel_coroutine(
            [TODAY, TODAY + timedelta(days=1)], state
        )
    )
    return local_residential._playtomic_run


def test_a_run_counts_each_kind_of_answer(monkeypatch):
    state = {}
    run = _refresh(
        monkeypatch,
        {
            "open": (["slot", "slot"], False),
            "empty": ([], False),
            "blocked": ([], True),
            "slow": "slow",
            "unknown": ([], False),
        },
        state,
    )
    assert run.outcome == "ok"
    assert (run.venues_total, run.venues_selected, run.venues_reached) == (4, 4, 2)
    assert (run.venues_with_times, run.venues_empty) == (1, 1)
    assert (run.venues_blocked, run.venues_timed_out, run.slots) == (1, 1, 2)
    assert run.venues_never_tried == 0
    # A venue that cannot be asked must not hold a place in the queue.
    assert "unknown" not in state["playtomic"]["venue_attempts"]


def test_a_run_stopped_by_blocks_says_so(monkeypatch):
    run = _refresh(monkeypatch, {f"v{i}": ([], True) for i in range(8)}, {})
    assert run.outcome == "blocked"
    assert run.venues_blocked == local_residential.PLAYTOMIC_MAX_CONSECUTIVE_BLOCKED
    assert run.venues_never_tried == 8 - run.venues_blocked


def test_saving_never_breaks_the_crawl(monkeypatch):
    saved = []
    monkeypatch.setattr(local_residential, "_playtomic_run", _run(datetime.now(timezone.utc)))
    monkeypatch.setattr(local_residential, "record_run", lambda engine, run: saved.append(run))
    local_residential._save_playtomic_run(dry_run=True)
    assert saved == []
    local_residential._save_playtomic_run(dry_run=False)
    local_residential._save_playtomic_run(dry_run=False, failed_since=datetime.now())
    assert [run.outcome for run in saved] == ["ok", "failed"]

    def _down(engine, run):
        raise RuntimeError("database away")

    monkeypatch.setattr(local_residential, "record_run", _down)
    local_residential._save_playtomic_run(dry_run=False)


def test_every_padel_venue_is_askable_and_comes_round_within_four_runs():
    from sportscanner.crawlers.parsers.playtomic.core.strategy import SLUG_TO_TENANT_ID

    listed = json.loads(Path("sportscanner/venues.json").read_text())
    venues = [
        SimpleNamespace(slug=v["slug"], **v["location"])
        for provider in listed
        if provider["organisation"] == "Playtomic"
        for v in provider["venues"]
        if "padel" in v["sports"]
    ]
    assert [v.slug for v in venues if v.slug not in SLUG_TO_TENANT_ID] == []
    london = sum(local_residential._is_core_venue(v) for v in venues)
    places = local_residential.PLAYTOMIC_PACED_VENUES - london
    assert len(venues) - london <= 4 * places
