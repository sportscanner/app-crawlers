from types import SimpleNamespace

import pytest

from sportscanner.crawlers.parsers.core import interfaces


class Crawler(interfaces.BaseCrawler):
    def __init__(self, website):
        self.organisation_website = website


def venue(website, slug):
    return SimpleNamespace(organisation_website=website, slug=slug)


@pytest.fixture
def queries(monkeypatch):
    rows = [venue("a", "a1"), venue("b", "b1"), venue("a", "a2")]
    calls = []

    def get_all_rows(_engine, table, expression):
        calls.append(expression)
        return rows

    monkeypatch.setattr(interfaces, "_venue_lookups", {})
    monkeypatch.setattr(interfaces.db, "get_all_rows", get_all_rows)
    return calls


def slugs(website, sport):
    return [v.slug for v in Crawler(website).get_venues_by_sport_offering(sport)]


def test_providers_share_one_query_and_get_only_their_own_venues(queries):
    assert slugs("a", "padel") == ["a1", "a2"]
    assert slugs("b", "padel") == ["b1"]
    assert slugs("unknown", "padel") == []
    assert len(queries) == 1


def test_each_sport_is_queried_separately(queries):
    slugs("a", "padel")
    slugs("a", "tennis")
    assert len(queries) == 2


def test_lookup_is_refreshed_after_its_lifetime(queries, monkeypatch):
    slugs("a", "padel")
    monkeypatch.setattr(interfaces, "_VENUE_LOOKUP_TTL_SECONDS", 0)
    slugs("a", "padel")
    assert len(queries) == 2


def test_a_failed_query_is_not_remembered(queries, monkeypatch):
    working = interfaces.db.get_all_rows

    def fail(*_args, **_kwargs):
        raise RuntimeError("database is full")

    monkeypatch.setattr(interfaces.db, "get_all_rows", fail)
    with pytest.raises(RuntimeError):
        slugs("a", "padel")
    monkeypatch.setattr(interfaces.db, "get_all_rows", working)
    assert slugs("a", "padel") == ["a1", "a2"]
