import json
from datetime import date

from sportscanner.crawlers.parsers.flowonl.scraper import TENANTS, FlowOnlCrawler
from sportscanner.storage.postgres.tables import SportsVenue


def test_every_tenant_sport_matches_venues_json():
    with open("sportscanner/venues.json") as handle:
        organisations = {
            org["organisation_website"]: org["venues"] for org in json.load(handle)
        }
    for host, sports in TENANTS.items():
        offered = {sport for venue in organisations[host] for sport in venue["sports"]}
        assert offered == set(sports), host


def test_request_uses_the_tenants_own_booking_site():
    host = "https://sportsandleisureroyalparks.bookings.flow.onl"
    venue = SportsVenue(
        composite_key="x",
        organisation="The Royal Parks",
        organisation_website=host,
        venue_name="Hyde Park Courts",
        slug="hyde-park-courts",
        postcode="W2 2UH",
        address="",
        latitude=51.5,
        longitude=-0.16,
        sports=["padel"],
    )
    crawler = FlowOnlCrawler(host, "padel")
    (request,) = crawler.request_strategy.generate_request_details(
        venue, date(2026, 12, 23)
    )
    assert request.url.endswith("/hyde-park-courts/activity/padel/v2/times?date=2026-12-23")
    assert request.headers["origin"] == host
    assert request.metadata.category == "Padel"
    assert (
        request.metadata.booking_url
        == f"{host}/location/hyde-park-courts/padel/2026-12-23/by-time/"
    )
