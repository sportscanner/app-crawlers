"""Venues switched off without deleting their code or their entry in venues.json.

Everything (crawlers, API, reports) reads venues from the `sportsvenue` table, so a
venue here is simply kept out of it. To switch one off, add its composite key and why,
then run `python scripts/sync_venues.py --apply`. To bring it back, delete the line and
run the same command: the venue returns and the next crawl fills in its times.
"""

from typing import Dict

DISABLED_VENUES: Dict[str, str] = {
    # Outsiders need a monthly membership (£75) before they can book a court.
    "35787392": "Ethos, Imperial College: members only",
    # For people living in the university's halls, on a ResFit membership.
    "1abfd352": "University of Manchester Resfit Squash Courts: residents only",
}
