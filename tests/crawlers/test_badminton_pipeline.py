import asyncio
import re
import threading

import pytest

from sportscanner.crawlers import pipeline


@pytest.fixture
def saved(monkeypatch):
    """The badminton pipeline with no providers and no database."""

    async def nothing():
        return []

    for name in dir(pipeline):
        if re.search(r"ScraperCoroutines$", name):
            monkeypatch.setattr(pipeline, name, lambda *_args: nothing())
    calls = {}
    monkeypatch.setattr(pipeline, "flatten_responses", lambda r: [s for x in r for s in x])
    monkeypatch.setattr(pipeline, "fill_estimated_prices", lambda slots: slots)
    monkeypatch.setattr(pipeline, "delete_past_slots", lambda _table: None)
    monkeypatch.setattr(pipeline, "record_slot_history", lambda *_args: None)
    monkeypatch.setattr(
        pipeline, "insert_records_to_table", lambda s, _t: calls.update(upsert=s)
    )
    monkeypatch.setattr(
        pipeline,
        "truncate_by_composite_key_and_reload",
        lambda s, _t: calls.update(reload=s),
    )
    return calls


def test_tower_hamlets_runs_alongside_the_other_providers(saved, monkeypatch):
    tower_hamlets_started = threading.Event()
    better_started = threading.Event()

    async def better():
        better_started.set()
        assert await asyncio.to_thread(tower_hamlets_started.wait, 5)
        return ["better"]

    async def tower_hamlets():
        tower_hamlets_started.set()
        assert await asyncio.to_thread(better_started.wait, 5)
        return ["tower hamlets"]

    monkeypatch.setattr(
        pipeline, "BetterLeisureBadmintonScraperCoroutines", lambda _d: better()
    )
    monkeypatch.setattr(
        pipeline, "TowerHamletsBadmintonScraperCoroutines", lambda _d: tower_hamlets()
    )

    assert pipeline.badminton_scraping_pipeline()
    assert saved == {"upsert": ["better"], "reload": ["tower hamlets"]}


def test_failed_tower_hamlets_login_still_saves_the_rest(saved, monkeypatch):
    async def better():
        return ["better"]

    monkeypatch.setattr(
        pipeline, "BetterLeisureBadmintonScraperCoroutines", lambda _d: better()
    )
    monkeypatch.setattr(
        pipeline, "TowerHamletsBadmintonScraperCoroutines", lambda _d: []
    )

    assert pipeline.badminton_scraping_pipeline()
    assert saved == {"upsert": ["better"], "reload": []}
