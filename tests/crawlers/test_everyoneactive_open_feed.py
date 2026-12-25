import asyncio
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from sportscanner.crawlers.parsers.everyoneactive import open_feed
from sportscanner.crawlers.parsers.everyoneactive.activities import ACTIVITY_IDS, BADMINTON
from sportscanner.storage.postgres.tables import SportsVenue

VENUES = json.loads((Path(__file__).parents[2] / "sportscanner" / "venues.json").read_text())
DAY = (datetime.now(timezone.utc) + timedelta(days=3)).date()
SLUG = "alton-sports-centre"
ACTIVITY = BADMINTON[SLUG]
START = 1_500_000_000


def _venue() -> SportsVenue:
    return SportsVenue(
        composite_key="key", organisation="Everyone Active",
        organisation_website=open_feed.ORGANISATION_WEBSITE, venue_name="Alton", slug=SLUG,
        postcode="GU34 1ST", address="", latitude=0, longitude=0, sports=["badminton"],
    )


def _item(id_, modified, hour=10, free=2, price=12.5, activity=ACTIVITY, day=DAY, state="updated"):
    return {
        "id": id_, "modified": modified, "state": state,
        "data": None if state == "deleted" else {
            "facilityUse": f"https://data.everyoneactive.com/OpenActive/api/facility-uses/{activity}",
            "startDate": f"{day}T{hour:02}:00:00+00:00", "endDate": f"{day}T{hour:02}:55:00+00:00",
            "remainingUses": free, "offers": [{"price": price}],
        },
    }


class Feed:
    """A feed of two rows a page, ordered by when each row last changed."""

    def __init__(self, items):
        self.items, self.asked = items, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.asked.append(url)
        query = parse_qs(urlsplit(url).query)
        after = (int(query.get("afterTimestamp", [0])[0]), query.get("afterId", [""])[0])
        rows = sorted(self.items, key=lambda i: (i["modified"], i["id"]))
        page = [i for i in rows if (i["modified"], i["id"]) > after][:2]
        following = url
        if page:
            last = page[-1]
            following = f"{open_feed.SLOTS_URL}?afterTimestamp={last['modified']}&afterId={last['id']}"
        return httpx.Response(200, json={"items": page, "next": following})

    def change(self, item):
        self.items = [i for i in self.items if i["id"] != item["id"]] + [item]


@pytest.fixture
def run(monkeypatch, tmp_path):
    client = httpx.AsyncClient

    def _run(feed, dates=(DAY,)):
        monkeypatch.setattr(
            open_feed.httpx, "AsyncClient",
            lambda **kw: client(transport=httpx.MockTransport(feed), **kw),
        )
        feed.asked.clear()
        rows = asyncio.run(open_feed.crawl([_venue()], list(dates), tmp_path))["badminton"]
        return sorted((r.starting_time.hour, r.spaces, r.price) for r in rows)

    return _run


def test_every_activity_belongs_to_a_listed_centre():
    listed = {
        v["slug"]
        for o in VENUES if o["organisation_website"] == open_feed.ORGANISATION_WEBSITE
        for v in o["venues"]
    }
    assert {slug for ids in ACTIVITY_IDS.values() for slug in ids} <= listed


def test_full_read_then_only_changes(run):
    many = [_item(f"other{n}", START + n * 40_000, activity="999GYM") for n in range(60)]
    feed = Feed(many + [
        _item("a", START + 5, hour=10),
        _item("b", START + 1_100_000, hour=11, free=0),
        _item("c", START + 2_399_000, hour=12),
    ])
    hour = datetime.fromisoformat(f"{DAY}T10:00:00+00:00").astimezone(open_feed._LONDON).hour
    assert run(feed) == [(hour, 2, "£12.50"), (hour + 1, 0, "£12.50"), (hour + 2, 2, "£12.50")]

    feed.change(_item("a", START + 9_000_000, hour=10, free=1))
    feed.change(_item("c", START + 9_000_001, state="deleted"))
    assert run(feed) == [(hour, 1, "£12.50"), (hour + 1, 0, "£12.50")]
    assert len(feed.asked) == 2  # the changes, then the empty end


def test_a_row_changed_during_the_full_read_keeps_its_newest_state(run):
    feed = Feed([_item(f"x{n}", START + n * 50_000, activity="999GYM") for n in range(40)]
                + [_item("a", START + 1, free=3)])
    served = feed.__call__

    def busy(request):
        if len(feed.asked) == 30:
            feed.change(_item("a", START + 8_000_000, free=0))
        return served(request)

    busy.asked = feed.asked
    run(busy)
    assert [spaces for _, spaces, _ in run(feed)] == [0]


def test_times_not_on_sale_yet_are_left_out_but_sold_out_ones_stay(run):
    feed = Feed([_item("soon", START, hour=9, free=0, price=0), _item("full", START + 1, hour=10, free=0)])
    assert [spaces for _, spaces, _ in run(feed)] == [0]


def test_days_beyond_public_booking_are_not_called_full(run):
    today = datetime.now(open_feed._LONDON).date()
    last, later = (today + timedelta(days=open_feed.BOOKING_DAYS + n) for n in (0, 1))
    feed = Feed([_item("last", START, hour=10, free=0, day=last), _item("later", START + 1, free=0, day=later)])
    assert run(feed, (last, later)) == []
    feed.change(_item("open", START + 9, hour=11, free=1, day=last))
    assert [spaces for _, spaces, _ in run(feed, (last, later))] == [0, 1]
