from datetime import date, datetime, time

from sportscanner.crawlers.parsers.core.schemas import (
    AdditionalRequestMetadata,
    RawResponseData,
    RequestDetailsWithMetadata,
)
from sportscanner.crawlers.parsers.padelos.core.schema import (
    PadelOSAvailabilityResponse,
    PadelOSCourt,
    PadelOSSlot,
)
from sportscanner.crawlers.parsers.padelos.core.strategy import (
    BOOKING_DURATION_MINUTES,
    CLUB_SLUG_TO_CLUB_ID,
    PADELOS_ORGANISATION_WEBSITE,
    PadelOSRequestStrategy,
    PadelOSResponseParserStrategy,
)
from sportscanner.crawlers.parsers.padelos.padel.scraper import PadelOSPadelCrawler
from sportscanner.storage.postgres.tables import SportsVenue
from sportscanner.storage.postgres.utils import generate_composite_key

ORGANISATION = "UK Padel"
SLUG = "uk-padel-milton-keynes"


def _make_sports_venue(slug: str = SLUG) -> SportsVenue:
    return SportsVenue(
        composite_key=generate_composite_key([PADELOS_ORGANISATION_WEBSITE, slug]),
        organisation=ORGANISATION,
        organisation_website=PADELOS_ORGANISATION_WEBSITE,
        venue_name="UK Padel Milton Keynes",
        slug=slug,
        postcode="MK15 0DS",
        address="V10 Brickhill Street, Milton Keynes, MK15 0DS",
        latitude=52.051652,
        longitude=-0.722593,
        sports=["padel"],
    )


def _slot(start: str, end: str, price: float) -> dict:
    return {
        "startTime": start,
        "endTime": end,
        "price": price,
        "duration": 30,
        "durationPrices": {
            "base": {"60": price, "90": price, "120": price},
            "openMatch": {"60": price / 4, "90": price / 4, "120": price / 4},
        },
        "priceType": "duration_prices",
        "discount": 0,
        "discount_description": "",
        "reason": None,
        "isTrainerReserved": False,
    }


def _payload() -> dict:
    """Indoor double court free 10:00-12:00, outdoor double court free
    10:30-11:30. PadelOS returns 30-minute availability units."""
    return {
        "success": True,
        "data": [
            {
                "id": "60142",
                "name": "Court 1",
                "club_id": 216938,
                "court_size": "Double",
                "court_type": "Indoor",
                "availableSlots": [
                    _slot("10:00", "10:30", 20),
                    _slot("10:30", "11:00", 20),
                    _slot("11:00", "11:30", 20),
                    _slot("11:30", "12:00", 20),
                ],
            },
            {
                "id": "60146",
                "name": "Court 5",
                "club_id": 216938,
                "court_size": "Double",
                "court_type": "Outdoor",
                "availableSlots": [
                    _slot("10:30", "11:00", 12),
                    _slot("11:00", "11:30", 12),
                ],
            },
        ],
        "unavailableSlots": [],
    }


def _raw_response(payload: dict) -> RawResponseData:
    venue = _make_sports_venue()
    return RawResponseData(
        content=payload,
        status_code=200,
        headers={},
        requestMetadata=RequestDetailsWithMetadata(
            url="https://api.padelos.co/customers/bookings/available-courts",
            headers={},
            payload={"date": "2026-12-08"},
            metadata=AdditionalRequestMetadata(
                category="Padel",
                date=date(2026, 12, 8),
                booking_url="https://player.padelos.co/company/204/bookings?clubIds=216938",
                sportsCentre=venue,
            ),
        ),
    )


def test_padelos_schema_parses_courts_and_slots():
    parsed = PadelOSAvailabilityResponse(**_payload())
    assert len(parsed.data) == 2
    court: PadelOSCourt = parsed.data[0]
    assert court.court_type == "Indoor"
    assert court.availableSlots[0] == PadelOSSlot(**_slot("10:00", "10:30", 20))


def test_padelos_request_strategy_posts_one_body_per_venue_date():
    strategy = PadelOSRequestStrategy()
    venue = _make_sports_venue()
    fetch_date = date(2026, 12, 8)

    requests = strategy.generate_request_details(venue, fetch_date)

    assert len(requests) == 1
    request = requests[0]
    assert request.url.endswith("/customers/bookings/available-courts")
    assert request.payload == {
        "date": "2026-12-08",
        "startTime": "06:00",
        "endTime": "23:59",
        "clubId": 216938,
    }
    assert request.metadata.category == "Padel"
    assert request.metadata.date == fetch_date
    assert request.metadata.booking_url == (
        "https://player.padelos.co/company/204/bookings?clubIds=216938"
    )


def test_padelos_request_strategy_ignores_unregistered_slug():
    strategy = PadelOSRequestStrategy()
    venue = _make_sports_venue(slug="some-other-venue")

    assert strategy.generate_request_details(venue, date(2026, 12, 8)) == []


