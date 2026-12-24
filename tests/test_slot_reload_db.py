"""Opt-in SQL test for truncate_by_composite_key_and_reload. Writes are rolled back."""

import os
from datetime import date, datetime, time, timedelta

import pytest

pytestmark = pytest.mark.skipif(os.getenv("RUN_INSIGHTS_DB_TESTS") != "1", reason="Set RUN_INSIGHTS_DB_TESTS=1 for the development database")


def test_reload_matches_the_payload_and_leaves_unchanged_rows_in_place(monkeypatch):
    from sqlalchemy import text
    from sqlmodel import Session
    from sportscanner.crawlers.parsers.core.schemas import UnifiedParserSchema
    from sportscanner.storage.postgres import database as db
    from sportscanner.storage.postgres.tables import BadmintonMasterTable

    if os.getenv("ENV") == "prod":
        pytest.fail("These tests must run against the development database")
    connection = db.engine.connect()
    outer = connection.begin()
    monkeypatch.setattr(db, "Session", lambda _: Session(bind=connection, join_transaction_mode="create_savepoint"))
    try:
        venue = connection.execute(text("SELECT composite_key FROM public.sportsvenue LIMIT 1")).scalar_one()
        connection.execute(text("DELETE FROM public.badminton WHERE composite_key=:v"), dict(v=venue))
        tomorrow = date.today() + timedelta(days=1)

        def slot(hour, spaces=1, day=tomorrow):
            return UnifiedParserSchema(
                category="Badminton", starting_time=time(hour), ending_time=time(hour + 1), date=day,
                price="£12.80", spaces=spaces, composite_key=venue, last_refreshed=datetime.now(),
                booking_url=None,
            )

        def rows():
            return {
                (r.date, r.starting_time.hour): (r.uid, r.spaces)
                for r in connection.execute(text("SELECT * FROM public.badminton WHERE composite_key=:v"), dict(v=venue))
            }

        # A row written by the old code, with a random uid.
        connection.execute(text("""
            INSERT INTO public.badminton (uid, category, starting_time, ending_time, date, price, spaces, spaces_unit, last_refreshed, composite_key)
            VALUES ('random-uid', 'Badminton', '09:00', '10:00', :day, '1', 1, 'court', now(), :venue)
        """), dict(day=tomorrow, venue=venue))

        later = tomorrow + timedelta(days=30)
        db.truncate_by_composite_key_and_reload([slot(9), slot(10), slot(11, day=later)], BadmintonMasterTable)
        first = rows()
        assert set(first) == {(tomorrow, 9), (tomorrow, 10), (later, 11)}
        assert "random-uid" not in {uid for uid, _ in first.values()}

        # 10:00 sold out, and the whole later date is no longer listed.
        db.truncate_by_composite_key_and_reload([slot(9), slot(10, spaces=0)], BadmintonMasterTable)
        second = rows()
        assert set(second) == {(tomorrow, 9), (tomorrow, 10)}
        assert second[(tomorrow, 9)] == first[(tomorrow, 9)]
        assert second[(tomorrow, 10)] == (first[(tomorrow, 10)][0], 0)

        db.truncate_by_composite_key_and_reload([], BadmintonMasterTable)
        assert rows() == second
    finally:
        outer.rollback()
        connection.close()
