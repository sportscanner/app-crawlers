import asyncio
from datetime import date, datetime, time, timedelta

import httpx

from sportscanner.crawlers.parsers.matchi.core.schema import MatchiSlot
from sportscanner.crawlers.parsers.matchi.core.strategy import (
    _COURT_INFO_PATTERN,
    MatchiSlotFetcher,
)
from sportscanner.storage.postgres.tables import SportsVenue
from sportscanner.storage.postgres.utils import generate_composite_key

ORGANISATION_WEBSITE = "https://www.matchi.se"


def _make_venue(slug: str) -> SportsVenue:
    return SportsVenue(
        composite_key=generate_composite_key([ORGANISATION_WEBSITE, slug]),
        organisation="Matchi",
        organisation_website=ORGANISATION_WEBSITE,
        venue_name="Test Facility",
        slug=slug,
        postcode="E1 6AN",
        address="London",
        latitude=51.5,
        longitude=-0.1,
        sports=["padel"],
    )


def _make_slot(slug: str) -> MatchiSlot:
    return MatchiSlot(
        facility_id="123",
        facility_name="Test Facility",
        facility_slug=slug,
        start_timestamp_ms=1789430400000,
        end_timestamp_ms=1789434000000,
        slot_ids=["a", "b"],
        duration_minutes=60,
    )


def test_court_info_pattern_extracts_sport_and_status():
    assert _COURT_INFO_PATTERN.search("Padel OUTDOORS").groups() == ("Padel", "OUTDOORS")
    assert _COURT_INFO_PATTERN.search("Tennis INDOORS").groups() == ("Tennis", "INDOORS")


def test_to_unified_looks_up_indoor_by_slug_and_sport():
    # Confirmed live: Down Hall Hotel offers both padel and tennis, both
    # outdoor; BSLTC's padel is indoor. Coarser than Playtomic (venue+sport,
    # not per-court) - the finest grain Matchi's own site exposes.
    fetcher = MatchiSlotFetcher(sport_id=5, category="Padel")
    venue_by_slug = {
        "downhallhotel": _make_venue("downhallhotel"),
        "bsltc": _make_venue("bsltc"),
    }
    facility_indoor_maps = {
        "downhallhotel": {"padel": False, "tennis": False},
        "bsltc": {"padel": True},
    }

    outdoor_record = fetcher._to_unified(
        _make_slot("downhallhotel"), venue_by_slug, date(2026, 9, 1), facility_indoor_maps
    )
    indoor_record = fetcher._to_unified(
        _make_slot("bsltc"), venue_by_slug, date(2026, 9, 1), facility_indoor_maps
    )

    assert outdoor_record.indoor is False
    assert indoor_record.indoor is True


def test_to_unified_unknown_facility_defaults_none():
    fetcher = MatchiSlotFetcher(sport_id=5, category="Padel")
    venue_by_slug = {"unmapped": _make_venue("unmapped")}

    record = fetcher._to_unified(
        _make_slot("unmapped"), venue_by_slug, date(2026, 9, 1), facility_indoor_maps={}
    )

    assert record.indoor is None


def _book(monkeypatch, saved):
    from sportscanner.crawlers.parsers.matchi.core import prices

    written = {}
    monkeypatch.setattr(prices, "load_prices", lambda: dict(saved))
    monkeypatch.setattr(prices, "save_prices", written.update)
    monkeypatch.setattr(prices, "_SECONDS_BETWEEN_REQUESTS", 0)
    return prices, written


def _priced(fetcher, monkeypatch, handler, saved=None):
    prices, written = _book(monkeypatch, saved or {})
    venue = _make_venue("bsltc")
    slot = _make_slot("bsltc")
    record = fetcher._to_unified(slot, {"bsltc": venue}, date(2026, 9, 15))

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await fetcher._add_prices(client, [(record, slot)])

    asyncio.run(go())
    return record, written, prices


def test_slot_gets_the_price_matchi_quotes(monkeypatch):
    asked = []

    def handler(request):
        asked.append(request.url.params.get_list("slotId"))
        return httpx.Response(200, json=[
            {"slotId": "a", "currency": "GBP", "price": 70.0},
            {"slotId": "b", "currency": "GBP", "price": 70.0},
        ])

    record, written, _ = _priced(MatchiSlotFetcher(), monkeypatch, handler)
    assert record.price == "£70.00"
    assert asked == [["a", "b"]]
    [(key, (price, _))] = written.items()
    assert (key[1], key[2], price) == ("matchi:5:60", 1, 70.0)


def test_slot_without_a_quote_is_left_unpriced(monkeypatch):
    """Every padel slot used to be written as an invented £55."""
    for reply in (httpx.Response(403), httpx.Response(200, text="")):
        record, written, _ = _priced(MatchiSlotFetcher(), monkeypatch, lambda request: reply)
        assert record.price == "N/A"
        assert written == {}


def test_recent_price_is_reused_and_an_old_one_is_checked_again(monkeypatch):
    from sportscanner.crawlers.parsers.matchi.core.prices import price_key

    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json=[{"slotId": "a", "currency": "GBP", "price": 40.0}])

    fetcher = MatchiSlotFetcher()
    start = fetcher._to_unified(_make_slot("bsltc"), {"bsltc": _make_venue("bsltc")}, date(2026, 9, 15)).starting_time
    key = price_key(_make_venue("bsltc").composite_key, 5, date(2026, 9, 15), start, 60)
    record, _, _ = _priced(fetcher, monkeypatch, handler, {key: (30.0, datetime.now())})
    assert (record.price, calls) == ("£30.00", [])
    record, _, _ = _priced(fetcher, monkeypatch, handler, {key: (30.0, datetime.now() - timedelta(days=20))})
    assert (record.price, calls) == ("£40.00", [1])


def test_usual_price_ignores_unset_and_foreign_prices():
    from sportscanner.crawlers.parsers.matchi.core.prices import usual_price

    def quotes(*prices, currency="GBP"):
        return [{"price": p, "currency": currency} for p in prices]

    assert usual_price(quotes(70, 70, 50)) == 70
    assert usual_price(quotes(70, 50)) == 50
    assert usual_price(quotes(0)) is None
    assert usual_price(quotes(300, currency="SEK")) is None


def test_every_club_is_priced_before_any_club_twice():
    from sportscanner.crawlers.parsers.matchi.core.prices import due, price_key

    day = date(2026, 9, 15)
    wanted = {
        price_key(club, 5, day, time(hour), 60): ["x"]
        for club in ("a", "b", "c")
        for hour in range(8, 20)
    }
    assert {key[0] for key in due(wanted, {}, limit=3)} == {"a", "b", "c"}


def test_session_length_is_read_from_a_signed_out_booking_link():
    """The link is encoded for visitors. It was not decoded, so all sessions read 90 minutes."""
    from sportscanner.crawlers.parsers.matchi.core.strategy import _parse_listslots_html

    page = """
      <button class="btn btn-slot" data-target="#2322_1798956000000" data-slots="[&quot;a&quot;]">07</button>
      <div class="panel panel-default collapse" id="2322_1798956000000">
        <a href="/login/auth?returnUrl=%2Fbook%2Findex%3FslotIds%3Da%26start%3D1798956000000%26end%3D1798959600000%26sportIds%3D5">Book</a>
      </div>"""
    [slot] = _parse_listslots_html(page, "g4pthepadelyard")
    assert slot.duration_minutes == 60
