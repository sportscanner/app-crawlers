from __future__ import annotations

import asyncio
from datetime import date, timedelta
from types import SimpleNamespace

import httpx
import pytest

from sportscanner.crawlers.anonymize import proxies
from sportscanner.crawlers.local_residential import _playtomic_sport_dates
from sportscanner.crawlers.parsers.playtomic.core import strategy

VENUE = SimpleNamespace(slug="test-venue", venue_name="Test Venue")


@pytest.fixture(autouse=True)
def _fresh_gate():
    strategy._request_gate.reset()
    yield
    strategy._request_gate.reset()


async def _fetch(fetcher, client=None):
    return await fetcher.fetch_venue_date(
        client=client,
        venue=VENUE,
        tenant_id="00000000-0000-0000-0000-000000000000",
        fetch_date=date(2026, 11, 2),
        semaphore=asyncio.Semaphore(4),
    )


@pytest.mark.asyncio
async def test_sports_share_one_request_queue(monkeypatch):
    sent = []

    async def _empty(*args, **kwargs):
        sent.append(asyncio.get_running_loop().time())
        return SimpleNamespace(json=lambda: [])

    monkeypatch.setattr(strategy, "get_with_proxy_fallback_on_403", _empty)
    fetchers = [
        strategy.PlaytomicAvailabilityFetcher(sport_id=s, min_request_interval=0.05)
        for s in ("PADEL", "TENNIS", "PICKLEBALL")
    ]
    await asyncio.gather(*(_fetch(f) for f in fetchers for _ in range(2)))

    gaps = [b - a for a, b in zip(sent, sent[1:])]
    assert len(sent) == 6
    assert min(gaps) >= 0.04


@pytest.mark.asyncio
async def test_a_block_is_sent_once_then_everything_stops():
    calls = []

    def _forbidden(request):
        calls.append(request)
        return httpx.Response(403)

    padel = strategy.PlaytomicAvailabilityFetcher(min_request_interval=0)
    tennis = strategy.PlaytomicAvailabilityFetcher("TENNIS", min_request_interval=0)
    async with httpx.AsyncClient(transport=httpx.MockTransport(_forbidden)) as client:
        for _ in range(20):
            with pytest.raises(strategy.PlaytomicBlockedError):
                await _fetch(padel, client)
        with pytest.raises(strategy.PlaytomicBlockedError):
            await _fetch(tennis, client)

    assert len(calls) == strategy._BLOCKS_BEFORE_STOPPING


@pytest.mark.asyncio
async def test_other_providers_still_get_their_retry(monkeypatch):
    attempts = []

    class _Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return None

        async def get(self, *args, **kwargs):
            attempts.append(kwargs["impersonate"])
            return SimpleNamespace(status_code=403, headers={})

    monkeypatch.setattr(proxies, "AsyncSession", _Session)
    transport = httpx.MockTransport(lambda request: httpx.Response(403))
    async with httpx.AsyncClient(transport=transport) as client:
        await proxies.get_with_proxy_fallback_on_403(client, "https://example.com")
    assert len(attempts) == len(proxies._IMPERSONATE_PROFILES)


def test_playtomic_sport_dates_follow_the_tiers():
    horizon = [date(2026, 11, 2) + timedelta(days=i) for i in range(15)]
    assert _playtomic_sport_dates(horizon[:2], horizon) == horizon[:2]
    assert _playtomic_sport_dates(horizon[:7], horizon) == horizon[:7]
    assert _playtomic_sport_dates(horizon[:2] + horizon[7:10], horizon) == (
        horizon[:2] + horizon[7:]
    )
    assert _playtomic_sport_dates(horizon[:10], horizon[:10]) == horizon[:10]
