import asyncio
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from urllib.parse import parse_qs, urlsplit

from sportscanner.crawlers.parsers.leisurecloud.sources import EVERYONE_ACTIVE, Source
from sportscanner.crawlers.parsers.legend import feed
from sportscanner.crawlers.parsers.legend.sources import LEGEND_SOURCES
from sportscanner.crawlers.parsers.legend.venues import LEGEND_OPERATORS
from sportscanner.open_data import credit
from sportscanner.storage.postgres.tables import SportsVenue

VENUES = json.loads((Path(__file__).parents[2] / "sportscanner" / "venues.json").read_text())
DAY = (datetime.now(timezone.utc) + timedelta(days=3)).date()
EXPECTED_OPERATORS = (
    "activeluton",
    "activenottingham",
    "aliveleisure",
    "barrowcouncil",
    "blackburnwithdarwen",
    "boltonarena",
    "derbyactive",
    "halo",
    "horizonlc",
    "lancaster",
    "leisurecentre",
    "loughboroughuniversity",
    "salfordcommunityleisure",
    "serco",
    "sllandinspireall",
    "strouddistrictcouncil",
    "tameside",
    "tendringcouncil",
    "universityofbristol",
)
# The 20 feeds listed on BadmintonBooker /how-our-data-works: Everyone Active
# plus the 19 Legend operators above.
EXPECTED_FEED_HOSTS = {
    "opendata.leisurecloud.live",
    "activeluton-openactive.legendonlineservices.co.uk",
    "activenottingham-openactive.legendonlineservices.co.uk",
    "aliveleisure-openactive.legendonlineservices.co.uk",
    "barrowcouncil-openactive.legendonlineservices.co.uk",
    "blackburnwithdarwen-openactive.legendonlineservices.co.uk",
    "boltonarena-openactive.legendonlineservices.co.uk",
    "derbyactive-openactive.legendonlineservices.co.uk",
    "halo-openactive.legendonlineservices.co.uk",
    "horizonlc-openactive.legendonlineservices.co.uk",
    "lancaster-openactive.legendonlineservices.co.uk",
    "leisurecentre-openactive.legendonlineservices.co.uk",
    "loughboroughuniversity-openactive.legendonlineservices.co.uk",
    "salfordcommunityleisure-openactive.legendonlineservices.co.uk",
    "serco-openactive.legendonlineservices.co.uk",
    "sllandinspireall-openactive.legendonlineservices.co.uk",
    "strouddistrictcouncil-openactive.legendonlineservices.co.uk",
    "tameside-openactive.legendonlineservices.co.uk",
    "tendringcouncil-openactive.legendonlineservices.co.uk",
    "universityofbristol-openactive.legendonlineservices.co.uk",
}


def _organisation_venues(name: str) -> list[dict]:
    return next(org["venues"] for org in VENUES if org["organisation"] == name)


def test_every_legend_operator_is_registered_with_its_public_feed():
    assert tuple(LEGEND_OPERATORS) == EXPECTED_OPERATORS
    assert len(LEGEND_SOURCES) == 19
    for key, op in LEGEND_OPERATORS.items():
        assert op["website"].endswith(".legendonlineservices.co.uk")
        assert op["dataset_url"].endswith("/openactive/")
        assert op["feed_url"] == op["dataset_url"].replace("/openactive/", "/api/facility-uses/events")
        assert op["venues"]
        assert any(v["facilities"] for v in op["venues"])
    assert {s.name for s in LEGEND_SOURCES} == {
        op["name"] for op in LEGEND_OPERATORS.values()
    }


def test_all_twenty_feeds_are_covered():
    hosts = {EVERYONE_ACTIVE.slots_url.split("/")[2]}
    hosts.update(op["feed_url"].split("/")[2] for op in LEGEND_OPERATORS.values())
    assert hosts == EXPECTED_FEED_HOSTS
    assert len(EVERYONE_ACTIVE.activities) == 5


def test_registry_matches_venues_json():
    listed = {
        venue["slug"]: organisation["organisation"]
        for organisation in VENUES
        if organisation["organisation_website"].endswith(".legendonlineservices.co.uk")
        for venue in organisation["venues"]
    }
    from_registry = {
        venue["slug"]: op["name"]
        for op in LEGEND_OPERATORS.values()
        for venue in op["venues"]
    }
    assert listed == from_registry
    for source in LEGEND_SOURCES:
        op = next(
            op for op in LEGEND_OPERATORS.values() if op["name"] == source.name
        )
        for venue in op["venues"]:
            assert set(venue["sports"]) == set(
                sport
                for sport, venues in source.activities.items()
                if venue["slug"] in venues
            )
            for sport in venue["sports"]:
                expected = sorted(
                    f["id"] for f in venue["facilities"] if f["sport"] == sport
                )
                assert list(source.activities[sport][venue["slug"]]) == expected
        for sport in source.activities:
            for slug, ids in source.activities[sport].items():
                assert ids
                assert next(v for v in op["venues"] if v["slug"] == slug)


