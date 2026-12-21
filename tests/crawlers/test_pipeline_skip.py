from datetime import date

from sportscanner.crawlers import pipeline


def test_unless_skipped_never_calls_a_skipped_scraper(monkeypatch):
    calls = []

    def scraper(dates):
        calls.append(dates)
        return "coroutine"

    dates = [date(2026, 12, 21)]
    monkeypatch.setattr(
        pipeline.settings, "CRAWL_SKIP_PROVIDERS", "everyoneactive, matchi"
    )
    assert pipeline.unless_skipped("matchi", scraper, dates) == []
    assert calls == []
    assert pipeline.unless_skipped("clubspark", scraper, dates) == ["coroutine"]
    assert calls == [dates]

    monkeypatch.setattr(pipeline.settings, "CRAWL_SKIP_PROVIDERS", "")
    assert pipeline.unless_skipped("matchi", scraper, dates) == ["coroutine"]
