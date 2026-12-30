"""Venues listed before their first court can be booked.

They stay on the site with an "Opening soon" label, so the name itself never has to say
it. Give the opening date when the venue has announced one: the label goes away by itself
on that day. Delete the line of a venue without a date once it takes bookings.

Checked on 30 December 2026: none of these had a bookable time in the next seven days.
"""

from datetime import date
from typing import Dict, Optional

from sportscanner.alerts.models import now_london

OPENING_SOON: Dict[str, Optional[date]] = {
    "7abd0fb1": None,  # Prees Cricket and Recreation Club
    "9c0510cd": None,  # Flint Padel
    "b6eba5f9": None,  # Glass Padel Club Bredbury
    "d931ec6c": None,  # IU Padel Club
    "3235ab1b": None,  # Machynys - Padel Wizard
    "edab3134": None,  # Olibee Corfe Hills
    "032d5f4f": None,  # Padel4Pawb at Briton Ferry Steel CC
    "50310ec7": None,  # PlayFootball Preston
    "1c5c1e87": None,  # Think Padel
    "379c4772": None,  # Without A Padel
    "3f1ba83f": None,  # Panoramic Padel
    "2209d36f": None,  # Power Leeds West: "January 2027"
    "b60ccde3": date(2026, 12, 31),  # Love Padel Club Sawley Nottingham
}


def opening_soon(composite_key: str) -> bool:
    if composite_key not in OPENING_SOON:
        return False
    opens = OPENING_SOON[composite_key]
    return opens is None or now_london().date() < opens
