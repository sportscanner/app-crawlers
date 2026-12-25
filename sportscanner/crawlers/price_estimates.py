"""Price estimates for venues whose booking site does not share prices.

A national figure misleads: badminton is about £11 an hour in some towns and £22 in
parts of London. So a venue gets the median of its nearest priced neighbours.
Estimates are stored with "~" in front, the website labels them, and market
figures leave them out.
"""

from math import asin, cos, radians, sin, sqrt
from statistics import median
from typing import Dict, Iterable, List, NamedTuple

from sqlalchemy import text

from sportscanner.logger import logging
from sportscanner.storage.postgres.database import engine

NEIGHBOURS = 5
MIN_NEIGHBOURS = 3
MAX_MILES = 30

# Everyone Active badminton was recorded at a made-up £18 until 25 Dec 2026.
_PRICED_VENUES = text("""
    SELECT v.composite_key, v.latitude, v.longitude,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY p.price_per_hour)::float AS hourly
    FROM public.daily_price_snapshot p
    JOIN public.sportsvenue v ON v.composite_key = p.composite_key
    WHERE p.sport = :sport AND p.price_per_hour > 0
      AND p.observed_on >= CURRENT_DATE - 3
      AND NOT (p.sport = 'badminton' AND v.organisation = 'Everyone Active'
               AND p.observed_on <= DATE '2026-12-25')
    GROUP BY v.composite_key, v.latitude, v.longitude
""")
_VENUES = text(
    "SELECT composite_key, latitude, longitude FROM public.sportsvenue "
    "WHERE composite_key = ANY(:keys)"
)


class Priced(NamedTuple):
    composite_key: str
    latitude: float
    longitude: float
    hourly: float


def _miles(a, b) -> float:
    lat_a, lat_b = radians(a.latitude), radians(b.latitude)
    h = (
        sin((lat_b - lat_a) / 2) ** 2
        + cos(lat_a) * cos(lat_b) * sin(radians(b.longitude - a.longitude) / 2) ** 2
    )
    return 3959 * 2 * asin(sqrt(h))


def nearest_median(venue, priced: List[Priced]):
    """Median hourly price of the closest priced venues, None if too few are near."""
    near = sorted(
        (miles, other.hourly)
        for other in priced
        if other.composite_key != venue.composite_key
        and (miles := _miles(venue, other)) <= MAX_MILES
    )[:NEIGHBOURS]
    return median(hourly for _, hourly in near) if len(near) >= MIN_NEIGHBOURS else None


def nearby_hourly_prices(sport: str, composite_keys: Iterable[str]) -> Dict[str, float]:
    """Hourly estimate per venue. Empty on failure: a crawl must not depend on it."""
    keys = sorted(set(composite_keys))
    if not keys:
        return {}
    try:
        with engine.connect() as conn:
            priced = [Priced(*row) for row in conn.execute(_PRICED_VENUES, {"sport": sport})]
            venues = conn.execute(_VENUES, {"keys": keys}).all()
    except Exception as exc:
        logging.warning(f"No nearby {sport} prices this run: {exc!r}")
        return {}
    estimates = {v.composite_key: nearest_median(v, priced) for v in venues}
    return {key: hourly for key, hourly in estimates.items() if hourly is not None}
