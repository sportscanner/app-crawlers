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

from typing import Dict, List, Optional, Tuple, TypedDict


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
    "https://online.bluecoatsports.co.uk",
    "https://portal.everybody.org.uk",
    "https://brightonbookings.xnlcloud.com",
    "https://leisurehub.active4today.co.uk",
    "https://booking.burnleyleisure.co.uk",
    "https://members.activecentres.org",
    "https://freedomarunwave.xnlcloud.com",
    "https://freedomashford.xnlcloud.com",
    "https://spectrum.xnlcloud.com",
    "https://freedomtandridge.xnlcloud.com",
    "https://freedomwrexham.xnlcloud.com",
    "https://gatesheadactive.xnlcloud.com",
    "https://great-aycliffe.xnlcloud.com",
    "https://www.imperial.ac.uk",
    "https://hub.leedsbeckett.ac.uk",
    "https://maidstoneymca.xnlcloud.com",
    "https://mmusport.xnlcloud.com",
    "https://leisurehub.midulstercouncil.org",
    "https://leisure.ne-derbyshire.gov.uk",
    "https://qmu.xnlcloud.com",
    "https://myrgusport.rgu.ac.uk",
    "https://online.rltrust.co.uk",
    "https://sportbu.xnlcloud.com",
    "https://sports.tees.ac.uk",
    "https://leisureatcheltenham.xnlcloud.com",
    "https://tringschool.xnlcloud.com",
    "https://ulsteruni.xnlcloud.com",
    "https://sportonline-live.exeter.ac.uk",
    "https://sportsbookings.leeds.ac.uk",
    "https://wslc.walsall.gov.uk",
    "https://leisure.wiltshire.gov.uk",
    "https://wirral.xnlcloud.com",
    "https://user.york-sport.com",
    "https://l-xn-hub-ext.st-andrews.ac.uk",
    "https://stmaryssportscentre.xnlcloud.com",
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
    # Bluecoat Sports (Christ's Hospital)
    "bluecoat-sports": {
        "base_url": "https://online.bluecoatsports.co.uk/LhWeb/en",
        "site_id": 1,
    },
    # Everybody Health & Leisure (Cheshire East)
    "alderley-park": {
        "base_url": "https://portal.everybody.org.uk/LhWeb/en",
        "site_id": 23,
    },
    "wilmslow-leisure-centre": {
        "base_url": "https://portal.everybody.org.uk/LhWeb/en",
        "site_id": 15,
    },
    # Freedom Leisure (Brighton & Hove)
    "withdean-sports-complex": {
        "base_url": "https://brightonbookings.xnlcloud.com/LhWeb/en",
        "site_id": 1,
    },
    # Active4Today (Newark and Sherwood)
    "dukeries-leisure-centre": {
        "base_url": "https://leisurehub.active4today.co.uk/live/en",
        "site_id": 1,
    },
    "newark-sports-and-fitness-centre": {
        "base_url": "https://leisurehub.active4today.co.uk/live/en",
        "site_id": 2,
    },
    # Burnley Leisure and Culture
    "st-peters-leisure-centre": {
        "base_url": "https://booking.burnleyleisure.co.uk/LhWeb/en",
        "site_id": 1,
    },
    # Circadian Trust (Active Lifestyle Centres)
    "bradley-stoke-lifestyle-centre": {
        "base_url": "https://members.activecentres.org/leisurehub/en",
        "site_id": 1,
    },
    "kingswood-lifestyle-centre": {
        "base_url": "https://members.activecentres.org/leisurehub/en",
        "site_id": 4,
    },
    "thornbury-lifestyle-centre": {
        "base_url": "https://members.activecentres.org/leisurehub/en",
        "site_id": 3,
    },
    "yate-lifestyle-centre": {
        "base_url": "https://members.activecentres.org/leisurehub/en",
        "site_id": 2,
    },
    # Everybody Health & Leisure (Cheshire East)
    "alsager-leisure-centre": {
        "base_url": "https://portal.everybody.org.uk/LhWeb/en",
        "site_id": 1,
    },
    "congleton-leisure-centre": {
        "base_url": "https://portal.everybody.org.uk/LhWeb/en",
        "site_id": 3,
    },
    "crewe-lifestyle-centre": {
        "base_url": "https://portal.everybody.org.uk/LhWeb/en",
        "site_id": 16,
    },
    "holmes-chapel-leisure-centre": {
        "base_url": "https://portal.everybody.org.uk/LhWeb/en",
        "site_id": 5,
    },
    "knutsford-leisure-centre": {
        "base_url": "https://portal.everybody.org.uk/LhWeb/en",
        "site_id": 6,
    },
    "macclesfield-leisure-centre": {
        "base_url": "https://portal.everybody.org.uk/LhWeb/en",
        "site_id": 7,
    },
    "poynton-leisure-centre": {
        "base_url": "https://portal.everybody.org.uk/LhWeb/en",
        "site_id": 10,
    },
    "sandbach-leisure-centre": {
        "base_url": "https://portal.everybody.org.uk/LhWeb/en",
        "site_id": 11,
    },
    "shavington-leisure-centre": {
        "base_url": "https://portal.everybody.org.uk/LhWeb/en",
        "site_id": 12,
    },
    # Fife Sports and Leisure Trust
    "east-sands-leisure-centre": {
        "base_url": "https://fifeleisure.fife.gov.uk/lhweb",
        "site_id": 8,
    },
    # Freedom Leisure (Arun)
    "arun-leisure-centre": {
        "base_url": "https://freedomarunwave.xnlcloud.com/LhWeb/en",
        "site_id": 2,
    },
    "littlehampton-wave": {
        "base_url": "https://freedomarunwave.xnlcloud.com/LhWeb/en",
        "site_id": 9,
    },
    # Freedom Leisure (Ashford)
    "stour-centre-ashford": {
        "base_url": "https://freedomashford.xnlcloud.com/LhWeb/en",
        "site_id": 1,
    },
    # Freedom Leisure (Brighton & Hove)
    "king-alfred-leisure-centre": {
        "base_url": "https://brightonbookings.xnlcloud.com/LhWeb/en",
        "site_id": 6,
    },
    "moulsecoomb-community-leisure-centre": {
        "base_url": "https://brightonbookings.xnlcloud.com/LhWeb/en",
        "site_id": 5,
    },
    "portslade-sports-centre": {
        "base_url": "https://brightonbookings.xnlcloud.com/LhWeb/en",
        "site_id": 7,
    },
    "stanley-deason-leisure-centre": {
        "base_url": "https://brightonbookings.xnlcloud.com/LhWeb/en",
        "site_id": 4,
    },
    # Freedom Leisure (Guildford)
    "ash-manor": {
        "base_url": "https://spectrum.xnlcloud.com/LhWeb/en",
        "site_id": 2,
    },
    "guildford-spectrum": {
        "base_url": "https://spectrum.xnlcloud.com/LhWeb/en",
        "site_id": 1,
    },
    # Freedom Leisure (Tandridge)
    "de-stafford-sports-centre": {
        "base_url": "https://freedomtandridge.xnlcloud.com/LhWeb/en",
        "site_id": 2,
    },
    # Freedom Leisure (Wrexham)
    "clywedog-leisure-and-activity-centre": {
        "base_url": "https://freedomwrexham.xnlcloud.com/LhWeb/en",
        "site_id": 10,
    },
    "gwyn-evans-leisure-and-activity-centre": {
        "base_url": "https://freedomwrexham.xnlcloud.com/LhWeb/en",
        "site_id": 3,
    },
    "rhosnesni-leisure-and-activity-centre": {
        "base_url": "https://freedomwrexham.xnlcloud.com/LhWeb/en",
        "site_id": 9,
    },
    "ruabon-leisure-and-activity-centre": {
        "base_url": "https://freedomwrexham.xnlcloud.com/LhWeb/en",
        "site_id": 6,
    },
    # Gateshead Active
    "gateshead-leisure-centre": {
        "base_url": "https://gatesheadactive.xnlcloud.com/LhWeb/en",
        "site_id": 1,
    },
    # Great Aycliffe Town Council
    "great-aycliffe-sports-complex": {
        "base_url": "https://great-aycliffe.xnlcloud.com/LhWeb/en",
        "site_id": 1,
    },
    # Imperial College London (Move Imperial)
    "ethos-imperial-college": {
        "base_url": "https://www.imperial.ac.uk/sport/members/en",
        "site_id": 1,
    },
    # Leeds Beckett University Sport
    "leeds-beckett-headingley-campus": {
        "base_url": "https://hub.leedsbeckett.ac.uk/LhWeb/en",
        "site_id": 1,
    },
    # Maidstone YMCA
    "maidstone-ymca": {
        "base_url": "https://maidstoneymca.xnlcloud.com/LhWeb/en",
        "site_id": 1,
    },
    # Manchester Metropolitan University Sport
    "platt-lane-sports-complex": {
        "base_url": "https://mmusport.xnlcloud.com/LhWeb/en",
        "site_id": 1,
    },
    # Mid Ulster District Council
    "cookstown-leisure-centre": {
        "base_url": "https://leisurehub.midulstercouncil.org/LhWeb/en",
        "site_id": 1,
    },
    "dungannon-leisure-centre": {
        "base_url": "https://leisurehub.midulstercouncil.org/LhWeb/en",
        "site_id": 4,
    },
    "greenvale-leisure-centre": {
        "base_url": "https://leisurehub.midulstercouncil.org/LhWeb/en",
        "site_id": 8,
    },
    # North East Derbyshire District Council
    "clay-cross-active": {
        "base_url": "https://leisure.ne-derbyshire.gov.uk/hub/en",
        "site_id": 5,
    },
    "dronfield-active": {
        "base_url": "https://leisure.ne-derbyshire.gov.uk/hub/en",
        "site_id": 1,
    },
    "killamarsh-active": {
        "base_url": "https://leisure.ne-derbyshire.gov.uk/hub/en",
        "site_id": 4,
    },
    # North Lincolnshire Council (NL Active)
    "nl-active-ancholme": {
        "base_url": "https://leisure.northlincs.gov.uk/LhWeb/en",
        "site_id": 5,
    },
    "nl-active-baysgarth": {
        "base_url": "https://leisure.northlincs.gov.uk/LhWeb/en",
        "site_id": 2,
    },
    # Queen Margaret University Sports
    "qmu-sports": {
        "base_url": "https://qmu.xnlcloud.com/LhWeb/en",
        "site_id": 1,
    },
    # RGU SPORT, Robert Gordon University
    "rgu-sport": {
        "base_url": "https://myrgusport.rgu.ac.uk/LhWeb/en",
        "site_id": 1,
    },
    # Rossendale Leisure Trust
    "adrenaline-centre": {
        "base_url": "https://online.rltrust.co.uk/LhWeb/en",
        "site_id": 3,
    },
    # SportBU, Bournemouth University
    "sportbu-talbot-campus": {
        "base_url": "https://sportbu.xnlcloud.com/LhWeb/en",
        "site_id": 1,
    },
    # Tees Active
    "billingham-forum": {
        "base_url": "https://selfservice.teesactive.co.uk/LhWeb/en",
        "site_id": 1,
    },
    # Teesside University Sport
    "teesside-university-sport": {
        "base_url": "https://sports.tees.ac.uk/LhWeb/en",
        "site_id": 1,
    },
    # The Cheltenham Trust
    "leisure-at-cheltenham": {
        "base_url": "https://leisureatcheltenham.xnlcloud.com/LhWeb/en",
        "site_id": 1,
    },
    # University of St Andrews
    "university-of-st-andrews-sport": {
        "base_url": "https://l-xn-hub-ext.st-andrews.ac.uk/LhWeb/en",
        "site_id": 1,
    },
    # St Mary's Calne
    "st-marys-calne-sports-club": {
        "base_url": "https://stmaryssportscentre.xnlcloud.com/LhWeb/en",
        "site_id": 1,
    },
    # Tring Sports Centre
    "tring-sports-centre": {
        "base_url": "https://tringschool.xnlcloud.com/LhWeb/en",
        "site_id": 1,
    },
    # Ulster University Sport
    "ulster-university-sport-belfast": {
        "base_url": "https://ulsteruni.xnlcloud.com/LhWeb/en",
        "site_id": 4,
    },
    "ulster-university-sport-coleraine": {
        "base_url": "https://ulsteruni.xnlcloud.com/LhWeb/en",
        "site_id": 1,
    },
    "ulster-university-sport-jordanstown": {
        "base_url": "https://ulsteruni.xnlcloud.com/LhWeb/en",
        "site_id": 2,
    },
    # University of Exeter Sport
    "university-of-exeter-sports-park": {
        "base_url": "https://sportonline-live.exeter.ac.uk/LhWeb/en",
        "site_id": 1,
    },
    "st-lukes-sports-centre": {
        "base_url": "https://sportonline-live.exeter.ac.uk/LhWeb/en",
        "site_id": 2,
    },
    # University of Leeds Sport
    "gryphon-sport-centre": {
        "base_url": "https://sportsbookings.leeds.ac.uk/LhWeb/en",
        "site_id": 2,
    },
    "the-edge-university-of-leeds": {
        "base_url": "https://sportsbookings.leeds.ac.uk/LhWeb/en",
        "site_id": 1,
    },
    # University of Manchester Sport
    "university-of-manchester-resfit-squash-courts": {
        "base_url": "https://sportonline.manchester.ac.uk/LhWeb/en",
        "site_id": 3,
    },
    # Walsall Council
    "bloxwich-active-living-centre": {
        "base_url": "https://wslc.walsall.gov.uk/leisurehub/en",
        "site_id": 3,
    },
    "oak-park-active-living-centre": {
        "base_url": "https://wslc.walsall.gov.uk/leisurehub/en",
        "site_id": 2,
    },
    # Wiltshire Council
    "amesbury-sports-centre": {
        "base_url": "https://leisure.wiltshire.gov.uk/LhWeb/en",
        "site_id": 7,
    },
    "calne-community-campus": {
        "base_url": "https://leisure.wiltshire.gov.uk/LhWeb/en",
        "site_id": 11,
    },
    "castle-place-leisure-centre": {
        "base_url": "https://leisure.wiltshire.gov.uk/LhWeb/en",
        "site_id": 21,
    },
    "devizes-leisure-centre": {
        "base_url": "https://leisure.wiltshire.gov.uk/LhWeb/en",
        "site_id": 6,
    },
    "five-rivers-health-and-wellbeing-centre": {
        "base_url": "https://leisure.wiltshire.gov.uk/LhWeb/en",
        "site_id": 1,
    },
    "leighton-recreation-centre": {
        "base_url": "https://leisure.wiltshire.gov.uk/LhWeb/en",
        "site_id": 15,
    },
    "lime-kiln-leisure-centre": {
        "base_url": "https://leisure.wiltshire.gov.uk/LhWeb/en",
        "site_id": 16,
    },
    "marlborough-leisure-centre": {
        "base_url": "https://leisure.wiltshire.gov.uk/LhWeb/en",
        "site_id": 5,
    },
    "melksham-community-campus": {
        "base_url": "https://leisure.wiltshire.gov.uk/LhWeb/en",
        "site_id": 12,
    },
    "nadder-centre": {
        "base_url": "https://leisure.wiltshire.gov.uk/LhWeb/en",
        "site_id": 8,
    },
    "olympiad-leisure-centre": {
        "base_url": "https://leisure.wiltshire.gov.uk/LhWeb/en",
        "site_id": 17,
    },
    "springfield-community-campus": {
        "base_url": "https://leisure.wiltshire.gov.uk/LhWeb/en",
        "site_id": 9,
    },
    "the-activity-zone": {
        "base_url": "https://leisure.wiltshire.gov.uk/LhWeb/en",
        "site_id": 18,
    },
    "the-vale-community-campus": {
        "base_url": "https://leisure.wiltshire.gov.uk/LhWeb/en",
        "site_id": 3,
    },
    "tidworth-leisure-centre": {
        "base_url": "https://leisure.wiltshire.gov.uk/LhWeb/en",
        "site_id": 4,
    },
    "trowbridge-sports-centre": {
        "base_url": "https://leisure.wiltshire.gov.uk/LhWeb/en",
        "site_id": 19,
    },
    "warminster-sports-centre": {
        "base_url": "https://leisure.wiltshire.gov.uk/LhWeb/en",
        "site_id": 13,
    },
    # Wirral Council
    "bidston-sports-and-activity-centre": {
        "base_url": "https://wirral.xnlcloud.com/LhWeb/en",
        "site_id": 7,
    },
    "leasowe-leisure-centre": {
        "base_url": "https://wirral.xnlcloud.com/LhWeb/en",
        "site_id": 4,
    },
    "the-oval-leisure-centre": {
        "base_url": "https://wirral.xnlcloud.com/LhWeb/en",
        "site_id": 1,
    },
    "west-kirby-concourse-leisure-centre": {
        "base_url": "https://wirral.xnlcloud.com/LhWeb/en",
        "site_id": 5,
    },
    # York Sport, University of York
    "york-sport-centre": {
        "base_url": "https://user.york-sport.com/yorksporthub/en",
        "site_id": 2,
    },
}

