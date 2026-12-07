"""Catchment context around a map point: nearby venues, residents and boroughs."""

from sportscanner.insights import service
from sportscanner.insights.boroughs import borough_population
from sportscanner.insights.metrics import median_or_none
from sportscanner.insights.demographics import radius_population


def catchment(sport, latitude, longitude, radius):
    """Cached per pin (about 10m precision) and radius, like the reports it
    reads from: map clicks and the copilot ask for the same site repeatedly."""
    return service._cached(
        f"catchment:{sport}:{latitude:.4f}:{longitude:.4f}:{radius:g}",
        lambda: _build_catchment(sport, latitude, longitude, radius),
    )


def _build_catchment(sport, latitude, longitude, radius):
    market = service.market_report(sport)
    nearby = []
    for venue in market["venues"]:
        if venue["latitude"] is None or venue["longitude"] is None:
            continue
        distance = service._haversine_miles(
            latitude, longitude, venue["latitude"], venue["longitude"]
        )
        if distance <= radius:
            nearby.append({**venue, "distance_miles": round(distance, 2)})
    nearby.sort(key=lambda v: v["distance_miles"])
    demographics = radius_population(latitude, longitude, radius)
    courts = sum(v["courts"] or 0 for v in nearby)
    return {
        "sport": sport,
        "latitude": latitude,
        "longitude": longitude,
        "radius_miles": radius,
        "demographics": demographics,
        "venues": nearby,
        "summary": {
            "venues": len(nearby),
            "courts": courts,
            "median_price": median_or_none(v["avg_price_per_hour"] for v in nearby),
            "median_occupancy": median_or_none(v["occupancy"] for v in nearby),
            "measured_venues": sum(v["measured"] for v in nearby),
        },
        "boroughs": [
            {"name": name, **borough_population()["boroughs"][name]}
            for name in sorted(
                {
                    v["borough"]
                    for v in nearby
                    if v["borough"] in borough_population()["boroughs"]
                }
            )
        ],
    }

