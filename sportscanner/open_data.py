"""Who to credit for slots that come from an operator's open data feed.

The feeds (OpenActive) are licensed CC BY 4.0: wherever the data is shown, name the
publisher, link its dataset page and the licence, and say the data was changed. We
change it: missing prices are estimated and Southwark's badminton is read from prices.
"""

import re
from typing import Optional

LICENCE = "CC BY 4.0"
LICENCE_URL = "https://creativecommons.org/licenses/by/4.0/"
CHANGES = "Adapted by Sportscanner: some prices and availability are worked out."

# By the venue's organisation website.
_PUBLISHERS = {
    "https://www.everyoneactive.com": ("Everyone Active", "https://data.everyoneactive.com/OpenActive/"),
    "https://be-well.org.uk": ("Tower Hamlets Council", "https://towerhamletscouncil.gs-signature.cloud/OpenActive/"),
    "https://southwarkleisure.co.uk": ("Southwark Council", "https://southwarkcouncil-oa.leisurecloud.net/OpenActive/"),
}
_BOOKTEQ = re.compile(r"https://([a-z0-9-]+)\.bookteq\.com")


def credit(organisation: Optional[str], website: Optional[str]) -> Optional[dict]:
    """The credit to show with a venue's times, or None when they are not open data."""
    site = (website or "").rstrip("/")
    if site in _PUBLISHERS:
        name, url = _PUBLISHERS[site]
    elif organisation and (match := _BOOKTEQ.fullmatch(site)):
        name, url = organisation, f"https://{match[1]}.bookteq.com/api/open-active/"
    else:
        return None
    return {"name": name, "url": url, "licence": LICENCE, "licence_url": LICENCE_URL, "changes": CHANGES}
