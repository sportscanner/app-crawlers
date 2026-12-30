"""Registry and court-filter tests for the Matchpoint (TPC-MatchPoint) provider.

The padel venue registries in this provider (MATCHi facility ids, Padel Mates
club ids, Matchpoint tenant grids) are the only place a venue's crawl target is
declared, so a venue added to venues.json without an id silently produces no
rows. These tests keep the three mappings reconciled with venues.json.
"""

import asyncio
import json
from datetime import date
from pathlib import Path

from sportscanner.crawlers.parsers.matchi.core.strategy import SLUG_TO_FACILITY_ID
from sportscanner.crawlers.parsers.matchpoint.core.venues import MATCHPOINT_TENANTS
from sportscanner.crawlers.parsers.matchpoint.padel.scraper import (
    _drop_excluded_courts,
)
from sportscanner.crawlers.parsers.padelmates.core.strategy import (
    CLUB_SLUG_TO_CLUB_ID,
)

from sportscanner.storage.postgres.tables import SportsVenue

REPO = Path(__file__).parents[2]
VENUES = json.loads((REPO / "sportscanner" / "venues.json").read_text())


def _padel_slugs(organisation: str) -> set[str]:
    block = next(o for o in VENUES if o["organisation"] == organisation)
    return {v["slug"] for v in block["venues"] if "padel" in v["sports"]}


def test_matchi_padel_venues_all_have_facility_ids():
    assert _padel_slugs("Matchi") <= set(SLUG_TO_FACILITY_ID)


def test_padel_mates_venues_all_have_club_ids():
    assert _padel_slugs("Padel Mates") <= set(CLUB_SLUG_TO_CLUB_ID)


def test_matchpoint_venues_all_have_tenant_grids():
    assert _padel_slugs("Matchpoint") <= set(MATCHPOINT_TENANTS)


def test_padelstars_tenant_uses_one_grid_per_venue():
    # The PadelStars tenant holds one grid per venue, so grids must be unique
    # within the tenant; a copy-paste duplicate would crawl the same venue twice.
    grids = [
        tenant["grid_id"]
        for tenant in MATCHPOINT_TENANTS.values()
        if tenant["host"] == "padelstars-gb.matchpoint.com.es"
    ]
    assert len(grids) == len(set(grids))


def test_drop_excluded_courts_removes_other_sports():
    payload = {
        "Nombre": "Bournemouth Padel",
        "Columnas": [
            {"TextoPrincipal": "Padel Cupra Court (#1) - Outdoor"},
            {"TextoPrincipal": "Court 2 Bournemouth Padel - Outdoor"},
            {"TextoPrincipal": "Pickleball 1 Bournemouth - Outdoor"},
        ],
    }

    filtered = _drop_excluded_courts(payload, ["pickleball"])

    assert [c["TextoPrincipal"] for c in filtered["Columnas"]] == [
        "Padel Cupra Court (#1) - Outdoor",
        "Court 2 Bournemouth Padel - Outdoor",
    ]
    # The source payload must not be mutated: callers reuse it for other sports.
    assert len(payload["Columnas"]) == 3


def test_drop_excluded_courts_without_patterns_keeps_every_column():
    payload = {"Columnas": [{"TextoPrincipal": "Court 1"}]}
    assert _drop_excluded_courts(payload, [])["Columnas"] == payload["Columnas"]


def test_booking_link_names_the_centre_and_day(monkeypatch):
    """Five PadelStars centres share a site that opens on Reading without an id."""
    from sportscanner.crawlers.parsers.matchpoint.padel import scraper

    seen = []

    async def cuadro(*args, **kwargs):
        return {"Columnas": [{"TextoPrincipal": "Court 1"}]}

    monkeypatch.setattr(scraper, "fetch_cuadro_raw", cuadro)
    crawler = scraper.MatchpointPadelCrawler()
    monkeypatch.setattr(
        crawler.response_parser_strategy,
        "parse",
        lambda raw: seen.append(raw.requestMetadata.metadata.booking_url) or [],
    )
    venue = SportsVenue(
        composite_key="b94cf73e", organisation="Matchpoint", organisation_website="w",
        venue_name="v", slug="s", postcode="SO50 9HT", address="a",
        latitude=1, longitude=1, sports=["padel"],
    )
    asyncio.run(
        crawler._fetch_date(None, "key", venue, date(2027, 1, 5), "x.matchpoint.com.es", 7)
    )
    assert seen == ["https://x.matchpoint.com.es/Booking/Grid.aspx?id=7&date=05-01-2027"]
