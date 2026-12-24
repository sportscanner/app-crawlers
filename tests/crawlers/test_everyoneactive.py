import asyncio
import json
from datetime import date, datetime, time
from pathlib import Path
from types import SimpleNamespace

from sportscanner.crawlers.parsers.core.schemas import (
    AdditionalRequestMetadata,
    RawResponseData,
    RequestDetailsWithMetadata,
    UnifiedParserSchema,
)
from sportscanner.crawlers.parsers.everyoneactive.badminton.scraper import (
    BADMINTON_ACTIVITY_IDS,
    EveryoneActiveBadmintonRequestStrategy,
)
from sportscanner.crawlers.parsers.everyoneactive.core import crawler as ea_crawler
from sportscanner.crawlers.parsers.everyoneactive.core.strategy import (
    EveryoneActiveResponseParserStrategy,
)
from sportscanner.crawlers.parsers.everyoneactive.pickleball.scraper import (
    PICKLEBALL_ACTIVITY_IDS,
    EveryoneActivePickleballRequestStrategy,
)
from sportscanner.crawlers.parsers.everyoneactive.squash.scraper import (
    SQUASH_ACTIVITY_IDS,
    EveryoneActiveSquashRequestStrategy,
)
from sportscanner.crawlers.pipeline import fill_estimated_prices
from sportscanner.storage.postgres.tables import SportsVenue
from sportscanner.storage.postgres.utils import generate_composite_key

ORGANISATION = "Everyone Active"
ORGANISATION_WEBSITE = "https://www.everyoneactive.com/"
VENUES_JSON = Path(__file__).parents[2] / "sportscanner" / "venues.json"


def _make_sports_venue(slug: str, name: str, sports: list[str]) -> SportsVenue:
    return SportsVenue(
        composite_key=generate_composite_key([ORGANISATION_WEBSITE, slug]),
        organisation=ORGANISATION,
        organisation_website=ORGANISATION_WEBSITE,
        venue_name=name,
        slug=slug,
        postcode="GU34 1ST",
        address="Chawton Park Road, Alton, GU34 1ST",
        latitude=51.137897,
        longitude=-0.991709,
        sports=sports,
    )


def test_badminton_request_strategy_uses_mapped_activity_id():
    strategy = EveryoneActiveBadmintonRequestStrategy()
    venue = _make_sports_venue(
        "alton-sports-centre", "Alton Sports Centre", ["badminton"]
    )

    reqs = strategy.generate_request_details(venue, date(2026, 12, 10))

    assert len(reqs) == 1
    req = reqs[0]
    assert "activityId=166BADMINTON1" in req.url
    assert "locale=en_GB" in req.url
    assert "2026-12-10" not in req.url  # timestamps, not a date string
    assert req.headers["AuthenticationKey"] == "M0bi1eProB00king$"
    assert req.metadata.category == "Badminton"
    assert req.metadata.date == date(2026, 12, 10)
    assert req.metadata.booking_url == (
        "https://www.everyoneactive.com/centre/alton-sports-centre/"
    )
    assert req.metadata.price == "N/A"
    assert req.metadata.estimate_price is False


def test_badminton_price_is_never_guessed():
    def slot(key, price, **extra):
        return UnifiedParserSchema(
            category="Badminton", starting_time=time(18), ending_time=time(19), date=date(2026, 12, 27),
            price=price, spaces=1, composite_key=key, last_refreshed=datetime(2026, 12, 25), booking_url=None, **extra,
        )

    unknown, missing, priced = fill_estimated_prices(
        [slot("a", "N/A", estimate_price=False), slot("b", "N/A"), slot("c", "£12.00")]
    )
    assert (unknown.price, missing.price, priced.price) == ("N/A", "~£12.00", "£12.00")


def test_pickleball_request_strategy_uses_mapped_activity_id():
    strategy = EveryoneActivePickleballRequestStrategy()
    venue = _make_sports_venue(
        "greenbank-leisure-centre", "Green Bank Leisure Centre", ["pickleball"]
    )

    reqs = strategy.generate_request_details(venue, date(2026, 12, 10))

    assert len(reqs) == 1
    assert "activityId=334PICK055SH001" in reqs[0].url
    assert reqs[0].metadata.category == "Pickleball"
    assert reqs[0].metadata.price == "N/A"
    assert reqs[0].metadata.sportsCentre.slug == "greenbank-leisure-centre"


def test_unmapped_venue_emits_no_request():
    venue = _make_sports_venue("some-new-centre", "Some New Centre", ["pickleball"])

    assert (
        EveryoneActivePickleballRequestStrategy().generate_request_details(
            venue, date(2026, 12, 10)
        )
        == []
    )
    assert (
        EveryoneActiveBadmintonRequestStrategy().generate_request_details(
            venue, date(2026, 12, 10)
        )
        == []
    )
    assert (
        EveryoneActiveSquashRequestStrategy().generate_request_details(
            venue, date(2026, 12, 10)
        )
        == []
    )


