"""Leisure Hub (LhWeb) tenant registry.

Leisure Hub is the same booking engine CitySport and UEL SportsDock run, but
each operator (council, leisure trust, university) is a separate tenant behind
its own host, with its own site ids. Every entry here was verified live against
the public, anonymous timetable API:

    GET {base_url}/api/Sites
        -> [{"Id": 6, "DisplayName": "Heywood Sports Village", ...}]
    GET {base_url}/api/Sites/{site_id}/Timetables/ActivityBookings?date=YYYY/MM/DD&pid=0
        -> [{"DisplayName": "Badminton", "ActivityGroupDescription": ...,
             "StartTime": ..., "EndTime": ..., "Price": ..., "AvailablePlaces": ...}]

No key, no cookie and no account is needed for either call (only completing a
booking is gated), so this stays inside the "public availability only" rule.

Site ids are per tenant and are NOT sequential or stable across tenants - always
resolve them from `/api/Sites` by `DisplayName` when adding a venue, never infer
them from another tenant's numbering. Slugs match ``sportscanner/venues.json``.

Add a venue here when it is added to venues.json; the crawler skips venues that
have no entry rather than guessing a host or site id.
"""

from typing import Dict, Optional, Tuple, TypedDict


class _LeisureHubSiteRequired(TypedDict):
    # Tenant API root, including the LhWeb path prefix, e.g.
    # "https://leisurehub.durham.gov.uk/LhWeb/en". Case of the prefix varies by
    # tenant (`/LhWeb/en`, `/LhWeb`, `/lhweb` for Fife) and all three were
    # verified live - keep whatever the tenant actually serves.
    base_url: str
    site_id: int


class LeisureHubSite(_LeisureHubSiteRequired, total=False):
    # Optional override for the badminton activity name, matched
    # case-insensitively against ActivityGroupDescription. Leave unset (the
    # default rule already matches every tenant in this registry): the default
    # accepts any activity whose name mentions badminton but not pickleball, so
    # it copes with the wildly different descriptions tenants write
    # ("Badminton", "Badminton - 55 mins (booking includes 5 min set up time)",
    # "Max 4 players - Badminton is a fast-paced racket sport ...", ...).
    # Only set this for a tenant whose badminton court hire is not called
    # badminton at all.
    activity_filter: Optional[str]


# organisation_website values of the venues.json organisations this crawler
# serves. One crawler covers all of them (see badminton/scraper.py), so its
# venue queries are scoped by this tuple instead of a single organisation.
LEISURE_HUB_ORGANISATION_WEBSITES: Tuple[str, ...] = (
    "https://www.yourtrustrochdale.co.uk",
    "https://www.fifeleisure.org.uk",
    "https://leisure.northlincs.gov.uk",
    "https://www.teesactive.co.uk",
    "https://www.edlc.co.uk",
    "https://leisurehub.durham.gov.uk",
    "https://leisure.broxbourne.gov.uk",
    "https://sportonline.manchester.ac.uk",
)

# Hosts that drop connections from every machine we crawl from. Each one costs the
# pipeline about 30 seconds of connect timeouts and returns nothing, so they are
# not requested. Remove an entry once the host answers from a crawler again.
UNREACHABLE_HOSTS = {"leisurehub.durham.gov.uk"}

