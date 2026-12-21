import asyncio
from datetime import date
from types import SimpleNamespace

from sportscanner.crawlers.parsers.better.core import strategy
from sportscanner.crawlers.parsers.core.interfaces import BaseCrawler


def test_empty_responses_are_blanked_with_one_query(monkeypatch):
    day = date(2026, 12, 23)

    async def crawl(self, parameter_sets):
        for key, when in parameter_sets:
            self._on_empty_response(
                SimpleNamespace(
                    metadata=SimpleNamespace(
                        category="Badminton",
                        date=when,
                        sportsCentre=SimpleNamespace(composite_key=key),
                    )
                )
            )
        return ["live"]

    queries = []
    monkeypatch.setattr(BaseCrawler, "_send_concurrent_requests", crawl)
    monkeypatch.setattr(
        strategy,
        "populate_blank_response_for_upserts",
        lambda category, pairs: queries.append((category, pairs)) or ["blank"],
    )
    crawler = strategy.BetterStyleCrawler.__new__(strategy.BetterStyleCrawler)
    pairs = [("a", day), ("b", day), ("a", day)]
    slots = asyncio.run(crawler._send_concurrent_requests(pairs))
    assert slots == ["live", "blank"]
    assert queries == [("Badminton", {("a", day), ("b", day)})]


def test_blanks_only_cover_the_exact_venue_and_date(monkeypatch):
    def row(key, day):
        return SimpleNamespace(
            category="Badminton",
            starting_time="10:00",
            ending_time="11:00",
            date=day,
            price="",
            composite_key=key,
        )

    first, second = date(2026, 12, 23), date(2026, 12, 24)
    # The query matches keys and dates separately, so it can return other pairs.
    rows = [row("a", first), row("a", second), row("b", first), row("b", second)]
    monkeypatch.setattr(strategy.db, "get_all_rows", lambda *_: rows)
    blanks = strategy.populate_blank_response_for_upserts(
        "Badminton", {("a", first), ("b", second)}
    )
    assert [(b.composite_key, b.date) for b in blanks] == [("a", first), ("b", second)]
    assert {b.spaces for b in blanks} == {0}
