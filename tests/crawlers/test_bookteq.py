import asyncio
import json
from datetime import date, datetime, timezone
from pathlib import Path

import httpx
import pytest

from sportscanner.crawlers.parsers.bookteq import feed
from sportscanner.crawlers.parsers.bookteq.venues import BOOKTEQ_VENUES
from sportscanner.storage.postgres.tables import SportsVenue

VENUES = json.loads((Path(__file__).parents[2] / "sportscanner" / "venues.json").read_text())
DAY = date(2027, 6, 10)
NOW = datetime(2027, 6, 8, 12, 0, tzinfo=timezone.utc)
BASE = "https://school.bookteq.com/api/open-active"


def _facility(court: str, name: str, place: str = "place-1") -> dict:
    return {
        "name": name,
        "url": f"https://widget.bookteq.com/school/book-online/{court}",
        "location": {"@id": f"{BASE}/place/{place}"},
        "identifier": court,
    }


def _slot(court: str, hour: int, free: int = 1, price: float = 12, closes: str = "PT1H") -> dict:
    return {
        "facilityUse": f"{BASE}/x/facility-uses/{court}",
        "startDate": f"2027-06-10T{hour:02}:00:00+00:00",
        "endDate": f"2027-06-10T{hour + 1:02}:00:00+00:00",
        "remainingUses": free,
        "offers": [
            {
                "price": price,
                "validFromBeforeStartDate": "P14D",
                "validThroughBeforeStartDate": closes,
            }
        ],
    }


def _update(id_: str, data: dict) -> dict:
    return {"id": id_, "state": "updated", "data": data}


@pytest.fixture
def venue(monkeypatch) -> SportsVenue:
    monkeypatch.setitem(BOOKTEQ_VENUES, "school", {"operator": "school", "place_id": "place-1"})
    return SportsVenue(
        composite_key="key",
        organisation="School",
        organisation_website="https://school.bookteq.com",
        venue_name="School",
        slug="school",
        postcode="AB1 2CD",
        address="",
        latitude=0,
        longitude=0,
        sports=["badminton"],
    )


def test_registry_matches_venues_json():
    listed = {
        venue["slug"]: organisation["organisation_website"]
        for organisation in VENUES
        for venue in organisation["venues"]
        if organisation["organisation_website"].endswith(".bookteq.com")
    }
    assert listed == {
        slug: f"https://{entry['operator']}.bookteq.com" for slug, entry in BOOKTEQ_VENUES.items()
    }


@pytest.mark.parametrize(
    "name, sport",
    [
        ("Badminton Court 1 ", "badminton"),
        ("Pickleball Court 2", "pickleball"),
        ("Squash Court", "squash"),
        ("Tennis Court 1 (Floodlit)", "tennis"),
        ("Table Tennis", None),
        ("Gold Member Badminton Court 2", None),
        ("zBadminton Court 1", None),
        ("Badminton Court 1 (24/25)", None),
        ("Badminton Courts (all)", None),
        ("Badminton Court 1&2 ", None),
        ("1/2 Badminton Court Half Hall", None),
        ("Tennis/Netball Court ", None),
        ("Sports Hall", None),
    ],
)
def test_only_single_public_courts_count(name, sport):
    assert feed.sport_of_court(name) == sport


def _rows(venue, *slots):
    courts = {
        c: {"place": "place-1", "sport": "badminton", "url": f"https://book/{c}"} for c in "ab"
    }
    return feed.build_slots(venue, courts, [feed.compact_slot(s) for s in slots], [DAY], NOW)


def test_free_courts_are_added_up_in_uk_time(venue):
    rows = _rows(venue, _slot("a", 17, price=14), _slot("b", 17, price=12.5))["badminton"]
    assert [(r.starting_time.hour, r.spaces, r.price) for r in rows] == [(18, 2, "£12.50")]