def test_legend_publishers_are_credited():
    for op in LEGEND_OPERATORS.values():
        got = credit(op["name"], op["website"])
        assert got == {
            "name": op["name"],
            "url": op["dataset_url"],
            "licence": "CC BY 4.0",
            "licence_url": "https://creativecommons.org/licenses/by/4.0/",
            "changes": "Adapted by Sportscanner: some prices and availability are worked out.",
        }


def test_a_legend_venue_gets_the_credit_through_its_slug():
    op = next(iter(LEGEND_OPERATORS.values()))
    venue = op["venues"][0]
    got = credit(op["name"], op["website"], venue["slug"])
    assert got["name"] == op["name"]
    assert got["url"] == op["dataset_url"]


def test_every_legend_source_has_a_job():
    from sportscanner.crawlers import jobs

    job = jobs.select("legend")
    assert len(job) == 1
    assert job[0].args == [jobs._PIPELINE, "--task", "legend"]


def _slot(item_id: str, hour: int = 10, free: int = 2, price: float = 12.5, day: date = DAY) -> dict:
    return {
        "id": item_id,
        "state": "updated",
        "modified": 10,
        "data": {
            "facilityUse": "https://test-openactive.legendonlineservices.co.uk/api/facility-uses/69-1",
            "startDate": f"{day}T{hour:02}:00:00+00:00",
            "endDate": f"{day}T{hour + 1:02}:00:00+00:00",
            "remainingUses": free,
            "offers": [{"price": price}],
        },
    }


def _source() -> Source:
    return Source(
        name="Test Legend",
        organisation_website="https://test.legendonlineservices.co.uk",
        dataset="Legend-test",
        activities={"badminton": {"venue": ("69-1",)}},
        booking_url=lambda slug, activity, start: f"https://test.legendonlineservices.co.uk/{slug}",
        min_venues=1,
        feed_url="https://test-openactive.legendonlineservices.co.uk/api/facility-uses/events",
        separate_courts=True,
    )


def _venue() -> SportsVenue:
    return SportsVenue(
        composite_key="key",
        organisation="Test Legend",
        organisation_website="https://test.legendonlineservices.co.uk",
        venue_name="Venue",
        slug="venue",
        postcode="AB1 2CD",
        address="",
        latitude=0,
        longitude=0,
        sports=["badminton"],
    )


class Feed:
    """A two-row-per-page RPDE change feed ordered by modified."""

    def __init__(self, items):
        self.items, self.asked = items, []
        self.fail_after: int | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if self.fail_after is not None and len(self.asked) >= self.fail_after:
            self.asked.append(url)
            raise httpx.ConnectError("feed page failed")
        self.asked.append(url)
        query = parse_qs(urlsplit(url).query)
        after = (
            int(query.get("afterTimestamp", [0])[0]),
            query.get("afterId", [""])[0],
        )
        rows = sorted(self.items, key=lambda i: (i["modified"], i["id"]))
        page = [i for i in rows if (i["modified"], i["id"]) > after][:2]
        following = url
        if page:
            last = page[-1]
            following = (
                f"{_source().slots_url}?afterTimestamp={last['modified']}"
                f"&afterId={last['id']}"
            )
        return httpx.Response(200, json={"items": page, "next": following})

    def change(self, item):
        self.items = [i for i in self.items if i["id"] != item["id"]] + [item]


@pytest.fixture
def run(monkeypatch, tmp_path):
    client = httpx.AsyncClient

    def _run(feed_mock, dates=(DAY,)):
        monkeypatch.setattr(
            feed.httpx,
            "AsyncClient",
            lambda **kw: client(transport=httpx.MockTransport(feed_mock), **kw),
        )
        feed_mock.asked.clear()
        return asyncio.run(feed.crawl(_source(), [_venue()], list(dates), tmp_path))

    return _run


