"""Who to credit for slots that come from an operator's open data feed.

The feeds (OpenActive) are licensed CC BY 4.0: wherever the data is shown, name the
publisher, link its dataset page and the licence, and say the data was changed. We
change it: missing prices are estimated and some operators' free courts are read from
prices.
"""

import re
from typing import Optional

from sportscanner.crawlers.parsers.legend.venues import LEGEND_PUBLISHERS

LICENCE = "CC BY 4.0"
LICENCE_URL = "https://creativecommons.org/licenses/by/4.0/"
CHANGES = "Adapted by Sportscanner: some prices and availability are worked out."

# By the venue's organisation website.
_PUBLISHERS = {
    "https://www.everyoneactive.com": ("Everyone Active", "https://data.everyoneactive.com/OpenActive/"),
    "https://be-well.org.uk": ("Tower Hamlets Council", "https://towerhamletscouncil.gs-signature.cloud/OpenActive/"),
    "https://southwarkleisure.co.uk": ("Southwark Council", "https://southwarkcouncil-oa.leisurecloud.net/OpenActive/"),
    "https://www.lamptonleisure.co.uk": ("Lampton Leisure", "https://lamptonleisure.gs-signature.cloud/OpenActive/"),
    "https://www.placesleisure.org": ("Places Leisure", "https://placesleisure.gs-signature.cloud/OpenActive/"),
    "https://tennistowerhamlets.com": ("Courtside Hubs CIC", "https://api.premiertennis.co.uk/openactive"),
    "https://courtside.uk": ("Courtside Hubs CIC", "https://api.premiertennis.co.uk/openactive"),
}
# Gladstone Go venues share one website; the start of the slug is the operator. A whole slug
# is for an operator with only some venues read from its feed.
_GLADSTONE = "https://www.gladstonego.cloud"
_GLADSTONE_PUBLISHERS = {
    "activeleeds": ("Active Leeds", "https://activeleeds-oa.leisurecloud.net/OpenActive/"),
    "bewellwigan": ("Wigan Leisure and Culture Trust", "https://bewellwigan.gs-signature.cloud/OpenActive/"),
    "chelmsfordcitysports": ("Chelmsford City Sports", "https://chelmsfordcitysports.gs-signature.cloud/OpenActive/"),
    "ocll": ("Oldham Community Leisure", "https://ocll.gs-signature.cloud/OpenActive/"),
    "traffordleisure": ("Trafford Community Leisure Trust", "https://traffordleisure.leisurecloud.net/OpenActive/"),
    "bccleisure": ("Birmingham City Council", "https://bccleisure.gs-signature.cloud/OpenActive/"),
    "wvactive": ("WV Active", "https://wvactive.leisurecloud.net/OpenActive/"),
    "leisureworldmembership": ("Colchester Leisure World", "https://leisureworldmembership.leisurecloud.net/OpenActive/"),
    "conwy": ("Conwy County Borough Council", "https://conwy.gs-signature.cloud/OpenActive/"),
    "pembrokeshire": ("Pembrokeshire County Council", "https://pembrokeshire.gs-signature.cloud/OpenActive/"),
    "tma": ("Tonbridge and Malling Leisure Trust", "https://tma.gs-signature.cloud/OpenActive/"),
    "yourleisure": ("Your Leisure", "https://yourleisure.gs-signature.cloud/OpenActive/"),
    "plymouthcouncil": ("Plymouth Active", "https://plymouthcouncil.gs-signature.cloud/OpenActive/"),
    "westwight": ("West Wight Sports and Community Centre", "https://westwight.gs-signature.cloud/OpenActive/"),
    "the-triangle-leisure-centre-places-leisure": ("Places Leisure", "https://placesleisure.gs-signature.cloud/OpenActive/"),
    "oneleisure-outdoor": ("Huntingdonshire District Council", "https://oneleisure.gs-signature.cloud/OpenActive/"),
}
_BOOKTEQ = re.compile(r"https://([a-z0-9-]+)\.bookteq\.com")


def credit(
    organisation: Optional[str], website: Optional[str], slug: Optional[str] = None
) -> Optional[dict]:
    """The credit to show with a venue's times, or None when they are not open data."""
    site = (website or "").rstrip("/")
    if site in _PUBLISHERS:
        name, url = _PUBLISHERS[site]
    elif site == _GLADSTONE and (
        found := _GLADSTONE_PUBLISHERS.get(slug or "")
        or _GLADSTONE_PUBLISHERS.get((slug or "").split("-")[0])
    ):
        name, url = found
    elif site in LEGEND_PUBLISHERS:
        name, url = LEGEND_PUBLISHERS[site]
    elif organisation and (match := _BOOKTEQ.fullmatch(site)):
        name, url = organisation, f"https://{match[1]}.bookteq.com/api/open-active/"
    else:
        return None
    return {"name": name, "url": url, "licence": LICENCE, "licence_url": LICENCE_URL, "changes": CHANGES}
