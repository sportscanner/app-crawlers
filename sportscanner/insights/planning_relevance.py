"""Which planning register entries are really about a sport.

PlanIt is searched by keyword, so an entry comes back whenever the sport's name
appears anywhere in its description: pruning a birch that overhangs a tennis
court, works on "Badminton Close", or the twentieth condition discharged on one
approved scheme. These rules drop the first two and flag the third.

They only drop an entry when every mention of the sport is explained by one of
the patterns below, so a doubtful entry is kept.
"""

import re
from typing import Optional

_SPORT_WORDS = {
    "padel": r"(?:padel|paddle)",
    "pickleball": r"pickle[\s-]?ball",
    "tennis": r"tennis",
    "badminton": r"badminton",
    "squash": r"squash(?!ed\b)",
}

# Other sports whose names contain "tennis"; padel has a topic of its own.
_OTHER_TENNIS = re.compile(r"\b(?:padel|paddle|table|platform)[\s-]+tennis\b")

# "Badminton Close", "Tennis Court Lane".
_PLACE_SUFFIX = r"(?:close|house|road|lane|avenue|street|mews|terrace|cottage|lodge)\b"

# The court is only a landmark: "adjacent to the tennis court". Padel and
# pickleball courts are new enough that work beside one is work at the club.
_LANDMARK_TOPICS = {"tennis", "squash", "badminton"}
_LANDMARK = (
    r"\b(?:adjacent(?: to)?|next to|border\w*|overlook\w*|opposite|behind|beside|"
    r"abutting|alongside|adjoining|overhang\w*|rear of|front of|edge of)\s+"
    r"(?:\w+\s+){0,3}?"
)

_TREE_WORKS = re.compile(
    r"\bcrown (?:reduc|lift|thin|clean|rais|by)|\bpollard|\bprun(?:e|ing)\b|\bfell\b|"
    r"\bcoppic|\btree works?\b|\bworks? to (?:\d+ )?trees?\b|\bdead ?wood\b|"
    r"\b(?:reduce|cut|trim)\b[^.;]{0,40}\b(?:back|overhang|branch\w*|height|crown)|"
    r"\bfive day notice\b|\btpo\b"
)
# A tree survey list: "T1 Weeping willow - remove...".
_TREE_LIST = re.compile(r"^[tg]\.?\s?0*\d{1,3}\b")
_BUILDING_WORKS = re.compile(
    r"\b(?:construction|erection|installation|provision|creation|change of use|"
    r"conversion|resurfacing|refurbishment|redevelopment|demolition|floodlight\w*|"
    r"extensions?|alterations?|buildings?)\b"
)

_FOLLOW_UP = re.compile(
    r"\bdischarg\w+ (?:of |part of )?(?:planning )?conditions?\b|"
    r"\bpursuant (?:to|of)\b|\breserved matters\b|\bnon[\s-]*material\b|"
    r"\bminor[\s-]material\b|\bsection (?:73|96)|\bs\.? ?(?:73|96)a?\b|"
    r"\b(?:variation|removal|vary|varying) (?:of |or removal of )?(?:the )?conditions?\b|"
    r"\bdetails (?:required|of condition|in respect of condition|for condition)|"
    r"\bapproval of (?:details?|conditions?)\b|\bconfirmation of implementation\b|"
    r"\bamendments? to planning permission\b|\bcondition \d+[a-z]?\)?:"
)
# The permission a follow-up quotes: "24/03470/FUL", "2026/0201/P", "18/P3354".
_REFERENCE = re.compile(
    r"\b(?:[A-Z]{1,5}/)?(?:19|20)?\d{2}/[A-Z]{0,2}\d{3,6}(?:/[A-Z][A-Z0-9]*)*\b|"
    r"\b[A-Z]{1,3}/(?:19|20)\d{2}/\d{3,6}\b|\b\d{2}/[A-Z]{2}/\d{3,6}\b|"
    r"\b\d{6}[A-Z]{2,5}\b"
)


def _normal(description: Optional[str]) -> str:
    return " ".join((description or "").lower().split())


def is_about_sport(description: Optional[str], topic: str) -> bool:
    """False when the sport is only named in passing."""
    text = _normal(description)
    sport = _SPORT_WORDS.get(topic, re.escape(topic))
    if not re.search(rf"\b{sport}", text):
        # Snapshots cut long descriptions short, so the mention PlanIt matched
        # can be past the end. Nothing here says it is unrelated.
        return "squashed" not in text
    if topic == "tennis":
        text = _OTHER_TENNIS.sub(" ", text)
    text = re.sub(rf"\b{sport}(?:\s+courts?)?\s+{_PLACE_SUFFIX}", " ", text)
    if topic in _LANDMARK_TOPICS:
        text = re.sub(rf"{_LANDMARK}{sport}\b", " ", text)
    if not re.search(rf"\b{sport}", text):
        return False
    if _TREE_LIST.search(text):
        return False
    return not (_TREE_WORKS.search(text) and not _BUILDING_WORKS.search(text))


def is_follow_up(description: Optional[str]) -> bool:
    """A condition, detail or amendment of a permission that already exists."""
    return bool(_FOLLOW_UP.search(_normal(description)))


def parent_reference(description: Optional[str]) -> Optional[str]:
    """The original permission a follow-up quotes, or None."""
    if not is_follow_up(description):
        return None
    match = _REFERENCE.search((description or "").upper())
    return match.group(0) if match else None
