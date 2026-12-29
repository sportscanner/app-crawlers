import importlib.util
from pathlib import Path

from sportscanner.disabled_venues import DISABLED_VENUES

_spec = importlib.util.spec_from_file_location(
    "sync_venues", Path(__file__).parents[1] / "scripts" / "sync_venues.py"
)
sync_venues = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sync_venues)


def test_switched_off_venues_keep_their_entry_but_not_their_row():
    listed, active = sync_venues.wanted_rows(), sync_venues.active_rows()
    # A mistyped key would switch nothing off.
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