def test_pickleball_response_parsing_sets_category():
    venue = _make_sports_venue(
        "greenbank-leisure-centre", "Green Bank Leisure Centre", ["pickleball"]
    )
    req_meta = RequestDetailsWithMetadata(
        url="https://caching.everyoneactive.com/aws/api/activity/availability",
        headers={},
        payload={},
        token=None,
        cookies=None,
        metadata=AdditionalRequestMetadata(
            category="Pickleball",
            date=date(2026, 12, 10),
            price="N/A",
            booking_url="https://www.everyoneactive.com/centre/greenbank-leisure-centre/",
            sportsCentre=venue,
        ),
    )
    raw = RawResponseData(
        status_code=200,
        headers={},
        requestMetadata=req_meta,
        content={
            "apiVer": "4.24.0.10542",
            "globalInfo": None,
            "siteTimezone": "Europe/London",
            "maxBookableTime": 1798192233,
            "frequency": 60,
            "duration": 60,
            "addonOptionsAvailable": False,
            "bookableItems": [
                {
                    "n": "Court 1",
                    "id": "334PICK055SH001-C1",
                    "slots": [
                        {"sUTC": 1796904000, "p": "", "pd": None, "rp": True, "s": 3}
                    ],
                }
            ],
        },
    )

    rows = EveryoneActiveResponseParserStrategy().parse(raw)

    assert len(rows) == 1
    assert rows[0].category == "Pickleball"
    assert rows[0].date == date(2026, 12, 10)
    assert rows[0].starting_time == time(12, 0)  # 12:00 UTC in December
    assert rows[0].ending_time == time(13, 0)
    assert rows[0].spaces == 3
    assert rows[0].price == "N/A"
    assert rows[0].estimate_price
    assert rows[0].composite_key == venue.composite_key


def test_activity_mappings_cover_every_venue_in_venues_json():
    """A venue added to venues.json without an activityId mapping silently
    returns zero slots, so keep the two lists in lockstep."""
    data = json.loads(VENUES_JSON.read_text())
    block = next(o for o in data if o["organisation"] == ORGANISATION)

    for venue in block["venues"]:
        if "badminton" in venue["sports"]:
            assert venue["slug"] in BADMINTON_ACTIVITY_IDS, venue["slug"]
        if "pickleball" in venue["sports"]:
            assert venue["slug"] in PICKLEBALL_ACTIVITY_IDS, venue["slug"]
        if "squash" in venue["sports"]:
            assert venue["slug"] in SQUASH_ACTIVITY_IDS, venue["slug"]


def test_unknown_activity_id_logs_and_returns_nothing():
    venue = _make_sports_venue("alton-sports-centre", "Alton", ["badminton"])
    (request,) = EveryoneActiveBadmintonRequestStrategy().generate_request_details(
        venue, date(2026, 12, 23)
    )
    response = RawResponseData(
        content={
            "responseDocType": "ERROR_RESPONSE",
            "errorDescription": "Your selection is invalid",
        },
        status_code=200,
        headers={},
        requestMetadata=request,
    )
    assert EveryoneActiveResponseParserStrategy().parse(response) == []


def test_blocked_ip_stops_the_crawl_early(monkeypatch):
    calls = []

    class BlockedSession:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def get(self, url, **_):
            calls.append(url)
            return SimpleNamespace(status_code=403, headers={})

    monkeypatch.setattr(ea_crawler, "CurlAsyncSession", BlockedSession)
    crawler = ea_crawler.EveryoneActiveCrawler(EveryoneActiveBadmintonRequestStrategy())
    venue = _make_sports_venue("alton-sports-centre", "Alton", ["badminton"])
    (request,) = crawler.request_strategy.generate_request_details(
        venue, date(2026, 12, 23)
    )

    async def crawl():
        for _ in range(50):
            assert await crawler._fetch_with_retry(request) == []

    asyncio.run(crawl())
    assert len(calls) == crawler._BLOCKED_REQUEST_LIMIT * crawler._MAX_RETRY_ATTEMPTS


def test_one_request_covers_every_date(monkeypatch):
    crawler = ea_crawler.EveryoneActiveCrawler(EveryoneActiveBadmintonRequestStrategy())
    venue = _make_sports_venue("alton-sports-centre", "Alton", ["badminton"])
    dates = [date(2026, 12, 22), date(2026, 12, 23), date(2026, 12, 24)]
    urls = []

    async def fetch(request):
        urls.append(request.url)
        return [SimpleNamespace(date=date(2026, 12, day)) for day in (22, 24, 25)]

    monkeypatch.setattr(crawler, "_fetch_with_retry", fetch)
    slots = asyncio.run(crawler._crawl_async([venue], dates))

    assert len(urls) == 1
    assert "fromUTC=1797897600" in urls[0]  # 22 December, 00:00
    assert "toUTC=1798156799" in urls[0]  # 24 December, 23:59:59
    assert [slot.date.day for slot in slots] == [22, 24]  # the 25th was not asked for
