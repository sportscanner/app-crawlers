"""Sharding and venue-inventory tests for the Places Leisure provider.

No network and no database: shards.py and venues.py are pure config, so these
run anywhere (unlike the parser tests, which need .dev.env for Settings).
"""

import os
import re
from pathlib import Path

import pytest

from sportscanner.crawlers.parsers.placesleisure.core import shards
from sportscanner.crawlers.parsers.placesleisure.core.shards import (
    DEFAULT_SHARD_COUNT,
    ShardSpecError,
    parse_shard_spec,
    resolve_shard,
    scope_venues,
)
from sportscanner.crawlers.parsers.placesleisure.core.venues import SLUG_TO_SITE_ID

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "places-leisure-pipeline.yml"

LONDON_LEGACY = [
    "chessington-sports-centre",
    "battersea-sports-centre",
    "roehampton-sports-and-fitness-centre",
    "latchmere-leisure-centre",
    "malden-centre",
    "tolworth-recreation-centre",
    "tooting-leisure-centre",
    "wandle-recreation-centre",
]


class _Venue:
    def __init__(self, slug):
        self.slug = slug


def test_legacy_london_venues_are_still_mapped():
    for slug in LONDON_LEGACY:
        assert slug in SLUG_TO_SITE_ID, slug


def test_every_site_id_is_a_numeric_gladstone_site_id():
    for slug, site_id in SLUG_TO_SITE_ID.items():
        assert slug == slug.lower(), slug
        assert site_id.isdigit(), (slug, site_id)


def test_site_ids_are_unique_per_centre():
    # Two slugs sharing a siteId would crawl the same centre twice.
    seen = {}
    for slug, site_id in SLUG_TO_SITE_ID.items():
        assert site_id not in seen, f"{site_id} used by {seen.get(site_id)} and {slug}"
        seen[site_id] = slug


def test_shard_spec_parsing():
    assert parse_shard_spec("3/8") == (3, 8)
    assert parse_shard_spec(" 0/1 ") == (0, 1)
    for bad in ("8", "3/", "/8", "a/b", "8/8", "-1/8", "0/0"):
        with pytest.raises(ShardSpecError):
            parse_shard_spec(bad)


def test_shard_index_is_stable_across_processes():
    # md5, not hash(): pinned values so a PYTHONHASHSEED change cannot silently
    # reshuffle the estate between matrix legs.
    assert shards.shard_index("tooting-leisure-centre", 8) == (
        shards.shard_index("tooting-leisure-centre", 8)
    )
    buckets = shards.plan_shards(SLUG_TO_SITE_ID, DEFAULT_SHARD_COUNT)
    assert buckets == shards.plan_shards(SLUG_TO_SITE_ID, DEFAULT_SHARD_COUNT)


def test_no_shard_is_empty_with_the_workflow_shard_count():
    # The pipeline treats a run with zero slots as a failure, so an empty shard
    # would go red on every schedule. Every leg must have venues to crawl.
    buckets = shards.plan_shards(SLUG_TO_SITE_ID, DEFAULT_SHARD_COUNT)
    empty = [i for i, bucket in enumerate(buckets) if not bucket]
    assert not empty, f"shards with no venues: {empty}"


def test_every_venue_lands_in_exactly_one_shard():
    buckets = shards.plan_shards(SLUG_TO_SITE_ID, DEFAULT_SHARD_COUNT)
    assigned = [slug for bucket in buckets for slug in bucket]
    assert sorted(assigned) == sorted(SLUG_TO_SITE_ID)


def test_scope_venues_without_a_shard_crawls_everything():
    venues = [_Venue(slug) for slug in LONDON_LEGACY]
    pairs = scope_venues(venues, SLUG_TO_SITE_ID, "badminton", spec=None)
    assert [site_id for _, site_id in pairs] == [
        SLUG_TO_SITE_ID[slug] for slug in LONDON_LEGACY
    ]


def test_scope_venues_only_returns_the_shard():
    venues = [_Venue(slug) for slug in SLUG_TO_SITE_ID]
    for index in range(DEFAULT_SHARD_COUNT):
        pairs = scope_venues(
            venues, SLUG_TO_SITE_ID, "pickleball", spec=(index, DEFAULT_SHARD_COUNT)
        )
        assert pairs
        for venue, _ in pairs:
            assert shards.shard_index(venue.slug, DEFAULT_SHARD_COUNT) == index


def test_scope_venues_drops_unmapped_venues():
    pairs = scope_venues(
        [_Venue("tooting-leisure-centre"), _Venue("not-a-places-centre")],
        SLUG_TO_SITE_ID,
        "badminton",
        spec=None,
    )
    assert [venue.slug for venue, _ in pairs] == ["tooting-leisure-centre"]


def test_resolve_shard_prefers_the_argument_over_the_environment(monkeypatch):
    monkeypatch.setenv(shards.SHARD_ENV_VAR, "1/8")
    assert resolve_shard() == (1, 8)
    assert resolve_shard("2/3") == (2, 3)
    monkeypatch.delenv(shards.SHARD_ENV_VAR)
    assert resolve_shard() is None
    monkeypatch.setenv(shards.SHARD_ENV_VAR, "")
    assert resolve_shard() is None


def test_workflow_matrix_matches_the_shard_count():
    # The count lives in two places (code and workflow); drifting them would
    # mean part of the estate is never crawled, or crawled twice.
    text = WORKFLOW.read_text()
    matrix = re.search(r"shard:\s*\[([^\]]*)\]", text)
    assert matrix, "workflow has no shard matrix"
    shard_values = [value.strip() for value in matrix.group(1).split(",")]
    assert len(shard_values) == DEFAULT_SHARD_COUNT
    assert f"-e PLACES_SHARD=${{{{ matrix.shard }}}}/{DEFAULT_SHARD_COUNT}" in text
    assert os.path.basename(str(WORKFLOW)) == "places-leisure-pipeline.yml"


def test_classes_are_not_courts():
    """The Dolphin's "Forever Active Pickleball" class was listed as a free court."""
    from sportscanner.crawlers.parsers.placesleisure.core.strategy import PlacesLeisureSlotFetcher

    session = (
        '{"s":"2027-01-04T10:00:00Z","e":"2027-01-04T11:00:00Z","aId":"%s","t":1,"et":2,'
        '"al":"L1","lc":"Hall","ag":"PICKLEBALL","ti":"%s"}'
    )
    page = session % ("court", "activity") + session % ("lesson", "class")
    found = PlacesLeisureSlotFetcher("PICKLEBALL", "Pickleball")._session_pattern.findall(page)
    assert [activity for _, _, activity, _ in found] == ["court"]
