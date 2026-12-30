"""Booking platforms let clubs type anything as their name: "OPEN ALL DAY EVERYDAY!"."""

import re
from datetime import date, datetime

import pytest

from sportscanner import opening_soon as soon
from tests.test_disabled_venues import sync_venues

PROBLEMS = {
    "promotion": re.compile(
        r"coming soon|now open|opening\b|open (all|24|for)|24 ?h(ou)?rs|\boffer\b|£|\d%|discount|reduction|book now|tournament only",
        re.I,
    ),
    "separator": re.compile(r"[|@•–’]|^\s|\s$|\s\s"),
    "company suffix": re.compile(r"\b(ltd|limited)\b\.?$", re.I),
    "postcode": re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]? \d[A-Z]{2}\b"),
    "exclamation mark": re.compile(r"!$"),
    "shouting": re.compile(r"\b(PADEL|CLUB|CENTRE|SPORTS?|TENNIS|LEISURE)\b"),
}
# Really called this.
ALLOWED = {"Game4Padel Golf It!"}


def problems(name: str) -> list:
    return [] if name in ALLOWED else [what for what, found in PROBLEMS.items() if found.search(name)]


def test_every_venue_name_is_only_a_name():
    names = [row["venue_name"] for row in sync_venues.wanted_rows().values()]
    assert {name: problems(name) for name in names if problems(name)} == {}


@pytest.mark.parametrize("name", [
    "AF Active Padel - OPEN ALL DAY EVERYDAY!", "Loco Padel Club - Opening 19/12", "D1 PADEL",
    "Sandwell Padel - Festive Offer (25% reduction)", "Colwick Padel Ltd", "Level 7 | Ayr",
    "White Heron - Whittern Farms, Lyonshall, HR5 3JA",
])
def test_the_names_we_once_imported_are_caught(name):
    assert problems(name)


def test_opening_soon_ends_on_the_opening_day(monkeypatch):
    assert set(soon.OPENING_SOON) <= set(sync_venues.active_rows())
    monkeypatch.setattr(soon, "OPENING_SOON", {"a": date(2026, 12, 31), "b": None})
    monkeypatch.setattr(soon, "now_london", lambda: datetime(2026, 12, 30, 23, 59))
    assert soon.opening_soon("a") and soon.opening_soon("b") and not soon.opening_soon("c")
    monkeypatch.setattr(soon, "now_london", lambda: datetime(2026, 12, 31))
    assert not soon.opening_soon("a")
