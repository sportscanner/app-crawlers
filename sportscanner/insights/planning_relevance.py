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
    r"abutting|alongside|adjoining|outside|overhang\w*|rear of|front of|edge of)\s+"
    r"(?:\w+\s+){0,3}?"
)

_TREE_WORKS = re.compile(
    r"\bcrown (?:reduc|lift|thin|clean|rais|by)|\bpollard|\bprun(?:e|ing)\b|\bfell\b|"
    r"\bcoppic|\btree works?\b|\bworks? to (?:\d+ )?trees?\b|\bdead ?wood\b|"
    r"\b(?:reduce|cut|trim)\b[^.;]{0,40}\b(?:back|overhang|branch\w*|height|crown)|"
    r"\bfive day notice\b|\btpo\b"
)
# Unmistakable tree surgery, which often names buildings and roads as well.
_TREE_SURGERY = re.compile(
    r"^[tg]\.?\s?0*\d{1,3}\b|\btpo\b|\btrees? protected\b|\bepicormic\b|\bdbh\b|"
    r"\bcrown (?:reduc|lift|thin|clean|rais)|\b(?:remove|cut down|fell) to ground level\b|"
    r"\blateral (?:spread|growth|branch)|\bprevious (?:cut|reduction|pruning) points?\b"
)
_BUILDS = re.compile(
    r"\b(?:construction|erection|installation|provision|creation|formation|"
    r"change of use|conversion|resurfacing|redevelopment)\b"
)
_BUILDING_WORKS = re.compile(
    r"\b(?:construction|erection|installation|provision|creation|change of use|"
    r"conversion|resurfacing|refurbishment|redevelopment|demolition|floodlight\w*|"
    r"extensions?|alterations?|buildings?)\b"
)
# Wimbledon fortnight banners and shop displays.
_ADVERT = re.compile(
    r"\badvert\w*|\bbanners?\b|\btennis ball (?:arch|install)|\bmarquee\b"
)

_FOLLOW_UP = re.compile(
    r"\bdischarg\w+ (?:of |part of )?(?:planning )?conditions?\b|"
    r"\bpursuant (?:to|of)\b|\breserved matters\b|\bnon[\s-]*material\b|"
    # 73A applications are retrospective, so they are schemes of their own.
    r"\bminor[\s-]material\b|\bsection (?:73(?!\s?\(?a)|96)|\bs\.? ?(?:73(?!a)|96a?)\b|"
    r"\b(?:variation|removal|vary|varying) (?:(?:of|to|or removal of) )?(?:the )?"
    r"(?:planning )?conditions?\b|\brequired by (?:planning )?condition|"
    r"\bdetails (?:requir\w*|of condition|for condition)|"
    r"^(?:part(?:ial)? )?details?\b[^;]{0,140}?\bconditions?\b|"
    r"\bapproval of (?:details?|conditions?)\b|"
    r"\b(?:confirmation of )?implementation of (?:planning )?permission\b|"
    r"\bamendments? to planning permission\b|\bcondition \d+[a-z]?\)?:|"
    r"\bconditions?\(s\)"
)
_DATE = re.compile(r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b")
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
    if _TREE_SURGERY.search(text) and not _BUILDS.search(text):
        return False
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
    if _ADVERT.search(text) and topic in _LANDMARK_TOPICS:
        if not re.search(rf"\b{sport}\s+courts?\b", text):
            return False
    return not (_TREE_WORKS.search(text) and not _BUILDING_WORKS.search(text))


def is_follow_up(description: Optional[str]) -> bool:
    """A condition, detail or amendment of a permission that already exists."""
    return bool(_FOLLOW_UP.search(_normal(description)))


def parent_reference(description: Optional[str]) -> Optional[str]:
    """The original permission a follow-up quotes, or None."""
    if not is_follow_up(description):
        return None
    match = _REFERENCE.search(_DATE.sub(" ", (description or "").upper()))
    return match.group(0) if match else None
