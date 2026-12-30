import asyncio
import json
from datetime import date, time
from pathlib import Path

import pytest

from sportscanner.crawlers.parsers.core.schemas import (
    AdditionalRequestMetadata,
    RawResponseData,
    RequestDetailsWithMetadata,
)
from sportscanner.crawlers.parsers.gladstonego.core.strategy import (
    GladstoneGoBadmintonRequestStrategy,
    GladstoneGoPadelRequestStrategy,
    GladstoneGoPickleballRequestStrategy,
)
from sportscanner.crawlers.parsers.gladstonego.core.venues import GLADSTONE_TENANTS
from sportscanner.crawlers.parsers.leisurecloud.sources import GLADSTONE_SLUGS
from sportscanner.crawlers.parsers.mytimeactive.core.strategy import (
    GladstoneGoResponseParserStrategy,
)
from sportscanner.crawlers.parsers.placesleisure.core.open_feed import (
    ACTIVITIES as FEED_ACTIVITIES,
)
from sportscanner.storage.postgres.tables import SportsVenue

REPO = Path(__file__).parents[2]
VENUES = json.loads((REPO / "sportscanner" / "venues.json").read_text())
ORGANISATION = "Gladstone Go"
ORGANISATION_WEBSITE = "https://www.gladstonego.cloud"


def _venue(slug: str, sports: list[str] | None = None) -> SportsVenue:
    return SportsVenue(
        composite_key="00000000",
        organisation=ORGANISATION,
        organisation_website=ORGANISATION_WEBSITE,
        venue_name=slug,
        slug=slug,
        postcode="EH5 2HF",
        address="test",
        latitude=55.97,
        longitude=-3.23,
        sports=sports or ["badminton"],
    )


def test_registry_reconciles_with_venues_json():
    venues = next(o["venues"] for o in VENUES if o["organisation"] == ORGANISATION)
    for venue in venues:
        if venue["slug"] in GLADSTONE_SLUGS:
            continue
        tenant = GLADSTONE_TENANTS[venue["slug"]]
        for sport in venue["sports"]:
            if venue["slug"] in FEED_ACTIVITIES.get(sport, {}):
                continue  # read from the Places Leisure feed
            assert tenant["activity_ids"].get(sport), (
                venue["slug"],
                sport,
            )


def test_registry_activity_ids_are_per_sport():
    scotstoun = GLADSTONE_TENANTS["glasgow-club-scotstoun"]
    assert scotstoun["activity_ids"]["padel"]
    assert scotstoun["activity_ids"]["badminton"]
    assert scotstoun["activity_ids"]["padel"] != scotstoun["activity_ids"]["badminton"]


def test_badminton_request_window_and_one_request_per_activity():
    strategy = GladstoneGoBadmintonRequestStrategy()
    assert strategy.category == "Badminton"

    requests = strategy.generate_request_details(
        _venue("edinburghleisure-aplc"), date(2026, 12, 10), token="mock_jwt"
    )

    # One request per activity id: tenants list the same courts once per
    # duration/price variant, and the parser sums everything in one response.
    assert len(requests) == 2
    assert all(
        "activityIDs=" in req.url
        and "," not in req.url.split("activityIDs=")[1].split("&")[0]
        for req in requests
    )
    assert (
        requests[0].url
        == "https://edinburghleisure.gladstonego.cloud/api/availability/V2/sessions"
        "?siteIds=APLC&activityIDs=APLC00000002205&webBookableOnly=false"
        "&dateFrom=2026-12-10T00:00:00&dateTo=2026-12-10T23:59:59"
    )
    assert requests[0].headers["Cookie"] == "Jwt=mock_jwt"
    assert requests[0].metadata.category == "Badminton"
    assert requests[0].metadata.date == date(2026, 12, 10)
    assert requests[0].metadata.provider_site_id == "APLC"
    assert (
        requests[0].metadata.booking_url
        == "https://edinburghleisure.gladstonego.cloud/book/calendar"
        "/APLC00000002205?activityDate=2026-12-10"
    )


def test_badminton_request_skips_venues_without_the_sport():
    strategy = GladstoneGoBadmintonRequestStrategy()
    assert (
        strategy.generate_request_details(_venue("unknown-venue"), date(2026, 12, 10))
        == []
    )
    # Padel-only tenant.
    assert (
        strategy.generate_request_details(_venue("xcite-bathgate"), date(2026, 12, 10))
        == []
    )


