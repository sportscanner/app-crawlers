import importlib.util
from pathlib import Path

from sportscanner.agents.a2a.tools import compact_search_results
from sportscanner.disabled_venues import DISABLED_VENUES, REMOVED_SPORTS
from sportscanner.members_only import MEMBERS_ONLY, members_only

_spec = importlib.util.spec_from_file_location(
    "sync_venues", Path(__file__).parents[1] / "scripts" / "sync_venues.py"
)
sync_venues = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sync_venues)


def test_switched_off_venues_keep_their_entry_but_not_their_row():
    listed, active = sync_venues.wanted_rows(), sync_venues.active_rows()
    # A mistyped key would do nothing.
    assert set(MEMBERS_ONLY) <= set(active)
    assert set(DISABLED_VENUES) <= set(listed)
    assert not set(DISABLED_VENUES) & set(active)
    assert len(active) == len(listed) - len(DISABLED_VENUES)


def test_each_one_says_which_venue_it_is():
    listed = sync_venues.wanted_rows()
    for key, why in DISABLED_VENUES.items():
        assert why.startswith(listed[key]["venue_name"]), key


def test_no_venue_name_has_leftover_code_in_it():
    for row in sync_venues.wanted_rows().values():
        text = f"{row['venue_name']} {row['address']}"
        assert "\\u" not in text and "&amp;" not in text, text


def test_members_only_venues_are_labelled():
    note = members_only("91e724ae")
    assert note and members_only("00000000") is None
    venues = compact_search_results([{"venue": "A", "members_only": note}, {"venue": "B", "members_only": None}])["venues"]
    assert venues[0]["members_only"] == note and "members_only" not in venues[1]


def test_removed_sports_are_gone_from_venues_json():
    """Otherwise the sync would take the sport off and put it back on every run."""
    active = sync_venues.active_rows()
    for key, sports in REMOVED_SPORTS.items():
        assert set(sports) <= set(sync_venues.SLOT_TABLES), key
        assert not set(sports) & set(active[key]["sports"]), key
        assert all(why.startswith(active[key]["venue_name"]) for why in sports.values()), key
