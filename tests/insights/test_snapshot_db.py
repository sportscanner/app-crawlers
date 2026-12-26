"""Opt-in SQL integration tests. All fixture writes are rolled back."""

import os
import uuid
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

pytestmark = pytest.mark.skipif(os.getenv("RUN_INSIGHTS_DB_TESTS") != "1", reason="Set RUN_INSIGHTS_DB_TESTS=1 for the development database")


@pytest.mark.parametrize("sport", ["badminton", "squash", "pickleball", "padel", "tennis"])
def test_daily_snapshots_preserve_genuine_quotes_and_reject_stale_or_estimated_rows(monkeypatch, sport):
    from sqlalchemy import text
    from sqlmodel import Session
    from sportscanner.storage.postgres import database as db
    from sportscanner.storage.postgres import tables

    if os.getenv("ENV") == "prod":
        pytest.fail("These tests must run against the development database")
    db.ensure_slot_history_table(db.engine)
    connection = db.engine.connect()
    outer = connection.begin()
    monkeypatch.setattr(db, "Session", lambda _: Session(bind=connection, join_transaction_mode="create_savepoint"))
    monkeypatch.setattr(db, "engine", connection)
    # Already ensured above; the patched engine is a Connection, which has no connect().
    monkeypatch.setattr(db, "ensure_slot_history_table", lambda _engine: None)
    try:
        venue = connection.execute(text("SELECT composite_key FROM public.sportsvenue LIMIT 1")).scalar_one()
        refreshed = datetime.now(ZoneInfo("Europe/London")).replace(tzinfo=None) + timedelta(seconds=5)
        tomorrow = refreshed.date() + timedelta(days=1)
        uid = "insights-test-" + uuid.uuid4().hex
        connection.execute(text(f"""
            INSERT INTO public.{sport}
                (uid, category, starting_time, ending_time, date, price, spaces, last_refreshed, composite_key, starts_at)
            VALUES (:uid, :sport, '04:17', '04:57', :day, '12', 2, :refreshed, :venue, :starts_at)
        """), dict(uid=uid, sport=sport, day=tomorrow, refreshed=refreshed, venue=venue, starts_at=datetime.combine(tomorrow, time(4, 17))))
        model = getattr(tables, sport.title() + "MasterTable")
        db.snapshot_slot_history(model, refreshed)
        def prices():
            return connection.execute(text("""
                SELECT price_per_hour FROM public.daily_price_snapshot
                WHERE sport=:sport AND composite_key=:venue AND observed_on=:day AND starting_time='04:17' AND duration_min=40
            """), dict(sport=sport, venue=venue, day=refreshed.date())).scalar_one()
        assert prices() == 18
        connection.execute(text(f"UPDATE public.{sport} SET price='16' WHERE uid=:uid"), dict(uid=uid))
        db.snapshot_slot_history(model, refreshed)
        assert prices() == 24
        connection.execute(text(f"UPDATE public.{sport} SET price='~50' WHERE uid=:uid"), dict(uid=uid))
        db.snapshot_slot_history(model, refreshed)
        assert prices() == 24
        connection.execute(text(f"UPDATE public.{sport} SET price='99', last_refreshed=:old WHERE uid=:uid"), dict(uid=uid, old=refreshed-timedelta(days=1)))
        db.snapshot_slot_history(model, refreshed)
        assert prices() == 24
        # London observation days are unique: repeated crawls update one sample.
        assert connection.execute(text("""
            SELECT COUNT(*) FROM public.daily_price_snapshot WHERE sport=:sport AND composite_key=:venue
              AND observed_on=:day AND starting_time='04:17' AND duration_min=40
        """), dict(sport=sport, venue=venue, day=refreshed.date())).scalar_one() == 1
    finally:
        outer.rollback()
        connection.close()