def test_padel_request_is_limited_to_one_day():
    strategy = GladstoneGoPadelRequestStrategy()
    requests = strategy.generate_request_details(
        _venue("xcite-bathgate", ["padel"]), date(2026, 12, 10), token="mock_jwt"
    )
    assert len(requests) == 1
    assert (
        requests[0].url
        == "https://westlothian.gladstonego.cloud/api/availability/V2/sessions"
        "?siteIds=BSC&activityIDs=BLCPTEN&webBookableOnly=false&dateFrom=2026-12-10T00:00:00"
        "&dateTo=2026-12-10T23:59:59"
    )
    assert requests[0].metadata.category == "Padel"

    # Stapleford has two padel activity ids (peak/off-peak).
    stapleford = strategy.generate_request_details(
        _venue("stapleford-community-pavilion", ["padel"]), date(2026, 12, 10)
    )
    assert len(stapleford) == 2


def test_pickleball_request_targets_registered_pickleball_ids():
    strategy = GladstoneGoPickleballRequestStrategy()
    requests = strategy.generate_request_details(
        _venue("edinburghleisure-aplc", ["badminton", "pickleball"]),
        date(2026, 12, 11),
    )
    assert [req.metadata.category for req in requests] == ["Pickleball", "Pickleball"]
    assert [req.url.split("activityIDs=")[1].split("&")[0] for req in requests] == [
        "APLC00000002650",
        "APLC00000002651",
    ]
    # Badminton-following venues with no pickleball activity ids are skipped.
    assert (
        strategy.generate_request_details(
            _venue("activeleeds-arml"), date(2026, 12, 11)
        )
        == []
    )


def test_parser_drops_other_sites_and_non_bookable_sessions():
    parser = GladstoneGoResponseParserStrategy()
    request = RequestDetailsWithMetadata(
        url="https://edinburghleisure.gladstonego.cloud/api/availability/V2/sessions",
        headers={},
        payload={},
        token=None,
        cookies=None,
        metadata=AdditionalRequestMetadata(
            category="Badminton",
            date=date(2026, 12, 10),
            price="",
            booking_url="https://edinburghleisure.gladstonego.cloud/book/calendar/APLC1?activityDate=2026-12-10",
            sportsCentre=_venue("edinburghleisure-aplc"),
            provider_site_id="APLC",
        ),
    )

    def session(site_id, bookable, start, end, in_centre):
        return {
            "id": "APLC1",
            "name": "Badminton 55min",
            "date": start[:10],
            "siteId": site_id,
            "webBookable": bookable,
            "slotCount": 1,
            "locations": [
                {
                    "locationNameToDisplay": "Court 1",
                    "slots": [
                        {
                            "startTime": start,
                            "endTime": end,
                            "availability": {"inCentre": in_centre, "virtual": 0},
                            "status": "Available" if in_centre else "Unavailable",
                        }
                    ],
                }
            ],
        }

    content = [
        session("APLC", True, "2026-12-10T09:00:00Z", "2026-12-10T09:54:59Z", 1),
        # Second court, same time: availability is summed per time slot.
        session("APLC", True, "2026-12-10T09:00:00Z", "2026-12-10T09:54:59Z", 1),
        # Not web bookable: dropped.
        session("APLC", False, "2026-12-10T10:00:00Z", "2026-12-10T10:54:59Z", 1),
        # Different site: dropped.
        session("XXXX", True, "2026-12-10T11:00:00Z", "2026-12-10T11:54:59Z", 1),
        # Different date: dropped.
        session("APLC", True, "2026-12-11T09:00:00Z", "2026-12-11T09:54:59Z", 1),
    ]

    slots = parser.parse(
        RawResponseData(
            status_code=200, headers={}, requestMetadata=request, content=content
        )
    )

    # 09:00Z is 09:00 local in December.
    assert [(s.starting_time, s.ending_time, s.spaces) for s in slots] == [
        (time(9, 0), time(9, 55), 2)
    ]
    assert slots[0].category == "Badminton"
    assert slots[0].date == date(2026, 12, 10)
    assert (
        slots[0].booking_url
        == "https://edinburghleisure.gladstonego.cloud/book/calendar/APLC1?activityDate=2026-12-10"
    )


@pytest.mark.parametrize("skip, contacted", [("gladstonego-blocked", False), ("", True)])
def test_cloud_machines_do_not_contact_operators_that_block_them(monkeypatch, skip, contacted):
    from sportscanner.crawlers.parsers.gladstonego.core import crawler as module
    from sportscanner.crawlers.parsers.gladstonego.core.venues import CLOUD_BLOCKED_HOSTS
    from sportscanner.crawlers.parsers.gladstonego.padel.scraper import GladstoneGoPadelCrawler

    slug, tenant = next(
        (slug, tenant)
        for slug, tenant in GLADSTONE_TENANTS.items()
        if tenant["host"] in CLOUD_BLOCKED_HOSTS and tenant["activity_ids"].get("padel")
    )
    hosts = []
    monkeypatch.setattr(module.settings, "CRAWL_SKIP_PROVIDERS", skip)
    monkeypatch.setattr(module, "get_anonymous_jwt", lambda host, log_label: hosts.append(host))
    venue = _venue(slug, ["padel"])

    assert asyncio.run(GladstoneGoPadelCrawler()._crawl_async([venue], [date(2026, 12, 22)])) == []
    assert hosts == ([tenant["host"]] if contacted else [])


