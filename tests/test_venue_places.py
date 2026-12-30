"""Search distance comes from these points, so one wrong sign hides a venue."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("sync_venues", ROOT / "scripts" / "sync_venues.py")
sync_venues = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync_venues)


def test_every_venue_is_in_the_uk():
    """Four venues had latitude and longitude swapped and one a missing minus sign."""
    outside = [
        row["slug"]
        for row in sync_venues.wanted_rows().values()
        if not (49 < row["latitude"] < 61 and -8.7 < row["longitude"] < 1.8)
    ]
    assert outside == []


def test_only_a_real_change_of_place_counts_as_moved():
    here = {"postcode": "WD18 7HP", "latitude": 51.65, "longitude": -0.41}
    assert not sync_venues.has_moved(here, {**here, "latitude": 51.6504})
    assert sync_venues.has_moved(here, {**here, "longitude": 0.41})
    assert sync_venues.has_moved(here, {**here, "postcode": "N13 5XQ"})
