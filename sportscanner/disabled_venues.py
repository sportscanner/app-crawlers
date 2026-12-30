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
    "13ba0211": "The Angmering School: its booking page only offers football",
    "c2528689": "Christ's College Finchley: the same school as c5f549be, which now gets its sessions",
    # Moved: listed again where it takes bookings now.
    "90fd3402": "Acorn Padel Club: books on Playtomic now (f0b80006)",
    "47e79bf2": "PDL Padel United - North London - Bushey: books on Playtomic now (ac2f810e)",
    "f0c8b359": "House of Racquet: books on Playtomic now (d4b810ff)",
    "848b6719": "Padel People - Wimbledon: Hybrid Fitness runs the court now (dececbae)",
    "28dfea35": "Brentwood Padel Club: books on its own Matchpoint site now (73dfdf22)",
    # Open, but books somewhere we cannot read.
    "af174ad6": "Zing Padel - Hemel Hempstead: books in its own app",
    "e67ba7c7": "Padel Sheds Chester: books in its own app, play.padelsheds.com",
    "9c5661e7": "CourtFit Padel Cobham: books on Rebound; courts being rebuilt until about 15 January 2027",
    "a2ebb49b": "PadelStars - Bracknell: books in its own app",
    "dcadfda2": "South Croydon Sports Club: its own booking site has no crawler yet",
    # Closed.
    "9404418d": "Hastings Padel - Freedom Leisure: pop-up courts, gone since 1 December 2026",
    "68a7558f": "S3 Padel Wembley: operator in administration since November 2026",
    "7c105807": "S3 Padel Brent Cross: operator in administration since November 2026",
    "984474b7": "S3 Padel Finchley Road: operator in administration since November 2026",
    "ab551e86": "Boxx Padel: a league that plays at Rocket Padel Ilford, with no courts of its own",
    # Closed for now. Bring these back when they reopen.
    "9c4f41a4": "Padel & Co: new roof and courts, no reopening date",
    "5b61f84d": "South Moorlands Leisure Centre: rebuilt as MyActive Cheadle until about September 2027",
    "40065e5b": "Kings Hall Leisure Centre: closed for redevelopment until early 2029",
    "3365821b": "Bedworth Physical Activity Hub: does not sell badminton, the only sport we list it for",
}

# Sports taken off a venue that stays. `sync_venues.py` never removes a sport just because
# venues.json lacks it, so say so here, and take it out of venues.json too.
REMOVED_SPORTS: Dict[str, Dict[str, str]] = {
    "f617ad61": {"badminton": "Loreto College: not on its booking page"},
    "1aa36c73": {"squash": "Westway Sports & Fitness Centre: the courts are at Westway Portobello Fitness Club"},
}