# Exact court names (the row's DisplayName) per sport, read from each tenant's live
# timetable. Exact on purpose: the same timetable lists coaching, clubs and classes,
# and the descriptions of one sport often mention another. A sport that is not listed
# for a site is not crawled there, except badminton, which falls back to
# `is_badminton_activity`.
LEISURE_HUB_ACTIVITY_NAMES: Dict[str, Dict[str, List[str]]] = {
    "bluecoat-sports": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "the-john-warner-sports-centre": {
        "pickleball": ["Pickleball (55 minutes)"],
    },
    "the-laura-trott-leisure-centre": {
        "pickleball": ["Pickleball (55 minutes)"],
        "squash": ["Squash (40 minutes)"],
    },
    "allander-leisure-centre": {
        "pickleball": ["Pickleball"],
        "squash": ["Squash / Racketball"],
    },
    "kirkintilloch-leisure-centre": {
        "pickleball": ["Pickleball"],
    },
    "leisuredrome": {
        "pickleball": ["Pickleball"],
        "squash": ["Squash / Racketball"],
    },
    "alderley-park": {
        "badminton": ["Badminton (55m)"],
        "pickleball": ["Pickleball (55m)"],
    },
    "wilmslow-leisure-centre": {
        "badminton": ["Badminton (55m)"],
        "pickleball": ["Pickleball (55m)"],
        "squash": ["Squash (40m)"],
    },
    "carnegie-leisure-centre": {
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "cowdenbeath-leisure-centre": {
        "pickleball": ["Pickleball"],
    },
    "cupar-sports-centre": {
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "dalgety-bay-sports-centre": {
        "pickleball": ["Pickleball"],
    },
    "duloch-leisure-centre": {
        "pickleball": ["Pickleball"],
    },
    "kirkcaldy-leisure-centre": {
        "pickleball": ["Pickleball"],
    },
    "levenmouth-leisure-centre": {
        "pickleball": ["Pickleball"],
    },
    "michael-woods-sports-and-leisure-centre": {
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "waterstone-crook-sports-centre": {
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "withdean-sports-complex": {
        "squash": ["Squash"],
    },
    "nl-active-axholme-north": {
        "pickleball": ["Pickleball"],
    },
    "nl-active-epworth": {
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "nl-active-the-pods": {
        "pickleball": ["Pickleball"],
    },
    "thornaby-pavilion": {
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "armitage-sports-centre": {
        "squash": ["Squash"],
    },
    "heywood-sports-village": {
        "pickleball": ["Pickleball"],
    },
    "littleborough-sports-centre": {
        "pickleball": ["Pickleball"],
    },
    "middleton-arena": {
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "rochdale-leisure-centre": {
        "pickleball": ["Pickleball"],
    },
    "dukeries-leisure-centre": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
    },
    "newark-sports-and-fitness-centre": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "st-peters-leisure-centre": {
        "badminton": ["Badminton (55 Minutes)"],
        "pickleball": ["Pickleball (55 Minutes)"],
        "squash": ["Squash"],
    },
    "bradley-stoke-lifestyle-centre": {
        "badminton": ["Badminton"],
    },
    "kingswood-lifestyle-centre": {
        "badminton": ["Badminton"],
        "squash": ["Squash"],
    },
    "thornbury-lifestyle-centre": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "yate-lifestyle-centre": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "alsager-leisure-centre": {
        "badminton": ["Badminton (55m)"],
        "pickleball": ["Pickleball (55m)"],
        "squash": ["Squash (40m)"],
    },
    "congleton-leisure-centre": {
        "badminton": ["Badminton (55m)"],
        "pickleball": ["Pickleball (55m)"],
    },
    "crewe-lifestyle-centre": {
        "badminton": ["Badminton (55m)"],
        "pickleball": ["Pickleball (55m)"],
    },
    "holmes-chapel-leisure-centre": {
        "badminton": ["Badminton (55m)"],
        "pickleball": ["Pickleball (55m)"],
    },
    "knutsford-leisure-centre": {
        "badminton": ["Badminton (55m)"],
        "pickleball": ["Pickleball (55m)"],
    },
    "macclesfield-leisure-centre": {
        "badminton": ["Badminton (55m)"],
        "pickleball": ["Pickleball (55m)"],
        "squash": ["Squash (40m)"],
    },
    "poynton-leisure-centre": {
        "badminton": ["Badminton (55m)"],
        "pickleball": ["Pickleball (55m)"],
    },
    "sandbach-leisure-centre": {
        "badminton": ["Badminton (55m)"],
        "pickleball": ["Pickleball (55m)"],
    },
    "shavington-leisure-centre": {
        "badminton": ["Badminton (55m)"],
        "pickleball": ["Pickleball (55m)"],
    },
    "east-sands-leisure-centre": {
        "squash": ["Squash"],
    },
    "arun-leisure-centre": {
        "badminton": ["Badminton 30", "Badminton 60"],
        "squash": ["Squash"],
    },
    "littlehampton-wave": {
        "badminton": ["Badminton 30", "Badminton 60"],
    },
    "stour-centre-ashford": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "king-alfred-leisure-centre": {
        "badminton": ["Badminton"],
    },
    "moulsecoomb-community-leisure-centre": {
        "badminton": ["Badminton"],
    },
    "portslade-sports-centre": {
        "squash": ["Squash"],
    },
    "stanley-deason-leisure-centre": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "ash-manor": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
    },
    "guildford-spectrum": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash 30 Minutes", "Squash 60 Minutes"],
    },
    "de-stafford-sports-centre": {
        "badminton": ["Badminton 30 Mins"],
    },
    "clywedog-leisure-and-activity-centre": {
        "badminton": ["Badminton"],
    },
    "gwyn-evans-leisure-and-activity-centre": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball (50 mins)"],
    },
    "rhosnesni-leisure-and-activity-centre": {
        "badminton": ["Badminton"],
    },
    "ruabon-leisure-and-activity-centre": {
        "badminton": ["Badminton"],
    },
    "gateshead-leisure-centre": {
        "squash": ["Squash"],
    },
    "great-aycliffe-sports-complex": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash Courts"],
    },
    "ethos-imperial-college": {
        "badminton": ["Badminton - 55min"],
    },
    "leeds-beckett-headingley-campus": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "maidstone-ymca": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
    },
    "platt-lane-sports-complex": {
        "badminton": ["Badminton"],
    },
    "cookstown-leisure-centre": {
        "squash": ["Squash"],
    },
    "dungannon-leisure-centre": {
        "squash": ["Squash"],
    },
    "greenvale-leisure-centre": {
        "squash": ["Squash"],
    },
    "clay-cross-active": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
    },
    "dronfield-active": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "killamarsh-active": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "nl-active-ancholme": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "nl-active-baysgarth": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
    },
    "qmu-sports": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
    },
    "rgu-sport": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
    },
    "adrenaline-centre": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "sportbu-talbot-campus": {
        "badminton": ["Badminton Courts"],
    },
    "billingham-forum": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "teesside-university-sport": {
        "badminton": ["Badminton"],
        "squash": ["Squash"],
    },
    "leisure-at-cheltenham": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "tring-sports-centre": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
    },
    "ulster-university-sport-belfast": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
    },
    "ulster-university-sport-coleraine": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
    },
    "ulster-university-sport-jordanstown": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "university-of-exeter-sports-park": {
        "squash": ["Squash 40 mins", "Squash 80 mins"],
    },
    "st-lukes-sports-centre": {
        "badminton": ["Badminton 60 mins", "Badminton 90 mins"],
    },
    "gryphon-sport-centre": {
        "badminton": ["Badminton"],
        "squash": ["Squash"],
    },
    "the-edge-university-of-leeds": {
        "badminton": ["Badminton"],
        "squash": ["Squash"],
    },
    "university-of-manchester-resfit-squash-courts": {
        "squash": ["Squash"],
    },
    "bloxwich-active-living-centre": {
        "badminton": ["Badminton"],
    },
    "oak-park-active-living-centre": {
        "badminton": ["Badminton"],
        "squash": ["Squash"],
    },
    "amesbury-sports-centre": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "calne-community-campus": {
        "badminton": ["Badminton"],
    },
    "castle-place-leisure-centre": {
        "squash": ["Squash"],
    },
    "devizes-leisure-centre": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "five-rivers-health-and-wellbeing-centre": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "leighton-recreation-centre": {
        "badminton": ["Badminton"],
        "squash": ["Squash"],
    },
    "lime-kiln-leisure-centre": {
        "badminton": ["Badminton"],
        "squash": ["Squash"],
    },
    "marlborough-leisure-centre": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
    },
    "melksham-community-campus": {
        "badminton": ["Badminton"],
    },
    "nadder-centre": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
    },
    "olympiad-leisure-centre": {
        "badminton": ["Badminton"],
        "squash": ["Squash"],
    },
    "springfield-community-campus": {
        "badminton": ["Badminton"],
        "squash": ["Squash"],
    },
    "the-activity-zone": {
        "badminton": ["Badminton"],
        "squash": ["Squash"],
    },
    "the-vale-community-campus": {
        "badminton": ["Badminton"],
        "squash": ["Squash"],
    },
    "tidworth-leisure-centre": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "trowbridge-sports-centre": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
        "squash": ["Squash"],
    },
    "warminster-sports-centre": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
    },
    "bidston-sports-and-activity-centre": {
        "badminton": ["Badminton"],
    },
    "leasowe-leisure-centre": {
        "badminton": ["Badminton"],
        "squash": ["Squash"],
    },
    "the-oval-leisure-centre": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickle Ball Court Hire - Court 3 ONLY IF booking at The Oval"],
        "squash": ["Squash"],
    },
    "west-kirby-concourse-leisure-centre": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickle Ball Court Hire - Court 3 ONLY IF booking at The Oval"],
    },
    "york-sport-centre": {
        "badminton": ["Badminton (55 Mins)"],
        "pickleball": ["Pickleball (55 Mins)"],
        "squash": ["Squash (40 Mins)"],
    },
    "st-marys-calne-sports-club": {
        "badminton": ["Badminton"],
        "pickleball": ["Pickleball"],
    },
}
