import json
from datetime import datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from sqlalchemy.dialects import postgresql

from sportscanner.crawlers.parsers.placesleisure.core import open_feed
from sportscanner.storage.postgres import database
from sportscanner.storage.postgres.tables import BadmintonMasterTable

VENUES = json.loads((Path(__file__).parents[2] / "sportscanner" / "venues.json").read_text())
LONDON = ZoneInfo("Europe/London")
TODAY = datetime.now(LONDON).date()
SLUG = "tooting-leisure-centre"
VENUE = SimpleNamespace(slug=SLUG, composite_key="key", sports=["badminton"])


def _slot(day=1, hour=10, free=0, price=20.4, slug=SLUG):
    start = datetime.combine(TODAY + timedelta(days=day), time(hour), LONDON)
    return {
        "activity": open_feed.ACTIVITIES["badminton"][slug][0],
        "start": start.isoformat(),
        "end": (start + timedelta(minutes=55)).isoformat(),
        "free": free,
        "price": price,
    }


def _rows(*slots, courts=6, venue=VENUE):
    rows = open_feed.build_rows([venue], slots, TODAY, {("badminton", "key"): courts})
    return [(r.spaces, r.capacity) for r in rows["badminton"]]


def test_the_three_answers():
    assert _rows(_slot(free=1)) == [(6, 6)]
    assert _rows(_slot(free=0)) == [(1, 1)]
    assert _rows(_slot(price=None)) == [(0, None)]


def test_a_hall_split_over_two_activities_has_no_total():
    venue = SimpleNamespace(slug="malden-centre", composite_key="key", sports=["badminton"])
    assert _rows(_slot(free=1, slug="malden-centre"), venue=venue) == [(1, 1)]


def test_times_match_the_booking_site():
    # A different end would store every time twice.
    row = open_feed.build_rows([VENUE], [_slot()], TODAY, {})["badminton"][0]
    assert (row.starting_time, row.ending_time) == (time(10), time(10, 54, 59))


def test_a_day_without_prices_is_not_sold_out_unless_it_is_near():
    assert _rows(_slot(day=2, price=None)) == [(0, None)]
    assert _rows(_slot(day=4, price=None)) == []
    assert _rows(_slot(day=4, price=None), _slot(day=4, hour=12)) == [(0, None), (1, 1)]
    assert _rows(_slot(day=open_feed.FEED_DAYS)) == []


def test_every_activity_belongs_to_a_venue_that_offers_the_sport():
    sports = {
        v["slug"]: v["sports"]
        for o in VENUES
        if o["organisation_website"] in open_feed.SOURCE.websites
        for v in o["venues"]
    }
    for sport, venues in open_feed.ACTIVITIES.items():
        assert all(sport in sports[slug] for slug in venues)


def test_a_time_opens_its_own_activity_and_day_on_the_booking_site():
    venue = SimpleNamespace(slug=open_feed.TRIANGLE, composite_key="key", sports=["tennis"])
    slot = _slot() | {"activity": open_feed.ACTIVITIES["tennis"][venue.slug][0]}
    row = open_feed.build_rows([venue], [slot], TODAY, {})["tennis"][0]
    assert row.booking_url == (
        f"https://placesleisure.gladstonego.cloud/book/calendar/{slot['activity']}"
        f"?activityDate={row.date}T00:00:00.000Z"
    )
    assert (row.spaces, row.indoor) == (1, False)


def test_which_sports_the_feed_alone_decides_about():
    assert open_feed.is_counted("badminton", SLUG)
    assert not open_feed.is_counted("tennis", "chessington-sports-centre")
    assert not open_feed.is_counted("badminton", open_feed.TRIANGLE)


def test_an_unknown_count_does_not_overwrite_a_real_one(monkeypatch):
    sent = []

    class _Session:
        def __init__(self, _engine): ...
        def __enter__(self): return self
        def __exit__(self, *exc): ...
        def exec(self, statement): sent.append(statement)
        def commit(self): ...

    monkeypatch.setattr(database, "Session", _Session)
    rows = open_feed.build_rows([VENUE], [_slot()], TODAY, {})["badminton"]
    database.refresh_open_slots(rows, BadmintonMasterTable)
    sql = str(sent[0].compile(dialect=postgresql.dialect()))
    assert "least(public.badminton.spaces, public.badminton.capacity" in sql
    assert len(sent) == 1  # no statement that closes other rows
