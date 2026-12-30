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
    "655ff7cd": "The Padel Studio: the club takes bookings on Playtomic (64718557); its Padel Mates page has no price list",
    "155d8d9b": "Bletchley Leisure Centre: InspireAll handed it to Serco (9cec37ed) in November 2024",
    "b9fe275c": "Knights Sports Centre: InspireAll's old entry for Knights Templar (71a660fb), which Everyone Active now runs",
    "e8a78589": "Barn Elms Sports Trust: its padel court is booked on Playtomic (378ae55a), ClubSpark lists no times",
    "733927fd": "PadelGrid: runs tournaments at other clubs and has no courts of its own",
    "69785f88": "East Finchley - Bishop Douglass: the same school as 8f50ab26, which now gets its sessions",
    "c2528689": "Christ's College Finchley: the same school as c5f549be, which now gets its sessions",
}
