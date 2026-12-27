"""ClubSpark is off by default; set CLUBSPARK_ENABLED=True to run it.

ClubSpark reads the LTA's public availability endpoint, which answers only a UK
residential IP (local_residential.py). It is off by default because no UK
residential IP is available right now. Data centre jobs never touch it either
(CRAWL_SKIP_PROVIDERS). Setting the flag True brings it back on the residential path.
"""

import asyncio
from datetime import date

import pytest

from sportscanner.crawlers import local_residential
from sportscanner.crawlers.parsers.clubspark.padel.scraper import ClubSparkPadelCrawler
from sportscanner.crawlers.parsers.clubspark.tennis import scraper
from sportscanner.variables import Settings


def test_off_by_default():
    assert Settings.model_fields["CLUBSPARK_ENABLED"].default is False


@pytest.mark.parametrize("crawler", [scraper.ClubSparkTennisCrawler, ClubSparkPadelCrawler])
def test_disabled_crawler_sends_nothing(monkeypatch, crawler):
    monkeypatch.setattr(scraper.settings, "CLUBSPARK_ENABLED", False)

    def refuse(*args, **kwargs):
        raise AssertionError("a request client was opened")

    monkeypatch.setattr(scraper, "httpxAsyncClient", refuse)
    slots = asyncio.run(crawler().ScraperCoroutines([object()], [date(2026, 12, 26)]))
    assert slots == []


def test_disabled_by_default_leaves_it_out(monkeypatch):
    monkeypatch.setattr(local_residential.settings, "CLUBSPARK_ENABLED", False)
    names = local_residential._selected_providers(None)
    assert "clubspark" not in names and "mytimeactive" in names
    with pytest.raises(SystemExit):
        local_residential._selected_providers("clubspark")


def test_enabled_includes_it(monkeypatch):
    monkeypatch.setattr(local_residential.settings, "CLUBSPARK_ENABLED", True)
    assert "clubspark" in local_residential._selected_providers(None)
    assert "clubspark" in local_residential._selected_providers("clubspark")
