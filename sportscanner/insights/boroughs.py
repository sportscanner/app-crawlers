"""Borough reference data: ONS populations and venue-to-borough resolution."""

import json
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Dict, Iterable, Optional, Tuple

import httpx

from sportscanner.logger import logging

_POPULATION_FILE = Path(__file__).parent / "data" / "london_borough_population.json"
_POSTCODES_IO_BULK_REVERSE = "https://api.postcodes.io/postcodes"
_POSTCODES_IO_BATCH = 100
_BOROUGH_CACHE_TTL_SECONDS = 24 * 60 * 60

OUTSIDE_LONDON = "Outside London"


def borough_slug(name: str) -> str:
    return name.lower().replace(" ", "-")


def borough_name(slug: str) -> Optional[str]:
    return next((name for name in borough_population()["boroughs"] if borough_slug(name) == slug), None)

# composite_key -> (borough or None, cached_at). Venues don't move, so a failed
# lookup is retried on the next refresh rather than cached as "unknown" forever.
_borough_cache: Dict[str, Tuple[Optional[str], float]] = {}
# Serialises resolution. Reports for several sports are built in parallel, and
# without this every thread would independently see an empty cache and fire the
# same postcodes.io batches, turning one 6-request lookup into thirty.
_borough_lock = threading.Lock()


@lru_cache(maxsize=1)
def borough_population() -> dict:
    """{"year": int, "source": str, "boroughs": {name: {"code", "population"}}}."""
    with open(_POPULATION_FILE) as f:
        return json.load(f)


def london_population() -> int:
    return sum(b["population"] for b in borough_population()["boroughs"].values())


def normalise_borough(district: Optional[str]) -> Optional[str]:
    """Maps a postcodes.io `admin_district` to a London borough name, or
    OUTSIDE_LONDON for commuter-belt venues (Waltham Abbey, Weybridge, ...)."""
    if not district:
        return None
    return district if district in borough_population()["boroughs"] else OUTSIDE_LONDON


def is_london(borough: Optional[str]) -> bool:
    return borough in borough_population()["boroughs"]


# Greater London with a margin: a venue outside this box needs no closer look.
_LONDON_BOX = (51.25, 51.72, -0.55, 0.37)


def _nearest_area_borough(lat: float, lon: float) -> str:
    """Borough of the nearest bundled ONS small area ("Hackney 012B").

    Stands in while postcodes.io is unreachable. Without it a cold start during
    an outage would find no London venues and publish totals of zero.
    """
    south, north, west, east = _LONDON_BOX
    if not (south <= lat <= north and west <= lon <= east):
        return OUTSIDE_LONDON
    # demographics imports the report service, which imports this module.
    from sportscanner.insights.demographics import reference

    # 0.62: a degree of longitude over one of latitude, at London.
    nearest = min(
        reference()["areas"],
        key=lambda a: (a["latitude"] - lat) ** 2
        + ((a["longitude"] - lon) * 0.62) ** 2,
    )
    return normalise_borough(nearest["name"].rsplit(" ", 1)[0]) or OUTSIDE_LONDON


def resolve_boroughs(venues: Iterable[Tuple[str, float, float]]) -> Dict[str, Optional[str]]:
    """Resolves (composite_key, latitude, longitude) to borough names via the
    postcodes.io bulk reverse-geocoder, cached in-process for a day.

    Coordinates rather than postcodes, because several venues have no postcode
    in venues.json. Unresolvable venues map to None and are grouped as unknown.
    """
    venues = list(venues)
    with _borough_lock:
        return _resolve_boroughs_locked(venues)


def _resolve_boroughs_locked(venues) -> Dict[str, Optional[str]]:
    now = time.time()
    pending = [
        v for v in venues
        if v[1] is not None and v[2] is not None and (
            v[0] not in _borough_cache or _borough_cache[v[0]][0] is None
            or now - _borough_cache[v[0]][1] > _BOROUGH_CACHE_TTL_SECONDS
        )
    ]
    # Used for this report only, never cached, so the next one asks again.
    estimated: Dict[str, str] = {}
    for start in range(0, len(pending), _POSTCODES_IO_BATCH):
        batch = pending[start:start + _POSTCODES_IO_BATCH]
        payload = {
            "geolocations": [
                {"longitude": lon, "latitude": lat, "limit": 1, "radius": 2000}
                for _, lat, lon in batch
            ]
        }
        try:
            response = httpx.post(_POSTCODES_IO_BULK_REVERSE, json=payload, timeout=20)
            response.raise_for_status()
            results = response.json().get("result") or []
        except Exception as exc:
            logging.warning(f"Borough lookup failed for {len(batch)} venues: {exc!r}")
            estimated.update(
                (key, _nearest_area_borough(lat, lon))
                for key, lat, lon in batch
                if _borough_cache.get(key, (None, 0))[0] is None
            )
            continue
        for (key, _, _), item in zip(batch, results):
            matches = (item or {}).get("result") or []
            district = matches[0].get("admin_district") if matches else None
            _borough_cache[key] = (normalise_borough(district), now)

    return {
        key: _borough_cache.get(key, (None, 0))[0] or estimated.get(key)
        for key, _, _ in venues
    }