def test_padelos_registry_covers_every_uk_padel_club():
    # Company 204 club ids, verified live 2026-12-07.
    assert set(CLUB_SLUG_TO_CLUB_ID.values()) == {
        216905,
        216906,
        216907,
        216924,
        216938,
    }


def test_padelos_parser_emits_sixty_minute_slots():
    """A 30-minute unit is availability, not a booking: club policy is a
    60-minute booking, so a slot needs two adjacent free units on one court."""
    rows = PadelOSResponseParserStrategy().parse(_raw_response(_payload()))

    assert [(r.starting_time, r.ending_time) for r in rows] == [
        (time(10, 0), time(11, 0)),
        (time(10, 30), time(11, 30)),
        (time(11, 0), time(12, 0)),
    ]
    assert all(
        (
            datetime.combine(date(2000, 1, 1), r.ending_time)
            - datetime.combine(date(2000, 1, 1), r.starting_time)
        ).seconds
        // 60
        == BOOKING_DURATION_MINUTES
        for r in rows
    )


def test_padelos_parser_counts_spaces_and_prices_across_courts():
    rows = PadelOSResponseParserStrategy().parse(_raw_response(_payload()))
    by_start = {r.starting_time: r for r in rows}

    assert by_start[time(10, 0)].spaces == 1
    assert by_start[time(10, 0)].price == "£20.00"
    # Two courts free at 10:30, cheapest (outdoor) court sets the price.
    assert by_start[time(10, 30)].spaces == 2
    assert by_start[time(10, 30)].price == "£12.00"


def test_padelos_parser_marks_mixed_indoor_and_outdoor_as_unknown():
    rows = PadelOSResponseParserStrategy().parse(_raw_response(_payload()))
    by_start = {r.starting_time: r for r in rows}

    assert by_start[time(10, 0)].indoor is True
    # Indoor court + outdoor court free at the same start: no single truthful
    # flag, and splitting the row would collide on uid (which excludes indoor).
    assert by_start[time(10, 30)].indoor is None
    assert by_start[time(11, 0)].indoor is True


def test_padelos_parser_sets_metadata_from_request():
    rows = PadelOSResponseParserStrategy().parse(_raw_response(_payload()))
    venue = _make_sports_venue()

    assert all(r.category == "Padel" for r in rows)
    assert all(r.date == date(2026, 12, 8) for r in rows)
    assert all(r.composite_key == venue.composite_key for r in rows)
    assert all(
        r.booking_url == "https://player.padelos.co/company/204/bookings?clubIds=216938"
        for r in rows
    )
    assert all(r.spaces_unit == "court" for r in rows)


def test_padelos_parser_handles_empty_payload():
    parser = PadelOSResponseParserStrategy()

    assert parser.parse(_raw_response({})) == []
    assert parser.parse(_raw_response({"success": True, "data": []})) == []


def test_padelos_crawler_wires_strategies():
    crawler = PadelOSPadelCrawler()

    assert isinstance(crawler.request_strategy, PadelOSRequestStrategy)
    assert isinstance(crawler.response_parser_strategy, PadelOSResponseParserStrategy)
    assert crawler.organisation_website == PADELOS_ORGANISATION_WEBSITE


def test_padelos_singles_court_does_not_set_the_price():
    """Milton Keynes showed £8, its singles price, when doubles courts cost £17."""
    payload = _payload()
    payload["data"][1]["court_size"] = "Single"  # the £12 court
    rows = PadelOSResponseParserStrategy().parse(_raw_response(payload))
    assert {r.starting_time: r.price for r in rows}[time(10, 30)] == "£20.00"


def test_padelos_waits_when_told_to_slow_down(monkeypatch):
    """A 429 was read as "no courts", so three of the five clubs were empty on the site."""
    import asyncio

    import httpx

    from sportscanner.crawlers.parsers.padelos.padel import scraper

    waits, failures = [], []
    replies = [httpx.Response(429, headers={"retry-after": "49"}), httpx.Response(200, json=_payload())]

    async def sleep(seconds):
        waits.append(seconds)

    def client(answer):
        return httpx.AsyncClient(transport=httpx.MockTransport(answer))

    monkeypatch.setattr(scraper.asyncio, "sleep", sleep)
    monkeypatch.setattr(scraper, "record_failure", lambda message, **_: failures.append(message))

    def crawl(answer):
        monkeypatch.setattr(scraper, "httpxAsyncClient", lambda: client(answer))
        return asyncio.run(
            PadelOSPadelCrawler()._crawl_async([_make_sports_venue()], [date(2026, 12, 8)])
        )

    assert len(crawl(lambda _request: replies.pop(0))) == 3
    assert waits == [49] and not failures
    assert crawl(lambda _request: httpx.Response(429)) == []
    assert len(failures) == 1
