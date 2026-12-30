import asyncio
import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from sportscanner.crawlers import pipeline
from sportscanner.crawlers.parsers.gladstonego.core.prices import _quoted_venue
from sportscanner.crawlers.parsers.leisurecloud import feed as open_feed
from sportscanner.crawlers.parsers.leisurecloud.everyone_active import BADMINTON
from sportscanner.crawlers.parsers.leisurecloud.sources import (
    CHELMSFORD, CONWY, COURTSIDE, EVERYONE_ACTIVE, GLADSTONE_WEBSITE, LEEDS, SOURCES, SOUTHWARK,
    TOWER_HAMLETS, WOLVERHAMPTON,
)
from sportscanner.storage.postgres.tables import SportsVenue

VENUES = json.loads((Path(__file__).parents[2] / "sportscanner" / "venues.json").read_text())
DAY = (datetime.now(timezone.utc) + timedelta(days=3)).date()
SLUG = "alton-sports-centre"
ACTIVITY = BADMINTON[SLUG]
START = 1_500_000_000


def _venue() -> SportsVenue:
    return SportsVenue(
        composite_key="key", organisation="Everyone Active",
        organisation_website=EVERYONE_ACTIVE.organisation_website, venue_name="Alton", slug=SLUG,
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
            following = f"{EVERYONE_ACTIVE.slots_url}?afterTimestamp={last['modified']}&afterId={last['id']}"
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
        rows = asyncio.run(open_feed.crawl(EVERYONE_ACTIVE, [_venue()], list(dates), tmp_path))[0]["badminton"]
        return sorted((r.starting_time.hour, r.spaces, r.price) for r in rows)

    return _run


@pytest.mark.parametrize("source", SOURCES, ids=lambda s: s.name)
def test_every_activity_belongs_to_a_listed_centre(source):
    listed = {
        (sport, v["slug"])
        for o in VENUES if o["organisation_website"] in source.websites
        for v in o["venues"] for sport in v["sports"]
    }
    shown = {(sport, slug) for sport, ids in source.activities.items() for slug in ids}
    assert shown <= listed
    if source is not EVERYONE_ACTIVE and source.organisation_website != GLADSTONE_WEBSITE:
        assert shown == listed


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


def _council_rows(source, slug, sports, *slots, trust=True):
    venue = _venue().model_copy(update={"slug": slug, "sports": sports})
    compact = [
        {"activity": a, "start": f"{DAY}T{h:02}:00:00+00:00", "end": f"{DAY}T{h:02}:55:00+00:00",
         "free": free, "price": price}
        for a, h, free, price in slots
    ]
    return open_feed.build_rows(source, [venue], compact, [DAY], trust), compact


def test_southwark_badminton_is_open_when_it_has_a_price():
    slots = [("CWACT00001", 10, 0, 16.35), ("CWACT00001", 11, 1, 16.35), ("CWACT00001", 12, 0, None),
             ("CWACT00003", 13, 1, 17.2)]
    rows, compact = _council_rows(SOUTHWARK, "CWLC", ["badminton", "pickleball"], *slots)
    assert [(r.spaces, r.capacity) for r in rows["badminton"]] == [(1, 1), (1, 1), (0, 1)]
    assert [(r.spaces, r.price, r.indoor) for r in rows["pickleball"]] == [(1, "£17.20", True)]
    assert rows["badminton"][0].booking_url == (
        "https://southwarkcouncil.gladstonego.cloud/book/calendar/CWACT00001"
        f"?activityDate={DAY}T00:00:00.000Z"
    )
    assert open_feed.price_rule_holds(SOUTHWARK, compact)


def test_a_price_on_a_taken_single_court_ends_the_price_rule():
    slots = [("CWACT00001", 10, 0, 16.35), ("CWACT00003", 10, 0, 17.2)]
    rows, compact = _council_rows(SOUTHWARK, "CWLC", ["badminton"], *slots, trust=False)
    assert not open_feed.price_rule_holds(SOUTHWARK, compact)
    assert [r.spaces for r in rows["badminton"]] == [0]


def test_tower_hamlets_shows_both_lengths_and_keeps_sold_out_times():
    slots = [("JACT000010", 10, 3, 13.4), ("JACT000011", 10, 2, 18.05), ("JACT000011", 11, 0, None)]
    rows, _ = _council_rows(TOWER_HAMLETS, "JOSC", ["badminton"], *slots)
    assert [(r.spaces, r.price) for r in rows["badminton"]] == [(3, "£13.40"), (2, "£18.05"), (0, "")]


def test_one_broken_feed_does_not_stop_the_others(monkeypatch):
    done = []

    def load(source, _venues, _dates):
        if source is EVERYONE_ACTIVE:
            raise ValueError("down")
        done.append(source.name)
        return True

    monkeypatch.setattr(pipeline, "get_all_sports_venues", lambda _engine: [])
    monkeypatch.setattr(pipeline, "_load_open_data", load)
    assert pipeline.open_data_scraping_pipeline(SOURCES) is False
    assert done == [source.name for source in SOURCES if source is not EVERYONE_ACTIVE]


def test_a_day_without_any_price_is_unknown_not_full():
    blank = [("CBADMINTON", 10, 0, None), ("CBADMINTON", 11, 0, None)]
    slug = "chelmsfordcitysports-csac"
    assert not _council_rows(CHELMSFORD, slug, ["badminton"], *blank)[0]
    rows, _ = _council_rows(CHELMSFORD, slug, ["badminton"], *blank, ("CBADMINTON", 12, 3, 12.8))
    assert [(r.spaces, r.price) for r in rows["badminton"]] == [(0, ""), (0, ""), (3, "£12.80")]


def test_leeds_halls_are_open_when_they_have_a_price():
    rows, _ = _council_rows(
        LEEDS, "activeleeds-arml", ["badminton"], ("ARACT00001", 10, 0, 15.65), ("ARACT00001", 11, 0, None)
    )
    assert [(r.spaces, r.capacity) for r in rows["badminton"]] == [(1, 1), (0, 1)]
    assert rows["badminton"][0].booking_url.startswith("https://activeleeds.gladstonego.cloud/book/calendar/ARACT00001?")


def test_courtside_courts_are_added_up_at_the_public_price():
    slot = {
        "facilityUse": ".../facility-uses/256/individual-facility-uses/168", "remainingUses": 1,
        "startDate": f"{DAY}T10:00:00+00:00", "endDate": f"{DAY}T11:00:00+00:00",
        "offers": [{"price": 8.5}, {"price": 5.25, "ageRestriction": {"minValue": 65}}],
    }
    assert open_feed.compact_slot(slot)["price"] == 8.5
    slots = [("168", 10, 1, 8.5), ("169", 10, 0, 8.5), ("171", 10, 1, 8.5), ("168", 11, 0, 8.5)]
    rows, _ = _council_rows(COURTSIDE, "victoria-park", ["tennis"], *slots)
    assert [(r.spaces, r.price, r.indoor) for r in rows["tennis"]] == [(2, "£8.50", False), (0, "£8.50", False)]
    assert rows["tennis"][0].booking_url == f"https://tennistowerhamlets.com/book/courts/victoria-park/{DAY}"


def test_westway_adds_indoor_and_outdoor_courts():
    slots = [("162TENNIS", 10, 2, 30.0), ("162TENNIS1", 10, 1, 12.0), ("162TENNIS", 11, 1, 30.0)]
    rows, _ = _council_rows(EVERYONE_ACTIVE, "westway-sports-fitness-centre", ["tennis"], *slots)
    assert [(r.spaces, r.price, r.indoor) for r in rows["tennis"]] == [(3, "£12.00", None), (1, "£30.00", True)]


def test_times_the_feed_stops_listing_are_closed_for_every_venue(monkeypatch):
    """A hall with nothing left has no rows, so writing the rows cannot close its old times."""
    rows, _ = _council_rows(
        CHELMSFORD, "chelmsfordcitysports-csac", ["badminton"], ("CBADMINTON", 10, 3, 12.8)
    )
    venues = [
        _venue().model_copy(update={"composite_key": key, "slug": slug, "organisation_website": GLADSTONE_WEBSITE})
        for key, slug in (("a", "chelmsfordcitysports-csac"), ("b", "chelmsfordcitysports-dsc"), ("c", "oriam-oriam"))
    ]

    async def crawl(*_args):
        return rows, True

    closed = []
    monkeypatch.setattr(pipeline.open_data, "crawl", crawl)
    monkeypatch.setattr(pipeline, "fill_estimated_prices", lambda slots: slots)
    monkeypatch.setattr(pipeline, "insert_records_to_table", lambda *_: None)
    monkeypatch.setattr(pipeline, "record_slot_history", lambda *_: None)
    monkeypatch.setattr(
        pipeline, "close_unlisted_slots", lambda _table, keys, dates, before: closed.append((keys, dates)) or 0
    )
    assert pipeline._load_open_data(CHELMSFORD, venues, [DAY])
    assert closed == [(["a", "b"], [DAY])]


@pytest.mark.parametrize("source", SOURCES, ids=lambda s: s.name)
def test_no_activity_is_shown_at_two_centres(source):
    for venues in source.activities.values():
        ids = [activity for found in venues.values() for activity in found]
        assert len(ids) == len(set(ids))


def test_courtside_parks_link_to_the_booking_site_of_their_area():
    rows, _ = _council_rows(COURTSIDE, "millhouses-park", ["tennis"], ("54", 10, 1, 7.0), ("55", 10, 1, 7.0))
    assert [r.spaces for r in rows["tennis"]] == [2]
    assert rows["tennis"][0].booking_url == f"https://tennissheffield.com/book/courts/millhouses-park/{DAY}"


def test_padel_at_a_courtside_park_is_apart_from_its_tennis():
    slots = [("158", 10, 1, 7.0), ("259", 10, 1, 20.0), ("260", 10, 1, 20.0)]
    rows, _ = _council_rows(COURTSIDE, "king-edward-memorial-park", ["tennis", "padel"], *slots)
    assert [(r.spaces, r.price) for r in rows["tennis"]] == [(1, "£7.00")]
    assert [(r.category, r.spaces, r.price) for r in rows["padel"]] == [("Padel", 2, "£20.00")]


def test_wolverhampton_halls_follow_the_price_and_tennis_is_outdoor():
    slots = [("ABADMINTON", 10, 0, 12.0), ("ABADMINTON", 11, 0, None), ("ACOURTTENLITT", 10, 1, 12.0),
             ("ABASKETBALL", 10, 0, None)]
    rows, compact = _council_rows(WOLVERHAMPTON, "wvactive-aldersley", ["badminton", "tennis"], *slots)
    assert [(r.spaces, r.indoor) for r in rows["badminton"]] == [(1, True), (0, True)]
    assert [(r.spaces, r.indoor) for r in rows["tennis"]] == [(1, False)]
    assert open_feed.price_rule_holds(WOLVERHAMPTON, compact)


def test_conwy_tennis_courts_are_added_up():
    slots = [("TIHTN01", 10, 1, 13.15), ("TIHTN20", 10, 1, 13.15), ("TIHTN01", 11, 0, 13.15), ("TIHTN20", 11, 1, 13.15)]
    rows, _ = _council_rows(CONWY, "conwy-colwynbay", ["tennis"], *slots)
    assert [r.spaces for r in rows["tennis"]] == [2, 1]


def test_a_quote_replaces_the_feeds_price_for_its_own_day_only():
    slots = [
        open_feed.compact_slot(_item("a", 1, hour=10)["data"]),
        open_feed.compact_slot(_item("b", 1, hour=11)["data"]),
        open_feed.compact_slot(_item("c", 1, hour=12, free=0, price=0)["data"]),
    ]
    start = datetime.fromisoformat(slots[0]["start"]).astimezone(open_feed._LONDON).time()
    full = datetime.fromisoformat(slots[2]["start"]).astimezone(open_feed._LONDON).time()
    quotes = {
        ("key", ACTIVITY, DAY, start): 13.0,
        ("key", ACTIVITY, DAY + timedelta(days=1), time(11)): 99.0,
        ("key", ACTIVITY, DAY, full): 13.0,
    }
    rows = open_feed.build_rows(EVERYONE_ACTIVE, [_venue()], slots, [DAY], quotes=quotes)
    assert [r.price for r in rows["badminton"]] == ["£13.00", "£12.50"]


def test_feed_venues_are_quoted_only_where_the_booking_site_answers():
    angel = _quoted_venue("tma-angel", GLADSTONE_WEBSITE)
    assert angel["host"] == "tma.gladstonego.cloud"
    assert angel["activity_ids"]["pickleball"] == ("ALACT00011",)
    assert _quoted_venue("JOSC", TOWER_HAMLETS.organisation_website)["host"].startswith("towerhamlets")
    assert _quoted_venue("JOSC", "https://example.com") is None
    # Read by the Gladstone Go crawler, so it keeps its site id.
    assert _quoted_venue("oneleisure-sivi", GLADSTONE_WEBSITE)["site_id"]
