"""Venues switched off without deleting their code or their entry in venues.json.

Everything (crawlers, API, reports) reads venues from the `sportsvenue` table, so a
venue here is simply kept out of it. To switch one off, add its composite key and why,
then run `python scripts/sync_venues.py --apply`. To bring it back, delete the line and
run the same command: the venue returns and the next crawl fills in its times.

A venue only its members can book is not switched off: see members_only.py.
"""

from typing import Dict

DISABLED_VENUES: Dict[str, str] = {
    # "composite_key": "Venue name: why it is off",
}
