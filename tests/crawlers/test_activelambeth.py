from datetime import date

import pytest

from sportscanner.crawlers.parsers.activelambeth.badminton import scraper as badminton
from sportscanner.crawlers.parsers.activelambeth.squash import scraper as squash
from sportscanner.storage.postgres.tables import SportsVenue


@pytest.mark.parametrize(
    "module, slug, legacy",
    [
        (badminton, "badminton", ["badminton-40min", "badminton-60min"]),
        (squash, "squash", ["squash-court-40min"]),
    ],
)
def test_v2_activity_first_then_legacy_slugs(module, slug, legacy):
    venue = SportsVenue(
        composite_key="abc",
        organisation="Active Lambeth",
        organisation_website="https://active.lambeth.gov.uk/",
        venue_name="Brixton",
        slug="brixton-recreation-centre",
        postcode="SW9 8QQ",
        address="",
        latitude=51.4,
        longitude=-0.1,
        sports=[slug],
    )
    (request,) = module.ActiveLambethBadmintonRequestStrategy().generate_request_details(
        venue, date(2026, 12, 23)
    )
    base = "https://flow.onl/api/activities/venue/brixton-recreation-centre/activity"
    assert request.url == f"{base}/{slug}/v2/times?date=2026-12-23"
    assert request.fallback_urls == [
        f"{base}/{old}/times?date=2026-12-23" for old in legacy
    ]
    # Public booking pages never carry the API's /v2 segment.
    assert request.metadata.booking_url.endswith(
        f"/brixton-recreation-centre/{slug}/2026-12-23/by-time/"
    )
    assert len(request.fallback_booking_urls) == len(legacy)
