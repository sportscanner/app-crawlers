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
from sportscanner.crawlers.parsers.mytimeactive.core.strategy import (
    GladstoneGoResponseParserStrategy,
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
        tenant = GLADSTONE_TENANTS[venue["slug"]]
        for sport in venue["sports"]:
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