def test_first_pass_is_bounded_then_published(monkeypatch, run):
    monkeypatch.setattr(feed, "PAGE_DELAY_SECONDS", 0)
    monkeypatch.setattr(feed, "BACKFILL_PAGES_PER_RUN", 1)
    items = [_slot("a"), _slot("b", hour=11), _slot("c", hour=12), _slot("d", hour=13)]
    for item in items:
        item["modified"] = int(item["id"], 36)
    feed_mock = Feed(items)
    rows, sound, complete = run(feed_mock)
    assert rows == {} and sound is True and complete is False
    assert len(feed_mock.asked) == 1
    # Second run only advances one more page; third completes the four-row feed.
    rows, _, complete = run(feed_mock)
    assert rows == {} and complete is False
    monkeypatch.setattr(feed, "BACKFILL_PAGES_PER_RUN", 12)
    rows, _, complete = run(feed_mock)
    assert complete is True
    assert len(rows["badminton"]) == 4


def test_a_later_run_only_reads_changes(monkeypatch, run):
    monkeypatch.setattr(feed, "PAGE_DELAY_SECONDS", 0)
    feed_mock = Feed([_slot("a"), _slot("b", hour=11)])
    rows, _, complete = run(feed_mock)
    assert complete and len(rows["badminton"]) == 2
    changed = _slot("a", free=1)
    changed["modified"] = 10_000
    feed_mock.change(changed)
    monkeypatch.setattr(feed, "BACKFILL_PAGES_PER_RUN", 12)
    rows, _, complete = run(feed_mock)
    assert complete and [r.spaces for r in rows["badminton"]] == [1, 2]
    assert len(feed_mock.asked) <= 3  # the changed row and the empty end page


def test_a_failed_page_keeps_progress_for_the_next_run(monkeypatch, run):
    monkeypatch.setattr(feed, "PAGE_DELAY_SECONDS", 0)
    monkeypatch.setattr(feed, "_ATTEMPTS", 1)
    monkeypatch.setattr(feed, "_MAX_CURSOR_SKIPS", 0)
    items = [_slot("a"), _slot("b", hour=11), _slot("c", hour=12), _slot("d", hour=13)]
    for item in items:
        item["modified"] = int(item["id"], 36)
    feed_mock = Feed(items)
    feed_mock.fail_after = 2  # first page succeeds, second fails
    with pytest.raises(httpx.ConnectError):
        run(feed_mock)
    first_page_url = feed_mock.asked[0]

    feed_mock.fail_after = None
    monkeypatch.setattr(feed, "_MAX_CURSOR_SKIPS", 2)
    rows, _, complete = run(feed_mock)
    # It resumed from the cursor after page one rather than starting over.
    assert feed_mock.asked[0] != first_page_url
    assert "afterTimestamp" in feed_mock.asked[0]
    assert complete and len(rows["badminton"]) == 4


def test_a_broken_cursor_is_skipped_to_the_next_timestamp(monkeypatch, run):
    monkeypatch.setattr(feed, "PAGE_DELAY_SECONDS", 0)
    monkeypatch.setattr(feed, "_ATTEMPTS", 1)
    items = [_slot("a"), _slot("b", hour=11), _slot("c", hour=12), _slot("d", hour=13)]
    for item in items:
        item["modified"] = int(item["id"], 36)
    feed_mock = Feed(items)

    def fail_one_timestamp(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "afterTimestamp=11&" in url or url.endswith("afterTimestamp=11"):
            fail_one_timestamp.asked.append(url)
            raise httpx.ReadTimeout("stuck cursor")
        return Feed.__call__(feed_mock, request)

    fail_one_timestamp.asked = []
    rows, _, complete = run(fail_one_timestamp)
    assert complete and len(rows["badminton"]) == 4
    assert feed._skip_broken_cursor(
        "https://x/events?afterTimestamp=11&afterId=99"
    ) == "https://x/events?afterTimestamp=12&afterId=0"


def test_every_venue_books_on_a_host_that_serves_a_booking_site():
    # These hosts answer the feed but show a bare logo to a visitor.
    feed_only = {"aliveleisure", "barrowcouncil", "blackburnwithdarwen", "serco", "sllandinspireall"}
    links = {
        slug: source.booking_url(slug, "", datetime(2027, 1, 5, 10))
        for source in LEGEND_SOURCES
        for venues in source.activities.values()
        for slug in venues
    }
    assert not {urlsplit(link).netloc.split(".")[0] for link in links.values()} & feed_only
    assert links["serco-ferry-leisure-centre"] == (
        "https://oxfordcityleisure.legendonlineservices.co.uk/oxford_rg_home/facility/availabilitysearch"
    )
