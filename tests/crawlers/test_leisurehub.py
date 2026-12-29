import json
from datetime import date, time
from pathlib import Path

from sportscanner.crawlers.parsers.core.schemas import (
    AdditionalRequestMetadata,
    RawResponseData,
    RequestDetailsWithMetadata,
)
from sportscanner.crawlers.parsers.leisurehub.badminton.scraper import (
    LeisureHubBadmintonCrawler,
)
from sportscanner.crawlers.parsers.leisurehub.core.sites import (
    LEISURE_HUB_ORGANISATION_WEBSITES,
    LEISURE_HUB_SITES,
)
from sportscanner.crawlers.parsers.leisurehub.core.strategy import (
    LeisureHubBadmintonRequestStrategy,
    LeisureHubResponseParserStrategy,
    is_badminton_activity,
)
from sportscanner.storage.postgres.tables import SportsVenue
from sportscanner.storage.postgres.utils import generate_composite_key

REPO = Path(__file__).parents[2]
VENUES = json.loads((REPO / "sportscanner" / "venues.json").read_text())
ROCHDALE_WEBSITE = "https://www.yourtrustrochdale.co.uk"
FIFE_WEBSITE = "https://www.fifeleisure.org.uk"


def _venue(slug: str, website: str = ROCHDALE_WEBSITE) -> SportsVenue:
    return SportsVenue(
        composite_key=generate_composite_key([website, slug]),
        organisation="test",
        organisation_website=website,
        venue_name=slug,
        slug=slug,
        postcode="OL10 4TW",
        address="test",
        latitude=53.5962,
        longitude=-2.227386,
        sports=["badminton"],
    )


def _raw(venue: SportsVenue, rows: list) -> RawResponseData:
    site = LEISURE_HUB_SITES[venue.slug]
    base = site["base_url"]
    return RawResponseData(
        content=rows,
        status_code=200,
        headers={},
        requestMetadata=RequestDetailsWithMetadata(
            url=f"{base}/api/Sites/{site['site_id']}/Timetables/ActivityBookings?date=2026-12-09&pid=0",
            headers={},
            metadata=AdditionalRequestMetadata(
                category="Badminton",
                date=date(2026, 12, 9),
                price=None,
                booking_url=f"{base}/Public/Bookings/",
                sportsCentre=venue,
                provider_site_id=str(site["site_id"]),
            ),
        ),
    )


def _row(**overrides) -> dict:
    row = {
        "EventType": 0,
        "SiteId": 6,
        "ActivityCode": "2005",
        "LocationCode": "0501",
        "LocationDescription": "Sports Hall",
        "PeriodNumber": 1,
        "GroupCode": "001       ",
        "CourseCode": None,
        "TicketId": 0,
        "TicketPrices": None,
        "TicketActivityId": None,
        "TicketActive": False,
        "CourseType": None,
        "Sequence": 0,
        "DisplayName": "Badminton",
        "ActivityGroupId": "70ab9766-1c75-4327-9d3d-8c0fb0753609",
        "ActivityGroupDescription": "Badminton - 55 mins (booking includes 5 min set up time)",
        "TermsAndConditionsUrl": None,
        "ActivityDescription": "Badminton",
        "StartTime": "2026-12-09T21:00:00",
        "EndTime": "2026-12-09T22:00:00",
        "TotalPlaces": 4,
        "AvailablePlaces": 4,
        "AvailablePlaceLocationDescription": "Court",
        "AvailablePlacesLocationDescription": "Courts",
        "UseNotifyMeLists": True,
        "UseBookingSequence": False,
        "BookableType": 0,
        "ApplicableFilters": [],
        "ImageUrl": None,
        "PriceStruct": None,
        "PriceBand": None,
        "Price": 15.9,
        "SubLocationGroups": None,
        "DurationDescription": "1 hour",
        "StartSales": "0001-01-01T00:00:00",
        "EndSales": "2026-12-09T21:00:00",
        "EnableSales": True,
        "UntilEndWarningEnabled": False,
        "UntilEndWarningText": None,
        "Instructor": None,
    }
    row.update(overrides)
    return row


def test_request_strategy_uses_the_registry_tenant():
    strategy = LeisureHubBadmintonRequestStrategy()

    reqs = strategy.generate_request_details(
        _venue("heywood-sports-village"), date(2026, 12, 9)
    )
    assert len(reqs) == 1
    assert (
        reqs[0].url
        == "https://yourtrustrochdaleolb.co.uk/LhWeb/api/Sites/6/Timetables/ActivityBookings"
        "?date=2026/12/09&pid=0"
    )
    assert reqs[0].metadata.category == "Badminton"
    assert reqs[0].metadata.provider_site_id == "6"
    assert (
        reqs[0].metadata.booking_url
        == "https://yourtrustrochdaleolb.co.uk/LhWeb/Public/Bookings/?site=6&_dat=2026-12-09"
    )

    # Fife serves the path prefix lower-cased; keep whatever the tenant serves.
    fife = strategy.generate_request_details(
        _venue("carnegie-leisure-centre", FIFE_WEBSITE), date(2026, 12, 9)
    )[0]
    assert fife.url.startswith(
        "https://fifeleisure.fife.gov.uk/lhweb/api/Sites/3/Timetables/ActivityBookings"
    )

    # A venue that is not in the registry must not be guessed at.
    assert (
        strategy.generate_request_details(
            _venue("some-other-leisure-centre"), date(2026, 12, 9)
        )
        == []
    )


