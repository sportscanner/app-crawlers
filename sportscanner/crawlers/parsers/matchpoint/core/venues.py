"""Matchpoint (TPC-MatchPoint) tenant registry.

Each club is a separate ASP.NET WebForms tenant on ``{host}.matchpoint.com.es``.
The availability grid id (``idCuadro``) is the tenant's padel/location grid:
most tenants expose padel as grid 4, while the multi-location PadelStars tenant
has one grid per venue. Slugs match ``sportscanner/venues.json``.

Add a venue here when it is added to venues.json; the crawler skips venues
without an entry rather than guessing a grid.
"""

from typing import Dict, List, TypedDict


class _MatchpointTenantRequired(TypedDict):
    host: str
    grid_id: int


class MatchpointTenant(_MatchpointTenantRequired, total=False):
    # Court names on this grid that belong to a different sport than the
    # crawler's category, matched case-insensitively as substrings of the
    # column's TextoPrincipal. Some tenants book several sports on one grid.
    exclude_courts: List[str]


# Booking sites that answer 404 on every page, including the home page (checked from
# two networks in December 2026). They are not requested. Remove a host if it returns.
CLOSED_HOSTS = frozenset(
    {
        "acornpadelclub-ie.matchpoint.com.es",
        "zingpadel-gb.matchpoint.com.es",
    }
)


MATCHPOINT_TENANTS: Dict[str, MatchpointTenant] = {
    # Existing Stratford venue (kept here for the complete provider registry).
    "stratford-padel-club": {
        "host": "stratfordpadelclub.matchpoint.com.es",
        "grid_id": 4,
    },
    "sevenoaks-padel": {
        "host": "sevenoakspadelclub-gb.matchpoint.com.es",
        "grid_id": 4,
    },
    "the-heron-padel-club": {
        "host": "theheronpadelclub-gb.matchpoint.com.es",
        "grid_id": 4,
    },
    "bromley-sports-club": {
        "host": "bromleysportsclub-gb.matchpoint.com.es",
        "grid_id": 4,
    },
    "acorn-padel-club": {
        "host": "acornpadelclub-ie.matchpoint.com.es",
        "grid_id": 4,
    },
    "padelstars-guildford": {
        "host": "padelstars-gb.matchpoint.com.es",
        "grid_id": 17,
    },
    "padelstars-taunton": {
        "host": "padelstars-gb.matchpoint.com.es",
        "grid_id": 14,
    },
    # Added December 2026 (one grid per venue on the shared PadelStars tenant).
    "padelstars-southampton": {
        "host": "padelstars-gb.matchpoint.com.es",
        "grid_id": 7,
    },
    "padelstars-bracknell": {
        "host": "padelstars-gb.matchpoint.com.es",
        "grid_id": 8,
    },
    "padelstars-basildon": {
        "host": "padelstars-gb.matchpoint.com.es",
        "grid_id": 10,
    },
    "padelstars-bournemouth": {
        "host": "padelstars-gb.matchpoint.com.es",
        "grid_id": 12,
        # The Bournemouth grid books one pickleball court alongside its padel
        # courts, so without this filter pickleball availability is reported
        # as padel.
        "exclude_courts": ["pickleball"],
    },
    "zing-padel-hemel-hempstead": {
        "host": "zingpadel-gb.matchpoint.com.es",
        "grid_id": 4,
    },
    "brentwood-padel-club": {
        "host": "padel123.co.uk",
        "grid_id": 4,
    },
    "marden-cricket-and-hockey-club": {
        "host": "mardensportsclub-gb.matchpoint.com.es",
        "grid_id": 4,
    },
}