LEISURE_HUB_SITES: Dict[str, LeisureHubSite] = {
    # Your Trust Rochdale
    "heywood-sports-village": {
        "base_url": "https://yourtrustrochdaleolb.co.uk/LhWeb",
        "site_id": 6,
    },
    "littleborough-sports-centre": {
        "base_url": "https://yourtrustrochdaleolb.co.uk/LhWeb",
        "site_id": 5,
    },
    "middleton-arena": {
        "base_url": "https://yourtrustrochdaleolb.co.uk/LhWeb",
        "site_id": 2,
    },
    "rochdale-leisure-centre": {
        "base_url": "https://yourtrustrochdaleolb.co.uk/LhWeb",
        "site_id": 1,
    },
    # Fife Leisure Trust (lower-case /lhweb prefix on this tenant)
    "carnegie-leisure-centre": {
        "base_url": "https://fifeleisure.fife.gov.uk/lhweb",
        "site_id": 3,
    },
    "cowdenbeath-leisure-centre": {
        "base_url": "https://fifeleisure.fife.gov.uk/lhweb",
        "site_id": 4,
    },
    "cupar-sports-centre": {
        "base_url": "https://fifeleisure.fife.gov.uk/lhweb",
        "site_id": 5,
    },
    "dalgety-bay-sports-centre": {
        "base_url": "https://fifeleisure.fife.gov.uk/lhweb",
        "site_id": 6,
    },
    "duloch-leisure-centre": {
        "base_url": "https://fifeleisure.fife.gov.uk/lhweb",
        "site_id": 7,
    },
    "kirkcaldy-leisure-centre": {
        "base_url": "https://fifeleisure.fife.gov.uk/lhweb",
        "site_id": 9,
    },
    "levenmouth-leisure-centre": {
        "base_url": "https://fifeleisure.fife.gov.uk/lhweb",
        "site_id": 10,
    },
    "michael-woods-sports-and-leisure-centre": {
        "base_url": "https://fifeleisure.fife.gov.uk/lhweb",
        "site_id": 12,
    },
    "waterstone-crook-sports-centre": {
        "base_url": "https://fifeleisure.fife.gov.uk/lhweb",
        "site_id": 14,
    },
    # North Lincolnshire Council (NL Active)
    "nl-active-axholme-north": {
        "base_url": "https://leisure.northlincs.gov.uk/LhWeb/en",
        "site_id": 13,
    },
    "nl-active-epworth": {
        "base_url": "https://leisure.northlincs.gov.uk/LhWeb/en",
        "site_id": 3,
    },
    "nl-active-the-pods": {
        "base_url": "https://leisure.northlincs.gov.uk/LhWeb/en",
        "site_id": 8,
    },
    # Tees Active
    "thornaby-pavilion": {
        "base_url": "https://selfservice.teesactive.co.uk/LhWeb/en",
        "site_id": 4,
    },
    # East Dunbartonshire Leisure & Culture (EDLC)
    "allander-leisure-centre": {
        "base_url": "https://booking.edlc.co.uk/LhWeb/en",
        "site_id": 4,
    },
    "kirkintilloch-leisure-centre": {
        "base_url": "https://booking.edlc.co.uk/LhWeb/en",
        "site_id": 2,
    },
    "leisuredrome": {
        "base_url": "https://booking.edlc.co.uk/LhWeb/en",
        "site_id": 1,
    },
    # Durham County Council (Leisure Hub) - site ids here are not alphabetical,
    # they reflect the order sites were created in the tenant.
    "consett-leisure-centre": {
        "base_url": "https://leisurehub.durham.gov.uk/LhWeb/en",
        "site_id": 12,
    },
    "freemans-quay-leisure-centre": {
        "base_url": "https://leisurehub.durham.gov.uk/LhWeb/en",
        "site_id": 4,
    },
    "meadowfield-leisure-centre": {
        "base_url": "https://leisurehub.durham.gov.uk/LhWeb/en",
        "site_id": 5,
    },
    "newton-aycliffe-leisure-centre": {
        "base_url": "https://leisurehub.durham.gov.uk/LhWeb/en",
        "site_id": 6,
    },
    "peterlee-leisure-centre": {
        "base_url": "https://leisurehub.durham.gov.uk/LhWeb/en",
        "site_id": 19,
    },
    "seaham-leisure-centre": {
        "base_url": "https://leisurehub.durham.gov.uk/LhWeb/en",
        "site_id": 18,
    },
    "shildon-sunnydale-leisure-centre": {
        "base_url": "https://leisurehub.durham.gov.uk/LhWeb/en",
        "site_id": 7,
    },
    "spennymoor-leisure-centre": {
        "base_url": "https://leisurehub.durham.gov.uk/LhWeb/en",
        "site_id": 8,
    },
    "teesdale-leisure-centre": {
        "base_url": "https://leisurehub.durham.gov.uk/LhWeb/en",
        "site_id": 9,
    },
    "the-louisa-centre": {
        "base_url": "https://leisurehub.durham.gov.uk/LhWeb/en",
        "site_id": 13,
    },
    "wolsingham-leisure-centre": {
        "base_url": "https://leisurehub.durham.gov.uk/LhWeb/en",
        "site_id": 15,
    },
    # Broxbourne Borough Council (Leisure Hub)
    "the-john-warner-sports-centre": {
        "base_url": "https://leisure.broxbourne.gov.uk/LhWeb/en",
        "site_id": 1,
    },
    "the-laura-trott-leisure-centre": {
        "base_url": "https://leisure.broxbourne.gov.uk/LhWeb/en",
        "site_id": 2,
    },
    # University of Manchester Sport (Leisure Hub)
    "armitage-sports-centre": {
        "base_url": "https://sportonline.manchester.ac.uk/LhWeb/en",
        "site_id": 1,
    },
}
