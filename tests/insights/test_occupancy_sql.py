"""Occupancy from slot_history, against a real Postgres.

Set INSIGHTS_TEST_DB to a throwaway local database: the table is dropped and
recreated. Skipped otherwise, so the unit run never touches a database.
"""

import os
import re
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine, text

URL = os.getenv("INSIGHTS_TEST_DB")
pytestmark = pytest.mark.skipif(not URL, reason="INSIGHTS_TEST_DB not set")
if URL and not re.search(r"@(127\.0\.0\.1|localhost)[:/]", URL):
    raise RuntimeError("INSIGHTS_TEST_DB must be a local throwaway database")

from sportscanner.insights import service  # noqa: E402
from sportscanner.storage.postgres import database as db  # noqa: E402
from sportscanner.storage.postgres.tables import SlotHistory  # noqa: E402

NOW = datetime(2027, 3, 10, 12)
DAY = datetime(2027, 3, 9)
READ = timedelta(minutes=10)  # last reading, this long before the start
GONE = timedelta(hours=20)  # booked, and dropped from the listing, the day before


@pytest.fixture
def slot(monkeypatch):
    engine = create_engine(URL)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS public.slot_history"))
    SlotHistory.__table__.create(engine)
    monkeypatch.setattr(db, "engine", engine)

    def add(hour, spaces, seen=READ, minutes=60, day=DAY, key="club", courts=4):
        start = day + timedelta(hours=hour)
        end = start + timedelta(minutes=minutes)
        with engine.begin() as conn:
            conn.execute(
                SlotHistory.__table__.insert(),
                dict(
                    sport="padel", composite_key=key, date=start.date(),
                    starting_time=start.time(), ending_time=end.time(),
                    starts_at=start, duration_min=minutes, price="£40.00", price_gbp=40,
                    first_spaces=courts, last_spaces=spaces, max_spaces=courts,
                    spaces_unit="court", first_seen=start - timedelta(days=5),
                    last_seen=start - seen, observations=9, reopened=0,
                    last_available_at=start - seen - (timedelta(minutes=30) if not spaces else timedelta()),
                ),
            )

    yield add
    engine.dispose()


def free_by_hour():
    buckets, _ = service._load_buckets("padel", NOW)
    return {(b.day.day, b.hour): b.free for b in buckets}


def test_a_slot_that_left_the_listing_when_booked_counts_as_sold(slot):
    slot(17, 4)
    slot(18, 0, seen=GONE)
    slot(19, 2)
    assert free_by_hour() == {(9, 17): 4, (9, 18): 0, (9, 19): 2}


def test_a_fully_booked_day_is_judged_by_the_venues_other_days(slot):
    slot(18, 4, day=DAY - timedelta(days=1))
    slot(18, 0, seen=GONE)
    assert free_by_hour() == {(8, 18): 4, (9, 18): 0}


def test_a_venue_read_now_and_then_is_left_out_rather_than_read_as_empty(slot):
    # Two of three open slots were last seen the day before, so sold-out slots
    # cannot be told from slots nobody looked at.
    slot(16, 4)
    slot(17, 4, seen=GONE)
    slot(18, 4, seen=GONE)
    slot(19, 0, seen=GONE)
    assert free_by_hour() == {}


def test_a_platform_that_keeps_listing_sold_slots_needs_no_full_coverage(slot):
    slot(16, 4)
    slot(17, 0)
    slot(18, 4, seen=GONE)
    slot(19, 0, seen=GONE)
    assert free_by_hour() == {(9, 16): 4, (9, 17): 0}


def test_a_court_is_free_if_any_length_of_booking_fits(slot):
    slot(18, 3, minutes=60)
    slot(18, 1, minutes=90)
    slot(18, 0, minutes=120, seen=GONE)
    assert free_by_hour() == {(9, 18): 3}


def test_a_half_past_booking_does_not_fill_the_half_hour_before_it(slot):
    # Three courts are booked from 18:30. They cannot be sold from 18:00, but
    # are still on sale from 17:30, so 18:00 to 18:30 is empty.
    slot(17.5, 4)
    slot(18, 1)
    slot(18.5, 1)
    assert free_by_hour()[(9, 18)] == (4 + 1) / 2


def test_upcoming_sold_out_slots_count_as_booked(slot):
    today = datetime(2027, 3, 10)
    # Read at 11:50; the 19:00 slot was booked and dropped last night.
    slot(18, 4, day=today, seen=timedelta(hours=6, minutes=10))
    slot(20, 4, day=today, seen=timedelta(hours=8, minutes=10))
    slot(19, 0, day=today, seen=GONE)
    assert free_by_hour() == {(10, 18): 4, (10, 19): 0, (10, 20): 4}


def test_a_venue_reads_the_same_alone_as_with_every_other(slot):
    for key in ("club", "other"):
        for hour in (9, 10, 18):
            slot(hour, 1 if key == "club" else 3, key=key)
    everyone, _ = service._load_buckets("padel", NOW)
    alone, courts = service._load_buckets("padel", NOW, ["club"])
    assert alone and set(courts) == {"club"}
    order = lambda bucket: bucket.hour  # noqa: E731
    assert sorted(alone, key=order) == sorted(
        (b for b in everyone if b.composite_key == "club"), key=order
    )
    assert service._load_buckets("padel", NOW, []) == ([], {})