def test_postgres_history_join_excludes_new_venues_and_weights_venues_equally(monkeypatch):
    from sqlalchemy import text
    from sportscanner.insights import service
    from sportscanner.storage.postgres import database as db
    from sportscanner.api.routers.insights.schemas import HistoricalReport

    if os.getenv("ENV") == "prod":
        pytest.fail("Development database only")
    db.ensure_slot_history_table(db.engine)
    token = uuid.uuid4().hex[:5]
    keys = [f"qa{token}{letter}" for letter in "abc"]
    today = datetime.now(ZoneInfo("Europe/London")).date()
    with db.engine.connect() as connection:
        outer = connection.begin()
        try:
            for venue, hour, old, latest in [(keys[0], 8, 10, 20)] + [(keys[1], h, 20, 20) for h in range(8, 20)]:
                for day, price in [(today - timedelta(days=2), old), (today, latest)]:
                    connection.execute(text("""
                        INSERT INTO public.daily_price_snapshot
                        (sport,composite_key,observed_on,dow,starting_time,duration_min,price_per_hour,observed_at,days_ahead)
                        VALUES ('padel',:venue,:day,1,:hour,60,:price,:seen,1)
                    """), dict(venue=venue, day=day, hour=time(hour), price=price, seen=datetime.combine(day, time(12))))
            connection.execute(text("""
                INSERT INTO public.daily_price_snapshot
                (sport,composite_key,observed_on,dow,starting_time,duration_min,price_per_hour,observed_at,days_ahead)
                VALUES ('padel',:venue,:day,1,'08:00',60,1000,:seen,1)
            """), dict(venue=keys[2], day=today, seen=datetime.combine(today, time(12))))
            monkeypatch.setattr(service, "_cache", {})
            monkeypatch.setattr(service, "market_report", lambda *args: {"venues": [{"composite_key": key, "venue_name": key, "borough": "Hackney"} for key in keys]})
            monkeypatch.setattr(service, "_rows", lambda sql, **params: connection.execute(text(sql), params).mappings().all())
            report = service.historical_report("padel", 28)
            assert report["prices"]["change_percent"] == 50
            assert report["prices"]["series"][1]["index"] is None
            assert report["prices"]["series"][-1]["matched_venues"] == 2
            HistoricalReport(**report)
        finally:
            outer.rollback()


def test_snapshot_tracks_sell_out_timing_and_reopenings(monkeypatch):
    """available -> 0 stamps sold_out_at; a cancellation clears it and counts."""
    from sqlalchemy import text
    from sqlmodel import Session
    from sportscanner.storage.postgres import database as db
    from sportscanner.storage.postgres import tables

    if os.getenv("ENV") == "prod":
        pytest.fail("These tests must run against the development database")
    db.ensure_slot_history_table(db.engine)
    connection = db.engine.connect()
    outer = connection.begin()
    monkeypatch.setattr(db, "Session", lambda _: Session(bind=connection, join_transaction_mode="create_savepoint"))
    monkeypatch.setattr(db, "engine", connection)
    # Schema was ensured above on the real engine; the patched engine is a
    # Connection, which the advisory-lock helper cannot open sessions on.
    monkeypatch.setattr(db, "ensure_slot_history_table", lambda _engine: None)
    try:
        venue = connection.execute(text("SELECT composite_key FROM public.sportsvenue LIMIT 1")).scalar_one()
        refreshed = datetime.now(ZoneInfo("Europe/London")).replace(tzinfo=None) + timedelta(seconds=5)
        tomorrow = refreshed.date() + timedelta(days=1)
        model = tables.BadmintonMasterTable
        uids = {}
        for start, spaces in (("04:17", 2), ("04:18", 0)):
            uids[start] = "insights-test-" + uuid.uuid4().hex
            connection.execute(text("""
                INSERT INTO public.badminton
                    (uid, category, starting_time, ending_time, date, price, spaces, last_refreshed, composite_key, starts_at)
                VALUES (:uid, 'badminton', :start, '05:57', :day, '12', :spaces, :refreshed, :venue, :starts_at)
            """), dict(uid=uids[start], start=start, day=tomorrow, spaces=spaces, refreshed=refreshed, venue=venue,
                       starts_at=datetime.combine(tomorrow, time.fromisoformat(start))))

        def timing(start):
            return connection.execute(text("""
                SELECT last_spaces, last_available_at, sold_out_at, reopened FROM public.slot_history
                WHERE sport='badminton' AND composite_key=:venue AND date=:day AND starting_time=:start
            """), dict(venue=venue, day=tomorrow, start=start)).one()

        def set_spaces(start, spaces):
            connection.execute(text("UPDATE public.badminton SET spaces=:s WHERE uid=:uid"), dict(s=spaces, uid=uids[start]))
            db.snapshot_slot_history(model, refreshed)

        db.snapshot_slot_history(model, refreshed)
        first = timing("04:17")
        assert first.last_available_at is not None and first.sold_out_at is None and first.reopened == 0
        # Seen at zero from the start: the sell-out itself was never observed.
        never = timing("04:18")
        assert never.last_available_at is None and never.sold_out_at is None

        set_spaces("04:17", 0)
        sold = timing("04:17")
        assert sold.last_spaces == 0 and sold.sold_out_at is not None
        assert sold.last_available_at == first.last_available_at and sold.reopened == 0

        set_spaces("04:17", 0)  # still sold out: timestamps must not move
        assert timing("04:17").sold_out_at == sold.sold_out_at

        set_spaces("04:17", 1)  # cancellation
        reopened = timing("04:17")
        assert reopened.sold_out_at is None and reopened.reopened == 1
        assert reopened.last_available_at > sold.last_available_at

        set_spaces("04:18", 1)  # first availability after a zero: not a reopening
        late = timing("04:18")
        assert late.last_available_at is not None and late.reopened == 0
    finally:
        outer.rollback()
        connection.close()