def test_booked_and_too_late_to_book_courts_are_not_free(venue):
    # Court b needs three days' notice and the slot is two days away.
    rows = _rows(venue, _slot("a", 17, free=0), _slot("b", 17, closes="P3D"))["badminton"]
    assert [r.spaces for r in rows] == [0]
    rows = _rows(venue, _slot("a", 17, free=0), _slot("b", 17))["badminton"]
    assert [(r.spaces, r.booking_url) for r in rows] == [(1, "https://book/b")]


def test_second_run_only_reads_changes(venue, tmp_path, monkeypatch):
    pages = {
        f"{BASE}/facility-uses": {
            "items": [_update("a", _facility("a", "Badminton Court 1"))],
            "next": f"{BASE}/facility-uses?end",
        },
        f"{BASE}/facility-uses?end": {"items": [], "next": f"{BASE}/facility-uses?end"},
        f"{BASE}/slots": {
            "items": [
                _update("1", _slot("a", 17)),
                _update("2", _slot("a", 18)),
                _update("3", _slot("other-court", 18)),
            ],
            "next": f"{BASE}/slots?after=3",
        },
        f"{BASE}/slots?after=3": {"items": [], "next": f"{BASE}/slots?after=3"},
    }
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url).rstrip("="))
        return httpx.Response(200, json=pages[asked[-1]])

    client = httpx.AsyncClient
    monkeypatch.setattr(
        feed.httpx,
        "AsyncClient",
        lambda **kwargs: client(transport=httpx.MockTransport(answer), **kwargs),
    )

    def run():
        asked.clear()
        rows = asyncio.run(feed.crawl([venue], [DAY], tmp_path))[0]["badminton"]
        return [(row.starting_time.hour, row.spaces) for row in rows]

    first = run()
    assert [hour for hour, _ in first] == [18, 19]
    assert f"{BASE}/slots" in asked

    # One slot is sold, the other withdrawn.
    pages[f"{BASE}/slots?after=3"] = {
        "items": [_update("1", _slot("a", 17, free=0)), {"id": "2", "state": "deleted"}],
        "next": f"{BASE}/slots?after=5",
    }
    pages[f"{BASE}/slots?after=5"] = {"items": [], "next": f"{BASE}/slots?after=5"}
    assert run() == [(18, 0)]
    assert f"{BASE}/slots" not in asked

    # A new court is listed: its older slots were skipped, so everything is read again.
    pages[f"{BASE}/facility-uses"]["items"].append(_update("b", _facility("b", "Badminton Court 2")))
    run()
    assert f"{BASE}/slots" in asked


def test_times_bookteq_stops_listing_are_closed(venue, monkeypatch):
    """It drops a time once the notice period starts. With no other free time there are
    no rows to write, and the old one stayed on the site as free."""
    from sportscanner.crawlers import pipeline

    async def crawl(*_args):
        return {sport: [] for sport in feed.SPORTS}, [venue]

    closed = []
    monkeypatch.setattr(pipeline, "get_all_sports_venues", lambda _engine: [venue])
    monkeypatch.setattr(pipeline, "crawl_bookteq", crawl)
    monkeypatch.setattr(pipeline, "fill_estimated_prices", lambda slots: slots)
    monkeypatch.setattr(pipeline, "record_slot_history", lambda *_: None)
    monkeypatch.setattr(
        pipeline,
        "close_unlisted_slots",
        lambda table, keys, dates, before: closed.append((table.__tablename__, keys)) or 0,
    )
    pipeline.bookteq_scraping_pipeline()
    assert ("badminton", ["key"]) in closed and ("tennis", []) in closed


def test_a_feed_address_is_not_a_booking_link():
    facility = _facility("a", "Squash Court")
    assert feed._court(facility, {"place-1"})["url"] == facility["url"]
    facility["url"] = "https://school.bookteq.com/api/open-active/place/1"
    assert feed._court(facility, {"place-1"})["url"] is None
