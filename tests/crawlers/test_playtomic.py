from datetime import date
import json
import re
from pathlib import Path

from sportscanner.crawlers.parsers.playtomic.core.schema import (
    PlaytomicResource,
    PlaytomicSlot,
)
from sportscanner.crawlers.parsers.playtomic.core.strategy import (
    _RESOURCE_FEATURES_PATTERN,
    _resources_to_unified,
    SLUG_TO_TENANT_ID,
)
from sportscanner.storage.postgres.tables import SportsVenue
from sportscanner.storage.postgres.utils import generate_composite_key

ORGANISATION_WEBSITE = "https://playtomic.com"
VENUES_JSON = Path(__file__).resolve().parents[2] / "sportscanner" / "venues.json"
_TENANT_ID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)


def _playtomic_venues() -> list:
    data = json.loads(VENUES_JSON.read_text())
    block = next(b for b in data if b["organisation"] == "Playtomic")
    return block["venues"]



def _make_venue(slug: str) -> SportsVenue:
    return SportsVenue(
        composite_key=generate_composite_key([ORGANISATION_WEBSITE, slug]),
        organisation="Playtomic",
        organisation_website=ORGANISATION_WEBSITE,
        venue_name="Test Venue",
        slug=slug,
        postcode="E1 6AN",
        address="London",
        latitude=51.5,
        longitude=-0.1,
        sports=["padel"],
    )


def test_resources_to_unified_splits_indoor_and_outdoor_courts():
    # Confirmed live against a real mixed venue (Padel and Coffee): merging
    # courts of different indoor/outdoor status into one grouping key hides
    # the split entirely and makes an indoor/outdoor filter impossible.
    resources = [
        PlaytomicResource(
            resource_id="indoor-court-1",
            start_date="2026-09-01",
            slots=[PlaytomicSlot(start_time="19:00:00", duration=60, price="20 GBP")],
        ),
        PlaytomicResource(
            resource_id="outdoor-court-1",
            start_date="2026-09-01",
            slots=[PlaytomicSlot(start_time="19:00:00", duration=60, price="15 GBP")],
        ),
    ]
    resource_indoor_map = {"indoor-court-1": True, "outdoor-court-1": False}
    venue = _make_venue("padel-and-coffee")

    results = _resources_to_unified(
        resources,
        venue,
        date(2026, 9, 1),
        category="Padel",
        resource_indoor_map=resource_indoor_map,
    )

    assert len(results) == 2
    by_indoor = {r.indoor: r for r in results}
    assert by_indoor[True].spaces == 1
    assert by_indoor[False].spaces == 1
    assert by_indoor[True].starting_time == by_indoor[False].starting_time


def test_resources_to_unified_same_type_courts_still_aggregate():
    resources = [
        PlaytomicResource(
            resource_id="indoor-court-1",
            start_date="2026-09-01",
            slots=[PlaytomicSlot(start_time="19:00:00", duration=60, price="20 GBP")],
        ),
        PlaytomicResource(
            resource_id="indoor-court-2",
            start_date="2026-09-01",
            slots=[PlaytomicSlot(start_time="19:00:00", duration=60, price="20 GBP")],
        ),
    ]
    resource_indoor_map = {"indoor-court-1": True, "indoor-court-2": True}
    venue = _make_venue("racketeer")

    results = _resources_to_unified(
        resources,
        venue,
        date(2026, 9, 1),
        category="Padel",
        resource_indoor_map=resource_indoor_map,
    )

    assert len(results) == 1
    assert results[0].spaces == 2
    assert results[0].indoor is True


def test_resources_to_unified_unknown_indoor_status_defaults_none():
    resources = [
        PlaytomicResource(
            resource_id="unmapped-court",
            start_date="2026-09-01",
            slots=[PlaytomicSlot(start_time="19:00:00", duration=60, price="20 GBP")],
        ),
    ]
    venue = _make_venue("some-venue")

    results = _resources_to_unified(
        resources, venue, date(2026, 9, 1), category="Padel", resource_indoor_map={}
    )

    assert len(results) == 1
    assert results[0].indoor is None


