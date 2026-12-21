"""A dead tenant host is skipped after a few connection failures, while the
other hosts of the same multi-tenant crawler keep being fetched."""
import asyncio

import httpx
import pytest

from sportscanner.crawlers.parsers.core.interfaces import (
    HOST_BREAKER_MIN_SAMPLE,
    BaseCrawler,
    _CircuitBreaker,
)
from sportscanner.crawlers.parsers.core.schemas import RequestDetailsWithMetadata


class _Parser:
    def parse(self, raw):
        return ["slot"]


def _crawler() -> BaseCrawler:
    crawler = BaseCrawler.__new__(BaseCrawler)
    BaseCrawler.__init__(crawler, None, None, "multi-tenant")
    crawler._circuit_breaker = _CircuitBreaker()
    return crawler


def test_dead_host_is_skipped_but_live_host_is_not():
    calls = {"dead.example": 0, "live.example": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls[request.url.host] += 1
        if request.url.host == "dead.example":
            raise httpx.ConnectTimeout("dropped", request=request)
        return httpx.Response(200, json=[{"slot": 1}])

    async def run():
        crawler = _crawler()
        results = []
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            for i in range(10):
                for host in ("dead.example", "live.example"):
                    req = RequestDetailsWithMetadata(url=f"https://{host}/api/{i}", headers={})
                    results.append(await crawler._fetch_and_transform(client, req, _Parser()))
        return crawler, results

    crawler, results = asyncio.run(run())
    assert calls["dead.example"] == HOST_BREAKER_MIN_SAMPLE
    assert calls["live.example"] == 10
    # Half of all requests failed, but only because of one host: the
    # provider-wide breaker must not stop the healthy host.
    assert sum(1 for r in results if r) == 10
    assert crawler._host_breakers["dead.example"].tripped
    assert not crawler._host_breakers["live.example"].tripped


def _limited_crawler(monkeypatch):
    from sportscanner.crawlers.parsers.core import interfaces

    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(interfaces.asyncio, "sleep", sleep)
    crawler = interfaces.BaseCrawler.__new__(interfaces.BaseCrawler)
    return crawler, waits


class _Replies:
    def __init__(self, *replies):
        self.replies = list(replies)

    async def get(self, url, headers=None):
        status, reply_headers = self.replies.pop(0)
        return httpx.Response(
            status, headers=reply_headers, request=httpx.Request("GET", url)
        )


def test_429_is_waited_out(monkeypatch):
    crawler, waits = _limited_crawler(monkeypatch)
    client = _Replies((429, {"Retry-After": "7"}), (429, {}), (200, {}))
    response = asyncio.run(crawler._get_with_5xx_retry(client, "https://x.test", {}))
    assert response.status_code == 200
    assert waits == [7.0, crawler.retry_429_default_seconds]


def test_lasting_429_is_an_error_not_an_empty_answer(monkeypatch):
    crawler, _ = _limited_crawler(monkeypatch)
    client = _Replies(*[(429, {})] * 4)
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(crawler._get_with_5xx_retry(client, "https://x.test", {}))
