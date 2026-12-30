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
        assert [price for price, _ in written.values()] == [None]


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


def _quote(monkeypatch, keys, handler, saved=None):
    prices, _ = _book(monkeypatch, {})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            wanted = {key: [f"{key[0]}-{key[3].hour}"] for key in keys}
            return await prices.quote(client, wanted, keys, {}, saved or {})

    return asyncio.run(go())


def _keys(club, hours):
    from sportscanner.crawlers.parsers.matchi.core.prices import price_key

    return [price_key(club, 5, date(2026, 9, 15), time(hour), 60) for hour in hours]


def _good(request):
    return httpx.Response(200, json=[{"slotId": "a", "currency": "GBP", "price": 40.0}])


def test_a_start_time_that_never_answers_does_not_hold_up_the_rest(monkeypatch):
    from sportscanner.crawlers.parsers.matchi.core.prices import due

    bad, good = _keys("bad", [8, 9]), _keys("good", [8, 9])
    for reply in (httpx.Response(403), httpx.Response(200, text="")):
        saved = {bad[0]: (25.0, datetime.now() - timedelta(days=20))}
        quoted = _quote(
            monkeypatch,
            bad + good,
            lambda request: reply if "bad" in str(request.url) else _good(request),
            saved,
        )
        assert [quoted[key][0] for key in bad + good] == [25.0, None, 40.0, 40.0]
        # Neither is asked again straight away.
        assert due({key: ["x"] for key in bad + good}, quoted, limit=9) == []


def test_refusals_in_a_row_end_the_run_and_are_not_remembered(monkeypatch):
    calls = []

    def refuse(request):
        calls.append(1)
        return httpx.Response(403)

    assert _quote(monkeypatch, _keys("a", range(7, 20)), refuse) == {}
    assert len(calls) == 5
    calls.clear()
    assert _quote(monkeypatch, _keys("a", range(7, 20)), lambda r: (calls.append(1), httpx.Response(429))[1]) == {}
    assert len(calls) == 1


def test_slow_replies_cannot_use_up_the_job(monkeypatch):
    from sportscanner.crawlers.parsers.matchi.core import prices

    monkeypatch.setattr(prices, "_SECONDS_PER_RUN", 0.2)

    async def slow(request):
        await asyncio.sleep(0.15)
        return _good(request)

    assert 1 <= len(_quote(monkeypatch, _keys("a", range(7, 20)), slow)) <= 2


def test_crawl_goes_on_without_saved_prices(monkeypatch):
    from sportscanner.crawlers.parsers.matchi.core import prices

    class Down:
        def connect(self):
            raise RuntimeError("no connection")

        begin = connect

    monkeypatch.setattr(prices, "engine", Down())
    assert prices.load_prices() == {}
    prices.save_prices({_keys("a", [8])[0]: (40.0, datetime.now())})


def test_a_price_per_player_becomes_a_price_per_court(monkeypatch):
    """Scunthorpe showed £8 for a court that costs four players £8 each."""
    _book(monkeypatch, {})
    fetcher = MatchiSlotFetcher()
    found = []
    for slug in ("g4pscunthorpe", "bsltc"):
        slot = _make_slot(slug)
        found.append((fetcher._to_unified(slot, {slug: _make_venue(slug)}, date(2026, 9, 15)), slot))

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json=[{"slotId": "a", "currency": "GBP", "price": 8.0}])
        )) as client:
            await fetcher._add_prices(client, found)

    asyncio.run(go())
    assert [record.price for record, _ in found] == ["£32.00", "£8.00"]


def _panel(start, courts):
    ids = ",".join(f"&quot;{slot}&quot;" for slot, _, _ in courts)
    rows = "".join(
        f"""<li><table><tr><td>{name}</td><td><a href="/login/auth?returnUrl=%2Fbook%3FslotIds
%3D{slot}%26start%3D{start}%26end%3D{start + minutes * 60000}%26sportIds%3D5">Book</a></td></tr></table></li>""".replace("\n", "")
        for slot, name, minutes in courts
    )
    return f"""<button class="btn btn-slot" data-target="#1_{start}" data-slots="[{ids}]">07</button>
      <div class="panel panel-default collapse" id="1_{start}">{rows}</div>"""


def test_courts_of_different_lengths_get_a_row_each():
    """Withdean showed the price of a 60 minute court on a 90 minute one."""
    from sportscanner.crawlers.parsers.matchi.core.strategy import _parse_listslots_html

    page = _panel(1798956000000, [("a", "Court 1", 90), ("b", "Court 3", 60)])
    slots = _parse_listslots_html(page, "game4padelbrighton")
    assert {(s.duration_minutes, tuple(s.slot_ids)) for s in slots} == {(90, ("a",)), (60, ("b",))}


def test_singles_courts_do_not_set_the_price(monkeypatch):
    """The Warehouse showed £16, its singles price, when doubles courts cost £32."""
    from sportscanner.crawlers.parsers.matchi.core.strategy import _parse_listslots_html

    page = _panel(1798956000000, [("a", "Court 2", 60), ("b", "Court 6 (Singles)", 60)])
    [slot] = _parse_listslots_html(page, "bsltc")
    assert (len(slot.slot_ids), slot.priced_slot_ids) == (2, ["a"])

    fetcher = MatchiSlotFetcher()
    record = fetcher._to_unified(slot, {"bsltc": _make_venue("bsltc")}, date(2027, 1, 3))
    # A price saved under the old key may be a singles price, so it is not used.
    old = (record.composite_key, "matchi:5:60", record.date.weekday(), record.starting_time)
    _, written = _book(monkeypatch, {old: (16.0, datetime.now())})
    asked = []

    def handler(request):
        asked.extend(request.url.params.get_list("slotId"))
        return httpx.Response(200, json=[{"slotId": "a", "currency": "GBP", "price": 32.0}])

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await fetcher._add_prices(client, [(record, slot)])

    asyncio.run(go())
    assert (asked, record.price) == (["a"], "£32.00")
    assert [key[1] for key in written] == ["matchi:5:60:doubles"]
