"""A slow site gets a second chance, and a provider that returns nothing is
visible on the GitHub run."""
import asyncio
from datetime import date

import httpx
import pytest

from sportscanner.crawlers.parsers.core.interfaces import BaseCrawler
from sportscanner.crawlers.parsers.stratfordpadel.core.strategy import fetch_cuadro_raw


def _client(*outcomes):
    """Each outcome is an exception class to raise or a JSON body to return."""
    remaining = list(outcomes)

    def handler(request):
        outcome = remaining.pop(0)
        if isinstance(outcome, type):
            raise outcome("dropped", request=request)
        return httpx.Response(200, json=outcome)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return client, remaining


def _crawler():
    return BaseCrawler(None, None, "https://site.test")


@pytest.mark.parametrize("error", [httpx.ReadTimeout, httpx.RemoteProtocolError])
def test_dropped_reply_is_retried(error):
    client, remaining = _client(error, {"ok": 1})
    response = asyncio.run(_crawler()._get_with_5xx_retry(client, "https://x.test", {}))
    assert response.json() == {"ok": 1}
    assert not remaining


def test_dropped_reply_is_retried_only_once():
    client, remaining = _client(httpx.ReadTimeout, httpx.ReadTimeout, {"ok": 1})
    with pytest.raises(httpx.ReadTimeout):
        asyncio.run(_crawler()._get_with_5xx_retry(client, "https://x.test", {}))
    assert len(remaining) == 1


def test_stratford_grid_is_retried():
    client, _ = _client(httpx.ReadTimeout, {"d": {"Columnas": [1]}})
    raw = asyncio.run(fetch_cuadro_raw(client, "key", date(2026, 12, 25)))
    assert raw == {"Columnas": [1]}


@pytest.mark.parametrize(
    "on_github, slots, warns",
    [("true", [], True), ("true", ["slot"], False), ("", [], False)],
)
def test_empty_provider_warns_on_github_only(monkeypatch, capsys, on_github, slots, warns):
    monkeypatch.setenv("GITHUB_ACTIONS", on_github)
    crawler = _crawler()

    async def scrape(venues, dates):
        return slots

    crawler.ScraperCoroutines = scrape
    crawler.get_venues_by_sport_offering = lambda sport: ["venue"]
    result = asyncio.run(crawler.coroutines([date.today()], "squash", delta=None))
    assert result == slots
    # GitHub only reads the command at the start of a line.
    lines = capsys.readouterr().out.splitlines()
    assert any(l.startswith("::warning title=No squash slots::") for l in lines) == warns
