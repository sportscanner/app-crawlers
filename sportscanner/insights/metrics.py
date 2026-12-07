"""Pure metric definitions over hourly slot buckets.

A bucket is one venue's courts for one clock hour on one date: how many court
units were offered (`cap`), how many were still free at the last observation
before start (`free`) and the listed price per court-hour (`pph`). Everything
here is plain Python so the definitions can be tested without a database.

Definitions (kept in step with the methodology copy on the frontend):
- Occupancy = booked court-hours / offered court-hours, booked = cap - free.
- Estimated booking value = booked court-hours x listed price per hour. Court
  hire only, at listed prices, before any discounts. It is not revenue.
- Peak = weekdays 07:00-09:00 and 17:00-22:00 plus all weekend hours, matching
  the convention other UK court market reports use so figures compare.
"""

from dataclasses import dataclass, field
from datetime import date
from statistics import mean, median
from typing import Dict, Iterable, List, Optional

# Below this many offered court-hours, or this many distinct days, a venue's
# occupancy is too noisy to show (one busy evening is not a trend).
MIN_COURT_HOURS_FOR_OCCUPANCY = 20
MIN_DAYS_FOR_OCCUPANCY = 3
# Share of observed hours each setting needs before a venue counts as mixed.
MIN_MIXED_SHARE = 0.05
# The weekday x hour profile needs every weekday represented before realised
# history replaces the forward book.
MIN_DAYS_FOR_REALISED_PROFILE = 7
MIN_PRICED_SHARE_FOR_VALUE = 0.8
RUN_RATE_DAYS = 28
_WEEKDAY_PEAK_HOURS = frozenset({7, 8, 17, 18, 19, 20, 21})

METRIC_DEFINITIONS = {
    "booking_value": {
        "label": "Booking value",
        "definition": "Court hire at listed prices, including VAT, before platform commission.",
    },
    "occupancy": {
        "label": "Occupancy",
        "definition": "Share of offered court-hours that are booked.",
    },
    "revpah": {
        "label": "RevPAH",
        "definition": "Booking value per available court-hour.",
    },
    "booking_value_per_court": {
        "label": "Booking value per court",
        "definition": "Monthly booking value divided by courts.",
    },
    "courts_per_100k": {
        "label": "Courts per 100k",
        "definition": "Public courts per 100,000 residents.",
    },
}


# slots=True: a padel market build holds ~50k of these at once.
@dataclass(frozen=True, slots=True)
class Bucket:
    composite_key: str
    day: date
    dow: int  # ISO weekday, Monday = 1
    hour: int
    realised: bool  # True once the hour has started; False for forward bookings
    free: float
    cap: float
    pph: Optional[float]
    indoor: Optional[bool]
    # True when any slot in the hour was outdoor. With `indoor` (any slot
    # indoor) this tells a venue with both kinds of court from a single kind.
    outdoor: Optional[bool] = None

    @property
    def booked(self) -> float:
        return max(self.cap - self.free, 0.0)


def is_peak(dow: int, hour: int) -> bool:
    return dow >= 6 or hour in _WEEKDAY_PEAK_HOURS


def _ratio(numerator: float, denominator: float) -> Optional[float]:
    return numerator / denominator if denominator > 0 else None



@dataclass
class Tally:
    """Running sums for one group of buckets (a venue, a borough, an hour...)."""

    offered: float = 0.0
    booked: float = 0.0
    value: float = 0.0
    priced_offered: float = 0.0
    priced_booked: float = 0.0
    price_weighted: float = 0.0
    price_min: Optional[float] = None
    price_max: Optional[float] = None
    days: set = field(default_factory=set)

    def add(self, b: Bucket) -> None:
        self.offered += b.cap
        self.booked += b.booked
        self.days.add(b.day)
        if b.pph is not None:
            self.value += b.booked * b.pph
            self.priced_offered += b.cap
            self.priced_booked += b.booked
            self.price_weighted += b.cap * b.pph
            self.price_min = b.pph if self.price_min is None else min(self.price_min, b.pph)
            self.price_max = b.pph if self.price_max is None else max(self.price_max, b.pph)

    @property
    def measurable(self) -> bool:
        return self.offered >= MIN_COURT_HOURS_FOR_OCCUPANCY and len(self.days) >= MIN_DAYS_FOR_OCCUPANCY

    @property
    def occupancy(self) -> Optional[float]:
        return _ratio(self.booked, self.offered) if self.measurable else None

    @property
    def booked_price(self) -> Optional[float]:
        """Average listed price of the court-hours that were actually booked. Below
        the listed average when bookings lean to cheaper (off-peak) hours."""
        return _ratio(self.value, self.priced_booked) if self.measurable else None

    @property
    def avg_price(self) -> Optional[float]:
        """Listed price per court-hour, weighted by the hours each price applies to."""
        return _ratio(self.price_weighted, self.priced_offered)

    @property
    def monthly_value(self) -> Optional[float]:
        """28-day run-rate of estimated booking value over the days observed."""
        if not self.measurable or self.priced_offered < self.offered * MIN_PRICED_SHARE_FOR_VALUE:
            return None
        return self.value / len(self.days) * RUN_RATE_DAYS

    @property
    def revpah(self) -> Optional[float]:
        """Estimated booking value per offered court-hour."""
        return _ratio(self.value, self.offered) if self.monthly_value is not None else None