def test_unchanged_slots_are_not_rewritten(monkeypatch):
    """A repeat crawl writes nothing until a value changes, the heartbeat is due
    or the slot is about to start."""
    from sqlalchemy import text
    from sqlmodel import Session
    from sportscanner.storage.postgres import database as db
    from sportscanner.storage.postgres import tables

    if os.getenv("ENV") == "prod":
        pytest.fail("These tests must run against the development database")
    db.ensure_slot_history_table(db.engine)
    connection = db.engine.connect()
    outer = connection.begin()
    monkeypatch.setattr(db, "Session", lambda _: Session(bind=connection, join_transaction_mode="create_savepoint"))
    monkeypatch.setattr(db, "ensure_slot_history_table", lambda _engine: None)
    clock = [datetime.now(ZoneInfo("Europe/London")).replace(tzinfo=None, hour=12, minute=0, second=0, microsecond=0)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0].replace(tzinfo=tz) if tz else clock[0]

    monkeypatch.setattr(db, "datetime", Clock)
    try:
        venue = connection.execute(text("SELECT composite_key FROM public.sportsvenue LIMIT 1")).scalar_one()
        noon = clock[0]
        starts = {"far": noon + timedelta(days=2), "soon": noon + timedelta(hours=2)}
        uids = {name: "insights-test-" + uuid.uuid4().hex for name in starts}
        for name, start in starts.items():
            connection.execute(text("""
                INSERT INTO public.badminton
                    (uid, category, starting_time, ending_time, date, price, spaces, last_refreshed, composite_key, starts_at)
                VALUES (:uid, 'badminton', :start, '23:59', :day, '12', 2, :seen, :venue, :starts_at)
            """), dict(uid=uids[name], start=start.time(), day=start.date(), seen=noon, venue=venue, starts_at=start))

        def crawl(minutes):
            clock[0] = noon + timedelta(minutes=minutes)
            connection.execute(text("UPDATE public.badminton SET last_refreshed=:seen WHERE uid = ANY(:uids)"),
                               dict(seen=clock[0], uids=list(uids.values())))
            db.snapshot_slot_history(tables.BadmintonMasterTable, clock[0])

        def history(name):
            return connection.execute(text("""
                SELECT last_seen, observations, last_spaces, price FROM public.slot_history
                WHERE sport='badminton' AND composite_key=:venue AND date=:day AND starting_time=:start AND ending_time='23:59'
            """), dict(venue=venue, day=starts[name].date(), start=starts[name].time())).one()

        def quoted_at():
            return connection.execute(text("""
                SELECT observed_at FROM public.daily_price_snapshot WHERE sport='badminton' AND composite_key=:venue
                  AND observed_on=:day AND starting_time='12:00' AND duration_min=719
            """), dict(venue=venue, day=noon.date())).scalar_one()

        crawl(0)
        crawl(15)
        assert history("far").last_seen == noon and history("far").observations == 1
        assert history("soon").last_seen == clock[0]
        assert quoted_at() == noon

        connection.execute(text("UPDATE public.badminton SET spaces=1, price='14' WHERE uid=:uid"), dict(uid=uids["far"]))
        crawl(30)
        assert history("far")[:] == (clock[0], 2, 1, "14")
        assert quoted_at() == clock[0]

        # An estimated price is never stored, so it must not count as a change.
        connection.execute(text("UPDATE public.badminton SET price='~£9.00' WHERE uid=:uid"), dict(uid=uids["far"]))
        crawl(45)
        assert history("far").observations == 2

        crawl(30 + 90)
        assert history("far").last_seen == clock[0]
    finally:
        outer.rollback()
        connection.close()


