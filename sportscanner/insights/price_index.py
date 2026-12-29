"""Court Price Index: venue-level prices behind the research price reports.

Built from the same venue rows as the market reports (`service.market_report`),
so prices, peak hours and occupancy follow one set of rules, including the
handling of sold-out slots that booking sites stop listing. The research app
adds ONS geography and renders the reports. No third-party price data.
"""

from datetime import timedelta

from sportscanner.insights import service

QUERY_ID = "price-index-v2"
_VENUE_FIELDS = (
    "composite_key",
    "venue_name",
    "organisation",
    "postcode",
    "latitude",
    "longitude",
    "courts",
    "setting",
    "occupancy",
    "avg_price_per_hour",
    "peak_price_per_hour",
    "offpeak_price_per_hour",
    "min_price_per_hour",
    "max_price_per_hour",
    "observed_days",
    "measured",
)


def _sport(sport: str) -> dict:
    report = service.market_report(sport)
    venues = [{field: row[field] for field in _VENUE_FIELDS} for row in report["venues"]]
    return {
        "sport": sport,
        "generated_at": report["generated_at"].isoformat(),
        "venues_tracked": len(venues),
        "venues_priced": sum(v["avg_price_per_hour"] is not None for v in venues),
        "venues": venues,
    }


def price_index() -> dict:
    """Venue-level prices for all five sports, across the UK. The market reports
    are cached and kept warm, so this only reshapes them."""
    sports = {sport: _sport(sport) for sport in service._SPORTS}
    now = service._now_london()
    return {
        "query_id": QUERY_ID,
        "generated_at": now.isoformat(),
        "window_start": (now - timedelta(days=service.REALISED_WINDOW_DAYS)).isoformat(),
        "window_end": (now + timedelta(days=service.FORWARD_WINDOW_DAYS)).isoformat(),
        "window_days": service.REALISED_WINDOW_DAYS,
        "forward_days": service.FORWARD_WINDOW_DAYS,
        "scope": "UK venues; listed price per court-hour, weighted by the hours each price applies to",
        "sports": sports,
    }