def test_resource_features_pattern_extracts_indoor_outdoor():
    # Confirmed live: the club page embeds this shape backslash-escaped
    # (\"resourceId\":...) - callers strip backslashes before matching, so
    # the pattern itself matches the plain (unescaped) form.
    content = (
        '"resources":[{"resourceId":"abc-123","name":"Court 1 Indoor",'
        '"sport":"PADEL","features":["indoor","single","turf"]},'
        '{"resourceId":"def-456","name":"Court 2 Outdoor",'
        '"sport":"PADEL","features":["outdoor","single","concrete"]}]'
    )
    matches = _RESOURCE_FEATURES_PATTERN.findall(content)
    assert matches == [
        ("abc-123", '"indoor","single","turf"'),
        ("def-456", '"outdoor","single","concrete"'),
    ]


def test_every_playtomic_venue_has_a_tenant_id():
    # A venue added to venues.json without a SLUG_TO_TENANT_ID entry is silently
    # skipped by the padel, tennis and pickleball crawlers (they log a warning
    # and crawl nothing for it), so this pairing is the real contract.
    venues = {v["slug"] for v in _playtomic_venues()}
    assert sorted(venues - set(SLUG_TO_TENANT_ID)) == []


def test_no_orphan_tenant_ids():
    venues = {v["slug"] for v in _playtomic_venues()}
    assert sorted(set(SLUG_TO_TENANT_ID) - venues) == []


def test_tenant_ids_are_uuid_shaped_and_unique():
    bad = {s: t for s, t in SLUG_TO_TENANT_ID.items() if not _TENANT_ID_RE.match(t)}
    assert bad == {}
    assert len(set(SLUG_TO_TENANT_ID.values())) == len(SLUG_TO_TENANT_ID)


def test_playtomic_sports_are_known_values():
    allowed = {"badminton", "squash", "pickleball", "padel", "tennis"}
    for venue in _playtomic_venues():
        assert venue["sports"], venue["slug"]
        assert set(venue["sports"]) <= allowed, venue["slug"]


def test_the_booking_link_opens_on_the_sport_that_was_searched():
    from sportscanner.crawlers.parsers.playtomic.core.strategy import _booking_url

    day = date(2027, 1, 5)
    padel = "https://playtomic.com/clubs/social-sports-wembley?date=2027-01-05"
    assert _booking_url("wembley-padel", day) == padel
    assert _booking_url("wembley-padel", day, "Pickleball") == f"{padel}&sport=PICKLEBALL"


def test_price_is_the_cheapest_doubles_court():
    def court(name, price):
        return PlaytomicResource(
            resource_id=name,
            start_date="2026-09-01",
            slots=[PlaytomicSlot(start_time="19:00:00", duration=60, price=price)],
        )

    def shown(*courts):
        [row] = _resources_to_unified(
            list(courts), _make_venue("v"), date(2026, 9, 1), single_courts=frozenset({"single"})
        )
        return row.price

    single = court("single", "9 GBP")
    assert shown(court("a", "100 GBP"), court("b", "20 GBP"), single) == "£20.00"
    assert shown(single) == "£9.00"


def test_courts_saved_without_singles_are_read_again(tmp_path, monkeypatch):
    from sportscanner.crawlers.parsers.playtomic.core import strategy

    now = strategy._time.time()
    path = tmp_path / "indoor.json"
    path.write_text(json.dumps({
        "old": {"fetched_at": now, "map": {"x": True}},
        "new": {"fetched_at": now, "map": {"y": True}, "single": ["y"]},
    }))
    monkeypatch.setenv("PLAYTOMIC_INDOOR_CACHE_PATH", str(path))
    for name, value in {
        "_resource_indoor_cache": {}, "_resource_indoor_cache_fetched_at": {},
        "_single_courts": {}, "_resource_indoor_cache_loaded": False,
    }.items():
        monkeypatch.setattr(strategy, name, value)
    strategy._load_resource_indoor_cache()
    assert strategy._resource_indoor_cache == {"new": {"y": True}}
    assert strategy._single_courts == {"new": frozenset({"y"})}
    strategy._save_resource_indoor_cache()
    assert json.loads(path.read_text())["new"]["single"] == ["y"]
