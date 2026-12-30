"""Venues whose times are public but whose courts are not.

Their booking site shows the timetable to everyone and lets only members, students or
residents book. They stay in search so members can find them, with a "Members only"
label and the sentence below. Nobody else is sent there: area alerts, the weekly plan
and "closest court" suggestions leave them out unless the person chose the venue.

Each was checked on the venue's own website on 30 December 2026. A free account or a
dearer non-member price does not count as members only.
"""

from typing import Dict, List, Optional

MEMBERS_ONLY: Dict[str, str] = {
    # Ethos, Imperial College
    "35787392": "Students £9 a court, staff £9 to £10. Anyone else needs an external membership first.",
    # University of Manchester Resfit Squash Courts
    "1abfd352": "For people living in the university's halls, with a ResFit membership.",
    # JAGS Sports Club
    "91e724ae": "Only club members and their guests can play here.",
    # The Frank Lee Centre
    "6b12abc1": "A member must book the court. Members can bring guests.",
    # Teesside University Sport
    "94072f21": "For the university's students and staff.",
    # Queen's University Belfast - Queen's PEC
    "d02f3e7d": "Only Queen's Sport members can book courts.",
    # Coventry University Sports Centre
    "7716ded8": "You need a 12-month membership before you can book the sports hall.",
    # Wills Hall
    "5d3a554b": "For University of Bristol students.",
    # Badock Hall
    "f8a18966": "For University of Bristol students.",
    # Kensington Tennis Club - King's Road
    "19511ce6": "Only members of Kensington Tennis Club can book.",
    # Kensington Tennis Club - Holland Park Villas
    "02408db3": "Only members of Kensington Tennis Club can book.",
    # Putney Lawn Tennis Club
    "d27382d3": "Only club members can book courts.",
    # Cumberland Lawn Tennis Club
    "15a68b6a": "For the club's tennis and squash members.",
    # Windsor Lawn Tennis Club Belfast
    "fa667337": "Only club members can book the padel court.",
    # Padel at Hale Country Club
    "cd12c210": "Only members can book. They can bring guests.",
    # JCB Golf & Country Club
    "54e9dfe0": "For padel members. Membership is by application.",
    # Woodford Wells Club: Playtomic says "(Members Only)"
    "9ad7a41b": "Only club members can book the padel courts.",
    # The Warwickshire
    "ec935a90": "For Signature members and their guests.",
}


def members_only(composite_key: str) -> Optional[str]:
    """Who can book, for a venue the public cannot. None for every other venue."""
    return MEMBERS_ONLY.get(composite_key)


def members_only_keys() -> List[str]:
    """For SQL: `NOT composite_key = ANY(:members_only)`."""
    return list(MEMBERS_ONLY)