def test_badminton_matching_excludes_pickleball_shared_courts():
    assert is_badminton_activity("Badminton", "Badminton")
    assert is_badminton_activity(
        "Badminton - 55 mins (booking includes 5 min set up time)", "Badminton"
    )
    assert is_badminton_activity(
        "Max 4 players - Badminton is a fast-paced racket sport played by two", "Badminton"
    )
    # Several tenants book pickleball on the same courts and describe it by
    # naming badminton, so the exclusion has to beat the badminton match.
    assert not is_badminton_activity(
        "Pickleball is a paddle sport that combines elements of tennis, badminton "
        "and table tennis.",
        "Pickleball",
    )
    assert not is_badminton_activity("Squash 40", "Squash")
    assert not is_badminton_activity(None, None)


def test_response_parsing_maps_court_bookings():
    venue = _venue("heywood-sports-village")
    parser = LeisureHubResponseParserStrategy()
    rows = [
        _row(),
        _row(
            DisplayName="Pickleball",
            ActivityGroupDescription="Pickleball is a paddle sport that combines elements "
            "of tennis, badminton and table tennis.",
            StartTime="2026-12-09T18:00:00",
            EndTime="2026-12-09T19:00:00",
        ),
        _row(
            StartTime="2026-12-09T22:00:00",
            EndTime="2026-12-09T23:00:00",
            AvailablePlaces=0,
            TotalPlaces=0,
            Price=11.6,
        ),
    ]

    slots = parser.parse(_raw(venue, rows))

    assert len(slots) == 2
    assert slots[0].category == "Badminton"
    assert slots[0].starting_time == time(21, 0)
    assert slots[0].ending_time == time(22, 0)
    assert slots[0].date == date(2026, 12, 9)
    assert slots[0].price == "£15.90"
    assert slots[0].spaces == 4
    # AvailablePlaces counts player places on the court booking, not courts.
    assert slots[0].spaces_unit == "place"
    assert slots[0].composite_key == venue.composite_key
    assert slots[0].booking_url.endswith("/Public/Bookings/")
    # Booked-out rows are still emitted so the frontend can show them.
    assert slots[1].spaces == 0
    assert slots[1].price == "£11.60"


def test_unpriced_row_does_not_discard_the_day():
    # Rochdale lists its pool hoist with `Price: null` next to the courts.
    venue = _venue("heywood-sports-village")
    rows = [
        _row(),
        _row(DisplayName="Pool hoist", ActivityGroupDescription="", Price=None),
        _row(StartTime="2026-12-09T22:00:00", Price=None),
    ]
    slots = LeisureHubResponseParserStrategy().parse(_raw(venue, rows))
    # A blank price is estimated later by fill_estimated_prices().
    assert [slot.price for slot in slots] == ["£15.90", ""]


def test_response_parsing_honours_a_tenant_activity_filter(monkeypatch):
    from sportscanner.crawlers.parsers.leisurehub.core import sites

    venue = _venue("heywood-sports-village")
    monkeypatch.setitem(
        sites.LEISURE_HUB_SITES,
        venue.slug,
        {**sites.LEISURE_HUB_SITES[venue.slug], "activity_filter": "court hire"},
    )
    parser = LeisureHubResponseParserStrategy()
    rows = [
        _row(ActivityGroupDescription="Court hire - badminton", DisplayName="Court"),
        _row(ActivityGroupDescription="Badminton club night", DisplayName="Badminton"),
    ]
    slots = parser.parse(_raw(venue, rows))
    assert len(slots) == 1
    assert slots[0].starting_time == time(21, 0)


def test_empty_payload_returns_no_slots():
    parser = LeisureHubResponseParserStrategy()
    assert parser.parse(_raw(_venue("heywood-sports-village"), [])) == []


def test_crawler_is_not_bound_to_one_organisation():
    # One crawler serves every operator, so its venue queries must be scoped by
    # the registry rather than a single organisation_website.
    crawler = LeisureHubBadmintonCrawler()
    all_slugs = set()
    all_websites = set()
    for org in VENUES:
        if org["organisation_website"] not in LEISURE_HUB_ORGANISATION_WEBSITES:
            continue
        all_websites.add(org["organisation_website"])
        for venue in org["venues"]:
            assert venue["slug"] in LEISURE_HUB_SITES, (
                f"{venue['slug']} is in venues.json but not in the registry"
            )
            all_slugs.add(venue["slug"])
            assert set(venue["sports"]) <= {"badminton", "pickleball", "squash"}
    assert all_slugs == set(LEISURE_HUB_SITES)
    assert all_websites == set(LEISURE_HUB_ORGANISATION_WEBSITES)
    assert crawler.organisation_website not in all_websites


def test_registry_entries_have_a_host_and_site_id():
    for slug, site in LEISURE_HUB_SITES.items():
        assert site["base_url"].startswith("https://"), slug
        assert not site["base_url"].endswith("/"), slug
        assert isinstance(site["site_id"], int) and site["site_id"] > 0, slug


def test_one_request_serves_every_sport(monkeypatch):
    import asyncio

    import httpx

    from sportscanner.crawlers.parsers.leisurehub import all_sports

    venue = _venue("the-laura-trott-leisure-centre")
    venue.sports = ["badminton", "pickleball", "squash"]

    def row(name):
        return _row(DisplayName=name, ActivityGroupDescription="Badminton and more")

    calls = []

    def answer(request):
        calls.append(str(request.url))
        names = ("Badminton (55 minutes)", "Pickleball (55 minutes)")
        return httpx.Response(200, json=[row(n) for n in (*names, "Squash Coaching")])

    monkeypatch.setattr(
        all_sports,
        "httpxAsyncClient",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(answer)),
    )
    slots = asyncio.run(all_sports.crawl([venue], [date(2026, 12, 9)]))
    assert len(calls) == 1
    # Coaching is not court hire, even though its name mentions squash.
    assert {sport: len(found) for sport, found in slots.items()} == {
        "badminton": 1,
        "pickleball": 1,
        "squash": 0,
    }
