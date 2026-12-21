import asyncio
from datetime import date

from sportscanner.crawlers.helpers import SportscannerCrawlerBot
from sportscanner.crawlers.parsers.towerhamlets.badminton import scraper
from sportscanner.crawlers.parsers.towerhamlets.core import authenticate


def test_login_timeout_is_retried_and_does_not_raise(monkeypatch):
    calls = []

    def timeout():
        calls.append(1)
        raise TimeoutError("Page.goto: Timeout 30000ms exceeded.")

    monkeypatch.setattr(authenticate, "_read_jwt_from_booking_page", timeout)

    assert authenticate.get_authorization_token() is None
    assert len(calls) == authenticate.LOGIN_ATTEMPTS


def test_login_succeeds_on_second_attempt(monkeypatch):
    outcomes = iter([None, "token"])
    monkeypatch.setattr(
        authenticate, "_read_jwt_from_booking_page", lambda: next(outcomes)
    )

    assert authenticate.get_authorization_token() == "token"


def test_failed_login_skips_provider_without_failing_the_pipeline(monkeypatch):
    monkeypatch.setattr(scraper, "get_authorization_token", lambda: None)

    pending = scraper.coroutines([date(2026, 12, 22)])

    assert asyncio.run(SportscannerCrawlerBot(pending)) == []
