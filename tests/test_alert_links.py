"""Links in alert emails and notifications open on the alert's own place and day."""
from datetime import date, time
from urllib.parse import parse_qs, urlparse

from sportscanner.alerts.emails import courts_email, results_url

DAY = date(2026, 12, 30)


def test_area_alert_keeps_its_place():
    url = urlparse(results_url("tennis", "Hackney", "E8 1AA", None, DAY))
    assert url.path == "/search/tennis"
    assert parse_qs(url.query) == {"postcode": ["E8 1AA"], "label": ["Hackney"], "date": ["2026-12-30"]}


def test_one_venue_alert_opens_the_venue():
    url = urlparse(results_url("padel", "The Club", None, ["53f830c4"], DAY))
    assert url.path == "/venue/53f830c4"
    assert parse_qs(url.query) == {"sport": ["padel"], "date": ["2026-12-30"]}


def test_several_venues_without_a_place_still_open_the_sport():
    assert urlparse(results_url("padel", "3 venues", None, ["a", "b", "c"], DAY)).path == "/search/padel"


def test_several_venues_are_not_a_place_name():
    url = urlparse(results_url("padel", "3 venues", "E8 1AA", ["a", "b", "c"], DAY))
    assert parse_qs(url.query)["label"] == ["E8 1AA"]


def test_email_uses_the_link_for_the_rest():
    court = {"delivery_id": "d1", "venue": "Hall", "date": DAY, "start": time(18), "end": time(19), "price": None, "distance": None}
    link = results_url("tennis", "Hackney", "E8 1AA", None, DAY)
    email = courts_email("a1", "Hackney", "tennis", [court], True, 4, link)
    assert link in email.text
    assert link.replace("&", "&amp;") in email.html