def test_closed_booking_window_keeps_the_last_real_count(monkeypatch):
    """A drop to 0 just before the start is the booking window closing, not a sale."""
    from sqlalchemy import text
    from sqlmodel import Session
    from sportscanner.storage.postgres import database as db
    from sportscanner.storage.postgres import tables

    if os.getenv("ENV") == "prod":
        pytest.fail("These tests must run against the development database")
    db.ensure_slot_history_table(db.engine)
    noon = datetime.combine(datetime.now(ZoneInfo("Europe/London")).date() + timedelta(days=1), time(12))
    clock = [noon]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0].replace(tzinfo=tz)

    connection = db.engine.connect()
    outer = connection.begin()
    monkeypatch.setattr(db, "Session", lambda _: Session(bind=connection, join_transaction_mode="create_savepoint"))
    monkeypatch.setattr(db, "engine", connection)
    monkeypatch.setattr(db, "ensure_slot_history_table", lambda _engine: None)
    monkeypatch.setattr(db, "datetime", Clock)
    try:
        venue = connection.execute(text("SELECT composite_key FROM public.sportsvenue LIMIT 1")).scalar_one()
        starts = {"closing": noon + timedelta(minutes=33), "sold": noon + timedelta(minutes=93)}
        uids = {name: "insights-test-" + uuid.uuid4().hex for name in starts}
        for name, start in starts.items():
            connection.execute(text("""
                INSERT INTO public.badminton
                    (uid, category, starting_time, ending_time, date, price, spaces, last_refreshed, composite_key, starts_at)
                VALUES (:uid, 'badminton', :start, '23:58', :day, '12', 3, :now, :venue, :starts_at)
            """), dict(uid=uids[name], start=start.time(), day=start.date(), now=noon, venue=venue, starts_at=start))

        def crawl(minutes, spaces):
            clock[0] = noon + timedelta(minutes=minutes)
            connection.execute(text("UPDATE public.badminton SET spaces=:spaces, last_refreshed=:now WHERE uid = ANY(:uids)"),
                               dict(spaces=spaces, now=clock[0], uids=list(uids.values())))
            db.snapshot_slot_history(tables.BadmintonMasterTable, refreshed_since=clock[0])

        def history(name):
            return tuple(connection.execute(text("""
                SELECT last_spaces, last_seen, sold_out_at FROM public.slot_history
                WHERE sport='badminton' AND composite_key=:venue AND date=:day AND starting_time=:start AND ending_time='23:58'
            """), dict(venue=venue, day=starts[name].date(), start=starts[name].time())).one())

        crawl(0, 3)
        crawl(18, 0)
        assert history("closing") == (3, noon, None)
        assert history("sold") == (0, clock[0], clock[0])
        # Real late bookings that leave a court open are still recorded.
        crawl(20, 1)
        assert history("closing") == (1, clock[0], None)
    finally:
        outer.rollback()
        connection.close()


def test_heartbeat_stays_inside_the_freshness_readers_expect():
    from sportscanner.insights import service
    from sportscanner.storage.postgres import database as db

    hourly_provider = timedelta(hours=1)
    assert db.SLOT_HISTORY_HEARTBEAT + hourly_provider < service._FORWARD_FRESHNESS
    assert db.SLOT_HISTORY_ALWAYS_WRITE_BEFORE_START >= service._MAX_STALENESS_BEFORE_START
