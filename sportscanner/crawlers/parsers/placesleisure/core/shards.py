"""
Deterministic sharding for the Places Leisure crawl.

Places Leisure needs one availability request per scheduled timeslot (the
endpoint has no bulk mode, see core/strategy.py) and the provider enforces an
IP-scoped sliding window of roughly 30 requests per 60 seconds. A single job
covering the whole estate therefore cannot finish inside a workflow timeout,
so the estate is split into N shards. Each shard runs as its own GitHub
Actions matrix leg, on its own runner IP, and crawls only its own venues.

Selection is a stable MD5 of the venue slug, never Python's built-in `hash()`:
that one is randomised per process (PYTHONHASHSEED), so venues would wander
between shards on every run and no test could pin the assignment. The same
rule keeps a centre's badminton and pickleball work in one shard, because
selection is by slug rather than by (slug, sport).

The shard spec is `<index>/<count>`, index zero-based, so `3/8` crawls every
venue where `md5(slug) % 8 == 3`. It comes from the `PLACES_SHARD` environment
variable, which is all the workflow has to set; `--shard i/N` on the pipeline
sets the same variable.

Shards must never write outside their own venue set. The Places pipeline
writes with `insert_records_to_table`, whose stale-row UPDATE is scoped to the
`composite_key`s of the batch it was given, and `record_slot_history`, which is
scoped to rows refreshed since the run started. Neither truncates by
organisation, so a shard's write only ever touches its own venues' rows.
"""

from __future__ import annotations

import hashlib
import os
from typing import Any, Iterable, List, Mapping, Optional, Sequence, Tuple, Union

from sportscanner.logger import logging

SHARD_ENV_VAR = "PLACES_SHARD"

# Chosen from measured per-request volume and latency, see
# docs/clubs/places-leisure.md. Must stay in sync with the matrix in
# .github/workflows/places-leisure-pipeline.yml; tests/crawlers/
# test_placesleisure.py asserts both, and that no shard is empty.
DEFAULT_SHARD_COUNT = 8


class ShardSpecError(ValueError):
    """Raised for a malformed, out-of-range or empty-shard spec."""


def parse_shard_spec(raw: str) -> Tuple[int, int]:
    """`"3/8"` -> `(3, 8)`. Zero-based index, count must be >= 1."""
    text = (raw or "").strip()
    if "/" not in text:
        raise ShardSpecError(
            f"invalid shard spec {raw!r}: expected '<index>/<count>', e.g. '0/8'"
        )
    index_text, count_text = text.split("/", 1)
    try:
        index, count = int(index_text), int(count_text)
    except ValueError as exc:
        raise ShardSpecError(
            f"invalid shard spec {raw!r}: index and count must be integers"
        ) from exc
    if count < 1:
        raise ShardSpecError(f"invalid shard spec {raw!r}: count must be >= 1")
    if not 0 <= index < count:
        raise ShardSpecError(
            f"invalid shard spec {raw!r}: index must satisfy 0 <= index < {count}"
        )
    return index, count


def resolve_shard(
    spec: Optional[Union[str, Tuple[int, int]]] = None,
) -> Optional[Tuple[int, int]]:
    """The active shard: explicit argument, else `$PLACES_SHARD`, else None.

    Accepts an already-parsed `(index, count)` too, so the pipeline can pass a
    value straight through. None means "crawl the whole estate", which is what
    a local run and the per-sport `__main__` test blocks do."""
    if isinstance(spec, tuple):
        index, count = spec
        return parse_shard_spec(f"{index}/{count}")
    raw = spec if spec is not None else os.environ.get(SHARD_ENV_VAR)
    if raw is None or not raw.strip():
        return None
    return parse_shard_spec(raw)


def shard_index(slug: str, count: int) -> int:
    """Stable shard for a venue slug. Independent of PYTHONHASHSEED/process."""
    if count < 1:
        raise ShardSpecError(f"shard count must be >= 1, got {count}")
    digest = hashlib.md5(slug.encode("utf-8")).hexdigest()
    return int(digest, 16) % count


def in_shard(slug: str, spec: Optional[Tuple[int, int]]) -> bool:
    """True when `slug` belongs to `spec`, or when there is no shard."""
    if spec is None:
        return True
    index, count = spec
    return shard_index(slug, count) == index


def select_shard(venues: Sequence, spec: Optional[Tuple[int, int]] = None) -> List:
    """Filter anything with a `.slug` attribute down to the active shard."""
    if spec is None:
        return list(venues)
    return [venue for venue in venues if in_shard(venue.slug, spec)]


def plan_shards(slugs: Iterable[str], count: int) -> List[List[str]]:
    """Distribution preview, for sizing `count` and for tests."""
    buckets: List[List[str]] = [[] for _ in range(count)]
    for slug in slugs:
        buckets[shard_index(slug, count)].append(slug)
    for bucket in buckets:
        bucket.sort()
    return buckets


def describe(spec: Optional[Tuple[int, int]]) -> str:
    if spec is None:
        return "all venues (no shard selected)"
    index, count = spec
    return f"shard {index + 1}/{count} (md5(slug) % {count} == {index})"


def scope_venues(
    sports_venues: Sequence,
    slug_to_site_id: Mapping[str, str],
    label: str,
    spec: Optional[Tuple[int, int]] = None,
) -> List[Tuple[Any, str]]:
    """The crawl plan for one sport: `(venue, siteId)` pairs for this shard.

    Venues missing from `slug_to_site_id` are a configuration error rather
    than a sharding one, so they are reported against the whole estate and
    then dropped. `spec=None` crawls every venue, which is what a local run
    or a single-container run does.
    """
    unmatched = [v.slug for v in sports_venues if v.slug not in slug_to_site_id]
    if unmatched:
        logging.warning(
            f"Places Leisure: {len(unmatched)} venue(s) have no siteId in "
            f"SLUG_TO_SITE_ID - add them to core/venues.py: {unmatched}"
        )
    shard = resolve_shard(spec)
    selected = select_shard(sports_venues, shard)
    pairs = [
        (v, slug_to_site_id[v.slug]) for v in selected if v.slug in slug_to_site_id
    ]
    logging.info(
        f"Places Leisure {label}: {describe(shard)} -> {len(pairs)} of "
        f"{len(sports_venues)} venue(s) in this run"
    )
    return pairs