@dataclass
class VenueStats:
    composite_key: str
    courts: int
    realised: Tally = field(default_factory=Tally)
    realised_peak: Tally = field(default_factory=Tally)
    realised_offpeak: Tally = field(default_factory=Tally)
    forward: Tally = field(default_factory=Tally)
    # Listed prices across every observed hour, past and upcoming.
    prices: Tally = field(default_factory=Tally)
    prices_peak: Tally = field(default_factory=Tally)
    prices_offpeak: Tally = field(default_factory=Tally)
    indoor_votes: List[bool] = field(default_factory=list)
    indoor_hours: int = 0
    outdoor_hours: int = 0

    @property
    def indoor(self) -> Optional[bool]:
        if not self.indoor_votes:
            return None
        return sum(self.indoor_votes) * 2 >= len(self.indoor_votes)

    @property
    def mixed_setting(self) -> bool:
        """Both indoor and outdoor courts, each in at least MIN_MIXED_SHARE of
        observed hours, so a one-off mislabelled slot doesn't count."""
        total = len(self.indoor_votes)
        if not total:
            return False
        return min(self.indoor_hours, self.outdoor_hours) >= MIN_MIXED_SHARE * total


def venue_stats(buckets: Iterable[Bucket], courts: Dict[str, int]) -> Dict[str, VenueStats]:
    stats: Dict[str, VenueStats] = {}
    for b in buckets:
        s = stats.get(b.composite_key)
        if s is None:
            s = stats[b.composite_key] = VenueStats(b.composite_key, courts.get(b.composite_key, 0))
        peak = is_peak(b.dow, b.hour)
        if b.realised:
            s.realised.add(b)
            (s.realised_peak if peak else s.realised_offpeak).add(b)
        else:
            s.forward.add(b)
        s.prices.add(b)
        (s.prices_peak if peak else s.prices_offpeak).add(b)
        if b.indoor is not None:
            s.indoor_votes.append(b.indoor)
            if b.indoor:
                s.indoor_hours += 1
            if b.outdoor if b.outdoor is not None else not b.indoor:
                s.outdoor_hours += 1
    return stats


def hourly_profile(buckets: Iterable[Bucket]) -> List[dict]:
    """Occupancy by weekday x hour. Uses realised hours once they cover a full
    week, and the forward book (bookings already made for the next 7 days)
    before that, e.g. in the first days after history collection starts."""
    realised: Dict[tuple, Tally] = {}
    forward: Dict[tuple, Tally] = {}
    realised_days = set()
    for b in buckets:
        (realised if b.realised else forward).setdefault((b.dow, b.hour), Tally()).add(b)
        if b.realised:
            realised_days.add(b.day)
    source = realised if len(realised_days) >= MIN_DAYS_FOR_REALISED_PROFILE or not forward else forward
    return [
        {
            "dow": dow,
            "hour": hour,
            "occupancy": _ratio(t.booked, t.offered),
            "court_hours": round(t.offered, 1),
            # Average booked value per occurrence of this weekday-hour, for the value heatmap.
            "booking_value": round(t.value / len(t.days), 2) if t.days else None,
            "avg_price": round(t.avg_price, 2) if t.avg_price is not None else None,
            "basis": "realised" if source is realised else "forward",
        }
        for (dow, hour), t in sorted(source.items())
    ]


def median_or_none(values: Iterable[Optional[float]]) -> Optional[float]:
    present = [v for v in values if v is not None]
    return median(present) if present else None


def mean_or_none(values: Iterable[Optional[float]]) -> Optional[float]:
    present = [v for v in values if v is not None]
    return mean(present) if present else None