def test_venues_read_from_open_data_are_not_crawled(monkeypatch):
    from sportscanner.crawlers.parsers.gladstonego.badminton.scraper import (
        GladstoneGoBadmintonCrawler,
    )
    from sportscanner.crawlers.parsers.gladstonego.core import crawler as module

    hosts, errors = [], []
    monkeypatch.setattr(module, "get_anonymous_jwt", lambda host, log_label: hosts.append(host))
    monkeypatch.setattr(module.logging, "error", errors.append)
    venue = _venue("activeleeds-aire", ["badminton"])
    assert asyncio.run(GladstoneGoBadmintonCrawler()._crawl_async([venue], [date(2026, 12, 28)])) == []
    assert hosts == errors == []


def test_a_court_taken_by_another_activity_is_not_free():
    """Venue 360, 2026-12-29: the slot kept inCentre=1 while its status said Unavailable."""

    def court(status, in_centre):
        slot = {
            "startTime": "2026-12-29T09:00:00Z",
            "endTime": "2026-12-29T09:54:59Z",
            "availability": {"inCentre": in_centre, "virtual": 0},
            "status": status,
        }
        return {"locationNameToDisplay": "Court", "slots": [slot]}

    request = GladstoneGoBadmintonRequestStrategy().generate_request_details(
        _venue("venue360-ho", ["badminton"]), date(2026, 12, 29)
    )[0]

    def spaces(*courts):
        content = [
            {
                "id": "SHALLBAD002",
                "name": "Badminton Court",
                "date": "2026-12-29",
                "siteId": "HO",
                "webBookable": True,
                "slotCount": len(courts),
                "locations": list(courts),
            }
        ]
        slots = GladstoneGoResponseParserStrategy().parse(
            RawResponseData(
                status_code=200, headers={}, requestMetadata=request, content=content
            )
        )
        return [slot.spaces for slot in slots]

    assert spaces(court("Unavailable", 1), court("Unavailable", 0)) == [0]
    assert spaces(court("Unavailable", 1), court("Available", 1)) == [1]


def test_public_price_ignores_concessions_and_unset_prices():
    from sportscanner.crawlers.parsers.gladstonego.core.prices import public_price

    def levels(*prices):
        return {"priceLevels": [{"id": "X", "price": {"inCentre": p}} for p in prices]}

    assert public_price(levels(6.0, 7.5)) == 7.5
    assert public_price(levels(0.0)) is None
    assert public_price({"priceLevels": []}) is None


def test_saved_price_is_used_for_its_activity_day_and_time(monkeypatch):
    """Venue 360 showed an average of other venues instead of its evening price."""
    from datetime import datetime, time

    from sportscanner.crawlers.parsers.core.schemas import UnifiedParserSchema
    from sportscanner.crawlers.parsers.gladstonego.core import crawler as module
    from sportscanner.crawlers.parsers.gladstonego.tennis.scraper import (
        GladstoneGoTennisCrawler,
    )

    day = date(2026, 12, 29)
    next_week = date(2027, 1, 5)  # Dearer: prices rise on 1 January.
    evening = time(18, 0)
    venue = _venue("venue360-ho", ["tennis"])
    monkeypatch.setattr(module, "get_anonymous_jwt", lambda *a, **k: "jwt")
    monkeypatch.setattr(
        module,
        "load_prices",
        lambda: {
            (venue.composite_key, "ITENNIS60", day, evening): 24.7,
            (venue.composite_key, "OTENNIS60", day, evening): 15.1,
            (venue.composite_key, "ITENNIS60", next_week, evening): 26.0,
            (venue.composite_key, "ITENNIS60", next_week, time(9, 0)): 18.0,
        },
    )

    async def fetched(self, client, request, parser):
        return [
            UnifiedParserSchema(
                category="Tennis", starting_time=start, ending_time=time(start.hour + 1),
                date=day, price="", spaces=1, composite_key=venue.composite_key,
                last_refreshed=datetime.now(), booking_url=request.metadata.booking_url,
            )
            for start in (time(9, 0), evening)
        ]

    monkeypatch.setattr(GladstoneGoTennisCrawler, "_fetch_and_transform", fetched)
    slots = asyncio.run(GladstoneGoTennisCrawler().ScraperCoroutines([venue], [day]))
    assert [(s.booking_url.split("/")[-1].split("?")[0], s.price) for s in slots] == [
        ("ITENNIS60", ""), ("ITENNIS60", "£24.70"),
        ("OTENNIS60", ""), ("OTENNIS60", "£15.10"),
    ]
