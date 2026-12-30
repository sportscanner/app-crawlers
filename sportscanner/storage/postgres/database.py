import uuid
from datetime import datetime, timedelta
from enum import Enum
from random import uniform
from time import sleep
from zoneinfo import ZoneInfo

import sqlmodel
from sportscanner.logger import logging
from sqlalchemy import Engine, String, and_, bindparam, case, event, text, func
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.pool import NullPool
import hashlib

import sportscanner.storage.postgres.tables
from sportscanner.disabled_venues import DISABLED_VENUES
from sportscanner.schemas import SportsVenueMappingModel
from sportscanner.storage.postgres.utils import *
from sportscanner.storage.postgres.tables import *
from sportscanner.utils import get_sports_venue_mappings_from_raw, timeit
from sportscanner.variables import settings

connection_string = settings.DB_CONNECTION_STRING

engine_configs = {"timeout": 5}


def _pool_options(pool_size: int, max_overflow: int) -> dict:
    """Aiven allows 20 connections, 3 of them reserved, so none may sit idle.

    The API pools a few. Crawl jobs run with DB_POOL_SIZE=1 and keep none: they
    spend most of a run, up to an hour, waiting on booking sites, and a pooled
    connection stayed open all that time. They connect for each read or write.
    """
    if pool_size <= 1:
        return {"poolclass": NullPool}
    return {
        "pool_pre_ping": True,
        "pool_size": pool_size,
        "max_overflow": max_overflow,
        "pool_recycle": 300,
        "pool_timeout": 10,
    }


# Crawls save in bursts, so a full database usually frees up within a second. A
# visitor should not wait longer; a job can, and eight of them start at once.
_API_RETRY_DELAYS = (0.25, 0.5, 1.0)
_JOB_RETRY_DELAYS = (1, 2, 4, 8, 15, 30)


def _retry_delays(pool_size: int) -> tuple:
    return _JOB_RETRY_DELAYS if pool_size <= 1 else _API_RETRY_DELAYS


def _connect_with_retry(dialect, _record, cargs, cparams):
    """Wait briefly when every connection is taken instead of failing the request."""
    for delay in (*_retry_delays(settings.DB_POOL_SIZE), None):
        try:
            return dialect.connect(*cargs, **cparams)
        except dialect.dbapi.OperationalError as exc:
            full = "remaining connection slots" in str(exc) or "too many clients" in str(exc)
            if delay is None or not full:
                raise
            # Spread out, so jobs that were refused together do not return together.
            delay *= uniform(0.5, 1.5)
            logging.warning(f"Database is full, retrying in {delay:.1f}s")
            sleep(delay)


# Without these a reply that can never arrive is waited for indefinitely: a laptop that
# slept mid-query and woke on another network left a crawl stuck for ten hours. The
# checks run on this machine because the server cannot tell a cut-off client anything. A
# slow query is unaffected, its connection still answers.
_CONNECTION_LIMITS = {
    "connect_timeout": 15,
    "keepalives": 1,
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
    # Milliseconds that sent data may go unacknowledged. Linux only, ignored elsewhere.
    "tcp_user_timeout": 60_000,
}

engine = create_engine(
    connection_string,
    echo=False,
    connect_args=_CONNECTION_LIMITS,
    **_pool_options(settings.DB_POOL_SIZE, settings.DB_MAX_OVERFLOW),
)
event.listen(engine, "do_connect", _connect_with_retry)


class PipelineRefreshStatus(Enum):
    RUNNING = "Running"
    COMPLETED = "Completed"
    OBSOLETE = "Obsolete"


def get_refresh_status_for_pipeline(engine: Engine):
    """GET status of current refresh status from RefreshMetadata table"""
    with Session(engine) as session:
        # Get the existing record (should be only one)
        existing_record = session.exec(select(RefreshMetadata)).first()
    return existing_record.refresh_status


def update_refresh_status_for_pipeline(
    engine: Engine, refresh_status: PipelineRefreshStatus
):
    """UPDATE status of current refresh status from RefreshMetadata table"""
    with Session(engine) as session:
        # Get the existing record (should be only one)
        existing_record = session.exec(select(RefreshMetadata)).first()
        if existing_record:
            existing_record.refresh_status = refresh_status.value
            existing_record.last_refreshed = datetime.now()
        session.commit()


def pipeline_refresh_decision_based_on_interval(
    engine: Engine, refresh_interval: timedelta
):
    """Updates the refresh status if it's older than refresh_interval (class: datetime.timedelta)"""
    x_minutes_ago = datetime.now() - refresh_interval
    with Session(engine) as session:
        # Get the existing record (should be only one)
        existing_record = session.exec(select(RefreshMetadata)).first()
        if existing_record:
            if existing_record.last_refreshed < x_minutes_ago:
                logging.info(
                    f"Data is older than `x` minutes ago: {refresh_interval}, refresh needed"
                )
                # Update existing record
                existing_record.refresh_status = PipelineRefreshStatus.OBSOLETE.value
                existing_record.last_refreshed = datetime.now()
            elif existing_record.refresh_status == PipelineRefreshStatus.OBSOLETE.value:
                logging.info(
                    f"Metadata marked as `OBSOLETE` - indicates a system restart"
                )
                existing_record.last_refreshed = datetime.now()
            else:
                logging.info(
                    f"Data is within `x` minutes ago range: {refresh_interval}, NO refresh needed"
                )
        else:
            """
            Create a new record if none exists
            can happen when setup is initialised onto a new database or infra
            """
            new_record = RefreshMetadata(
                refresh_status=PipelineRefreshStatus.OBSOLETE.value,
                last_refreshed=datetime.now(),
            )
            session.add(new_record)
        session.commit()


def load_sports_centre_mappings(engine):
    """Loads sports centre lookup sheet to Table: SportsVenue"""
    sports_centre_lists: SportsVenueMappingModel = get_sports_venue_mappings_from_raw()
    logging.debug("Loading sports venue mappings data to database")
    with Session(engine) as session:
        for organisation in sports_centre_lists.root:
            for venue in organisation.venues:
                composite_key = generate_composite_key(
                    [organisation.organisation_website, venue.slug]
                )
                if composite_key in DISABLED_VENUES:
                    continue
                session.add(
                    SportsVenue(
                        composite_key=composite_key,
                        organisation=organisation.organisation,
                        organisation_website=organisation.organisation_website,
                        venue_name=venue.venue_name,
                        slug=venue.slug,
                        postcode=venue.location.postcode,
                        address=venue.location.address,
                        latitude=venue.location.latitude,
                        longitude=venue.location.longitude,
                        sports=venue.sports
                    )
                )
        session.flush()  # write inserts to DB before the UPDATE can see them
        # Ensure srid column is populated for distance calculations
        session.execute(text("UPDATE sportsvenue SET srid = ST_SetSRID(ST_MakePoint(longitude, latitude), 4326) WHERE srid IS NULL"))
        session.commit()
        logging.success("Sports venue mapping successfully loaded to database")


def truncate_table(engine, table: sqlmodel.main.SQLModelMetaclass):
    """Truncates (deletes all rows) in a given Table name/SQL Model class name"""
    with Session(engine) as session:
        statement = delete(table)
        result = session.exec(statement)
        session.commit()
        logging.warning(
            f"Table: {table} has been truncated. Deleted rows: {result.rowcount}"
        )


@timeit
def truncate_and_reload_all(slots_from_all_venues, TableForLoading: sqlmodel.main.SQLModelMetaclass):
    """Inserts the slots for an Organisation one by one into the table: SportScanner"""
    with Session(engine) as session:
        statement = delete(TableForLoading)
        results = session.exec(statement)
        logging.debug(f"Loading fresh data items to db: {len(slots_from_all_venues)}")
        for slots in slots_from_all_venues:
            orm_object = TableForLoading(
                uid=str(uuid.uuid4()),
                composite_key=slots.composite_key,
                category=slots.category,
                starting_time=slots.starting_time,
                ending_time=slots.ending_time,
                date=slots.date,
                price=slots.price,
                spaces=slots.spaces,
                last_refreshed=slots.last_refreshed,
                booking_url=slots.booking_url,
            )
            session.add(orm_object)
        session.commit()



_UPSERT_CHUNK_SIZE = 5000


def _slot_records(slots_from_all_venues, TableForLoading) -> List[dict]:
    """One row dict per distinct slot, keyed by a uid derived from its identity."""
    # De-dup the incoming batch by uid, preferring the entry with spaces > 0. This
    # handles cases where both 40min and 60min API calls return the same slot, but one
    # returns spaces=0 (fallback from an empty response) and one returns real availability.
    uid_to_slots = {}
    for slots in slots_from_all_venues:
        key = f"{slots.composite_key}-{slots.category}-{slots.date}-{slots.starting_time}-{slots.ending_time}"
        uid = hashlib.md5(key.encode("utf-8")).hexdigest()
        existing = uid_to_slots.get(uid)
        if existing is None or (slots.spaces > 0 and existing.spaces == 0):
            uid_to_slots[uid] = slots

    # `indoor` only exists on the padel/tennis/pickleball tables (see
    # ensure_indoor_column) - badminton/squash have no such column, so
    # including the key unconditionally would break their INSERT.
    has_indoor_column = TableForLoading.__tablename__ in _INDOOR_OUTDOOR_SPORT_TABLES

    all_data = []
    for uid, slots in uid_to_slots.items():
        record = dict(
            uid=uid,
            composite_key=slots.composite_key,
            category=slots.category,
            starting_time=slots.starting_time,
            ending_time=slots.ending_time,
            date=slots.date,
            price=slots.price,
            spaces=slots.spaces,
            spaces_unit=slots.spaces_unit,
            last_refreshed=slots.last_refreshed,
            booking_url=slots.booking_url,
            starts_at=datetime.combine(slots.date, slots.starting_time),
            capacity=slots.capacity,
        )
        if has_indoor_column:
            record["indoor"] = slots.indoor
        all_data.append(record)

    return all_data


def _price_unless_estimate(table, new):
    """The new price, unless it is an estimate ("~") and the row already has a real one."""
    return case(
        (
            and_(new.price.startswith("~"), table.price.startswith("£")),
            table.price,
        ),
        else_=new.price,
    )


def _upsert_slots(
    session, all_data: List[dict], TableForLoading, keep_real_prices: bool = False
) -> None:
    """Upserts the rows in chunks and leaves their uids in temp table `incoming_uid`,
    so the caller can deal with the rows the provider no longer returns."""
    for start in range(0, len(all_data), _UPSERT_CHUNK_SIZE):
        chunk = all_data[start : start + _UPSERT_CHUNK_SIZE]
        stmt = insert(TableForLoading).values(chunk)
        changes = {c: stmt.excluded[c] for c in chunk[0] if c != "uid"}
        if keep_real_prices:
            changes["price"] = _price_unless_estimate(TableForLoading, stmt.excluded)
        session.exec(stmt.on_conflict_do_update(index_elements=["uid"], set_=changes))

    # Stage the incoming uids so the stale-mark UPDATE does not carry a
    # 130k-value NOT IN list.
    session.execute(
        text(
            "CREATE TEMP TABLE IF NOT EXISTS incoming_uid "
            "(uid text PRIMARY KEY) ON COMMIT DROP"
        )
    )
    session.execute(text("TRUNCATE incoming_uid"))
    session.execute(
        text("INSERT INTO incoming_uid (uid) SELECT unnest(:uids)").bindparams(
            bindparam("uids", type_=ARRAY(String))
        ),
        {"uids": [row["uid"] for row in all_data]},
    )


@timeit
def close_unlisted_slots(TableForLoading, composite_keys, dates, before: datetime) -> int:
    """Marks as taken what these venues still have open but the read that started at
    `before` did not return. `insert_records_to_table` only does so for venues and days
    that got at least one row, so a hall that sold out completely would stay open."""
    if not composite_keys or not dates:
        return 0
    with engine.begin() as connection:
        return connection.execute(
            text(
                f"UPDATE public.{TableForLoading.__tablename__} "
                "SET spaces = 0, last_refreshed = :now "
                "WHERE composite_key = ANY(:keys) AND date = ANY(:dates) "
                "AND spaces != 0 AND last_refreshed < :before"
            ),
            {
                "now": datetime.now(),
                "keys": list(composite_keys),
                "dates": list(dates),
                "before": before,
            },
        ).rowcount


def known_courts(TableForLoading, composite_keys) -> dict[str, int]:
    """Number of courts per venue, from the crawls that count them."""
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                f"SELECT composite_key, MAX(capacity) FROM public.{TableForLoading.__tablename__} "
                "WHERE composite_key = ANY(:keys) AND spaces_unit = 'court' "
                "AND capacity IS NOT NULL GROUP BY composite_key"
            ),
            {"keys": list(composite_keys)},
        )
        return {key: courts for key, courts in rows}


def refresh_open_slots(slots, TableForLoading) -> None:
    """Upsert from a source that knows whether a time is free, but not always how many
    courts are (parsers/placesleisure/core/open_feed.py). Never touches other rows.

    New `capacity` above 1 is a real count. At 1 something is free and the number is
    unknown: keep the last count, less one if that was the whole hall.
    """
    records = _slot_records(slots, TableForLoading)
    old = TableForLoading
    with Session(engine) as session:
        for start in range(0, len(records), _UPSERT_CHUNK_SIZE):
            chunk = records[start : start + _UPSERT_CHUNK_SIZE]
            stmt = insert(TableForLoading).values(chunk)
            new = stmt.excluded
            changes = {c: new[c] for c in chunk[0] if c != "uid"}
            changes["price"] = _price_unless_estimate(old, new)
            changes["spaces"] = case(
                (new.spaces == 0, 0),
                (new.capacity > 1, new.spaces),
                (
                    and_(old.spaces > 0, old.capacity > 1),
                    func.least(old.spaces, old.capacity - 1),
                ),
                (and_(old.spaces > 0, old.capacity.is_(None)), old.spaces),
                else_=1,
            )
            changes["capacity"] = case(
                (new.capacity > 1, new.capacity),
                (and_(old.spaces > 0, old.capacity.is_(None)), None),
                else_=func.coalesce(old.capacity, new.capacity),
            )
            session.exec(stmt.on_conflict_do_update(index_elements=["uid"], set_=changes))
        session.commit()
    logging.success(f"Refreshed {len(records)} slots in {TableForLoading.__tablename__}")


def insert_records_to_table(
    slots_from_all_venues,
    TableForLoading: sqlmodel.main.SQLModelMetaclass,
    keep_real_prices: bool = False,
):
    """Bulk upsert slots into a table.

    Also handles stale slots: for any existing slots in DB that are NOT in the incoming
    data (i.e., the API no longer returns them), they will be marked as spaces=0.
    This ensures stale slots don't show old availability.

    `keep_real_prices`: an estimated price does not replace a real one already stored.

    Previously this read every existing row for the incoming composite_keys/dates into
    Python, diffed it against the incoming batch, and re-upserted the stale ones — an
    app-side read-modify-write on every pipeline run. Marking stale slots is now a
    single indexed UPDATE (WHERE composite_key/date match AND uid wasn't refreshed),
    so nothing is read back from the DB at all.

    Large providers are written in bounded chunks inside one transaction. A national
    Playtomic padel batch is ~130k rows; a single INSERT that size is a multi-megabyte
    statement and Aiven drops the connection mid-flight (SSL SYSCALL EOF). The stale
    UPDATE stages incoming uids in a temp table for the same reason: a NOT IN list of
    130k values is the same failure mode.
    """
    if not slots_from_all_venues:
        logging.warning("No slots provided for insert; skipping.")
        return

    now = datetime.now()

    all_data = _slot_records(slots_from_all_venues, TableForLoading)
    if not all_data:
        logging.warning("No data to insert after processing.")
        return

    composite_keys = {slots.composite_key for slots in slots_from_all_venues}
    dates = {slots.date for slots in slots_from_all_venues}

    with Session(engine) as session:
        _upsert_slots(session, all_data, TableForLoading, keep_real_prices)

        # Any row already in the DB for these composite_keys/dates that wasn't just
        # refreshed above no longer appears in the source API response — mark it
        # unavailable rather than leaving stale availability showing.
        mark_stale_stmt = text(
            f"""
            UPDATE {TableForLoading.__tablename__}
            SET spaces = 0, last_refreshed = :now
            WHERE composite_key IN :composite_keys
              AND date IN :slot_dates
              AND spaces != 0
              AND NOT EXISTS (
                  SELECT 1 FROM incoming_uid i
                  WHERE i.uid = {TableForLoading.__tablename__}.uid
              )
            """
        ).bindparams(
            bindparam("composite_keys", expanding=True),
            bindparam("slot_dates", expanding=True),
        )
        stale_result = session.execute(
            mark_stale_stmt,
            {
                "now": now,
                "composite_keys": list(composite_keys),
                "slot_dates": list(dates),
            },
        )

        session.commit()
        logging.success(
            f"Upserted {len(all_data)} slots into {TableForLoading.__tablename__} "
            f"(marked {stale_result.rowcount} stale rows unavailable)"
        )


def get_all_rows(engine, table: sqlmodel.main.SQLModelMetaclass, expression: select, params=None):
    """Returns all rows from full table or selected columns
    Select columns via: select(table.columnA, table.columnB)
    """
    with Session(engine) as session:
        if params:
            rows = session.exec(expression, **params).all()
        else:
            rows = session.exec(expression).all()
    return rows


def create_db_and_tables(engine):
    """Creates required schemas (if not exist) and then tables."""
    with engine.connect() as conn:
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS public"))
        conn.commit()

    SQLModel.metadata.create_all(
        bind=engine,
        tables=[
            SportsVenue.__table__,
            BadmintonMasterTable.__table__,
            SquashMasterTable.__table__,
            PickleballMasterTable.__table__,
            PadelMasterTable.__table__,
            TennisMasterTable.__table__,
            User.__table__,
            UserPreferences.__table__,
            ApiToken.__table__,
            McpAuthorizedClient.__table__,
            Notification.__table__,
            NotificationAck.__table__,
            SlotHistory.__table__,
            DailyPriceSnapshot.__table__,
            DailySupplySnapshot.__table__,
            CrawlJob.__table__,
            CrawlSourceStatus.__table__,
            CrawlRun.__table__,
        ]
    )

    # create_all does not add columns to existing tables, so migrate the
    # court/place discriminator explicitly for older databases.
    with engine.connect() as conn:
        for table in (
            "badminton", "squash", "pickleball", "padel", "tennis", "slot_history",
        ):
            conn.execute(text(
                f"ALTER TABLE public.{table} "
                "ADD COLUMN IF NOT EXISTS spaces_unit varchar(8) NOT NULL DEFAULT 'court'"
            ))
        conn.commit()

    with engine.connect() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        conn.execute(text(
            "ALTER TABLE public.sportsvenue ADD COLUMN IF NOT EXISTS srid geometry(Point, 4326)"
        ))
        conn.commit()

    ensure_starts_at_column(engine)
    ensure_indoor_column(engine)
    ensure_performance_indexes(engine)
    ensure_slot_fillfactor(engine)


_SLOT_TABLES = ("badminton", "squash", "pickleball", "padel", "tennis")
_INDOOR_OUTDOOR_SPORT_TABLES = ("pickleball", "padel", "tennis")


def ensure_starts_at_column(engine):
    """Additive-only migration — adds `starts_at` and backfills it from existing
    date+starting_time. Safe to run repeatedly against a live DB (each statement is
    idempotent: ADD COLUMN IF NOT EXISTS, and the backfill only touches NULL rows)."""
    with engine.connect() as conn:
        for table in _SLOT_TABLES:
            conn.execute(text(f'ALTER TABLE public.{table} ADD COLUMN IF NOT EXISTS starts_at timestamp'))
            conn.execute(text(f'''
                UPDATE public.{table}
                SET starts_at = (date::text || ' ' || starting_time::text)::timestamp
                WHERE starts_at IS NULL
            '''))
        conn.commit()


def ensure_indoor_column(engine):
    """Additive-only migration — adds nullable `indoor` (True/False/unknown)
    to the padel/tennis/pickleball tables only (badminton/squash are always
    indoor, no column needed there). No backfill: existing rows stay NULL
    (unknown) until the next crawl repopulates them. Safe to run repeatedly."""
    with engine.connect() as conn:
        for table in _INDOOR_OUTDOOR_SPORT_TABLES:
            conn.execute(text(f'ALTER TABLE public.{table} ADD COLUMN IF NOT EXISTS indoor boolean'))
        conn.commit()


def ensure_performance_indexes(engine):
    """Additive-only index migration — safe to run repeatedly against a live DB.

    Every search filters `composite_key IN (...) AND date == X AND spaces > 0`, and
    delete_past_slots() filters `date < today()`; with only the primary key (uid) to
    go on, both were full table scans. Adds:
      - a plain composite index (composite_key, date) per slot table — covers the
        general composite_key/date lookups (search, delete_past_slots, the
        insert-time stale-marking UPDATE).
      - a partial composite index on the same columns WHERE spaces > 0 — near-free
        given spaces > 0 is search's dominant filter; keeps the index small since
        stale/unavailable rows (spaces = 0) are excluded from it entirely.
      - a GiST index on sportsvenue.srid — ST_DWithin/ST_Distance in /venues/near
        would otherwise sequential-scan as venue count grows.
    """
    with engine.connect() as conn:
        for table in _SLOT_TABLES:
            conn.execute(text(
                f'CREATE INDEX IF NOT EXISTS ix_{table}_composite_key_date '
                f'ON public.{table} (composite_key, date)'
            ))
            conn.execute(text(
                f'CREATE INDEX IF NOT EXISTS ix_{table}_composite_key_date_active '
                f'ON public.{table} (composite_key, date) WHERE spaces > 0'
            ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_sportsvenue_srid_gist "
            "ON public.sportsvenue USING GIST (srid)"
        ))
        conn.commit()


# Every crawl updates every slot it saw, if only `last_refreshed`. Postgres can do
# that inside the row's own page, without touching any index, but only when the page
# has room for the new version. Half-empty pages leave exactly that room.
SLOT_TABLE_FILLFACTOR = 50


def ensure_slot_fillfactor(engine):
    """Leaves free space in each slot table page so updates stay in place (HOT).

    Safe on a live database and to run repeatedly: it changes a table setting
    without rewriting rows or blocking reads and writes. Existing full pages
    empty out as the next crawls update their rows.
    """
    with engine.connect() as conn:
        for table in _SLOT_TABLES:
            conn.execute(text(
                f"ALTER TABLE public.{table} SET (fillfactor = {SLOT_TABLE_FILLFACTOR})"
            ))
            conn.commit()


def initialize_db_and_tables(engine):
    create_db_and_tables(engine)
    truncate_table(engine, table=BadmintonMasterTable)
    truncate_table(engine, table=SquashMasterTable)
    truncate_table(engine, table=PickleballMasterTable)
    truncate_table(engine, table=PadelMasterTable)
    truncate_table(engine, table=TennisMasterTable)
    truncate_table(engine, table=SportsVenue)
    load_sports_centre_mappings(engine)


def get_all_sports_venues(engine) -> List[SportsVenue]:
    sports_venues: List[sportscanner.storage.postgres.tables.SportsVenue] = get_all_rows(
        engine, SportsVenue, select(SportsVenue)
    )
    return sports_venues


SLOT_HISTORY_RETENTION_DAYS = 120
PRICE_HISTORY_RETENTION_DAYS = 400
# An unchanged slot is only re-stamped this often, except close to its start.
# Readers accept `last_seen` up to 3 hours old, and hourly providers can add an
# hour on top of this, so keep it under 2 hours.
SLOT_HISTORY_HEARTBEAT = timedelta(minutes=90)
# Inside this window every run is written: occupancy needs a reading within 90
# minutes of the start and the demand model within 3 hours.
SLOT_HISTORY_ALWAYS_WRITE_BEFORE_START = timedelta(hours=3)
# Providers stop online booking shortly before the start (Everyone Active about 15
# minutes before) and every slot then reads 0. A drop to 0 this late is not a sale.
BOOKING_CUTOFF = timedelta(minutes=30)
# Five sports may start in parallel on the first run after a deploy. Without a
# lock, their CREATE TABLE IF NOT EXISTS statements can race in PostgreSQL.
_INSIGHTS_SCHEMA_LOCK_KEY = 0x5C0A12


_INSIGHTS_COLUMNS = {"spaces_unit", "last_available_at", "sold_out_at", "reopened"}
_INSIGHTS_INDEXES = {
    "ix_slot_history_sport_starts_at",
    "ix_daily_price_snapshot_sport_day",
    "ix_daily_price_snapshot_slot_day",
    "ix_daily_supply_snapshot_sport_day",
}


def _insights_schema_is_current(conn) -> bool:
    """True when ensure_slot_history_table() has nothing left to create.

    The indexes imply their tables. Add new columns and indexes to the sets above.
    """
    columns = conn.execute(text(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = 'slot_history'"
    )).scalars()
    indexes = conn.execute(text(
        "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'"
    )).scalars()
    return _INSIGHTS_COLUMNS <= set(columns) and _INSIGHTS_INDEXES <= set(indexes)


def ensure_slot_history_table(engine):
    """Creates the insights tables on first use.

    Schema setup is not part of any deploy step, so the crawler pipeline creates
    the tables itself. Idempotent and safe when several sport containers start
    together: a session-level advisory lock serialises the first DDL.

    Everything runs on the one connection that holds the lock. The crawl server's
    pool allows two, and a second one here timed out while another sport was saving.

    When nothing is missing, which is every run but the first, it only reads the
    catalogue. ALTER TABLE and CREATE INDEX lock these tables even when there is
    nothing to do, and that deadlocked with other sports' snapshots. For the same
    reason each statement commits by itself: the advisory lock belongs to the
    session, so it survives the commits.
    """
    with engine.connect() as conn:
        if _insights_schema_is_current(conn):
            return
        conn.execute(
            text("SELECT pg_advisory_lock(:key)"),
            {"key": _INSIGHTS_SCHEMA_LOCK_KEY},
        )
        try:
            SlotHistory.__table__.create(bind=conn, checkfirst=True)
            conn.commit()
            DailyPriceSnapshot.__table__.create(bind=conn, checkfirst=True)
            conn.commit()
            DailySupplySnapshot.__table__.create(bind=conn, checkfirst=True)
            conn.commit()
            conn.execute(text(
                "ALTER TABLE public.slot_history "
                "ADD COLUMN IF NOT EXISTS spaces_unit varchar(8) NOT NULL DEFAULT 'court'"
            ))
            conn.commit()
            # Sell-out timing columns (demand forecast). Additive, nullable
            # or defaulted, so old rows and old code keep working.
            conn.execute(text(
                "ALTER TABLE public.slot_history "
                "ADD COLUMN IF NOT EXISTS last_available_at timestamp, "
                "ADD COLUMN IF NOT EXISTS sold_out_at timestamp, "
                "ADD COLUMN IF NOT EXISTS reopened integer NOT NULL DEFAULT 0"
            ))
            conn.commit()
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_slot_history_sport_starts_at "
                "ON public.slot_history (sport, starts_at)"
            ))
            conn.commit()
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_daily_price_snapshot_sport_day "
                "ON public.daily_price_snapshot (sport, observed_on)"
            ))
            conn.commit()
            # The history report joins each day's prices back to the first
            # day's on (venue, weekday, start time, duration). The primary
            # key puts observed_on before those, so each lookup read the
            # venue's whole window. Production was built CONCURRENTLY by
            # hand; this only creates it on a fresh database.
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_daily_price_snapshot_slot_day "
                "ON public.daily_price_snapshot "
                "(sport, composite_key, dow, starting_time, duration_min, observed_on)"
            ))
            conn.commit()
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_daily_supply_snapshot_sport_day "
                "ON public.daily_supply_snapshot (sport, observed_on)"
            ))
            conn.commit()
        finally:
            # A failed statement leaves the transaction unusable until rolled back.
            conn.rollback()
            conn.execute(
                text("SELECT pg_advisory_unlock(:key)"),
                {"key": _INSIGHTS_SCHEMA_LOCK_KEY},
            )
            conn.commit()


def snapshot_slot_history(TableForLoading: sqlmodel.main.SQLModelMetaclass, refreshed_since: datetime) -> None:
    """Copies this run's view of every not-yet-started slot into `slot_history`.

    Only rows refreshed during this run (`last_refreshed >= refreshed_since`) are
    copied, so a provider that failed this run leaves its history untouched
    instead of re-stamping old availability as fresh. Only slots that have not
    started are copied: after the start time the provider stops listing a slot
    and the stale-marking UPDATE zeroes it, which would read as fully booked.

    Runs as one INSERT ... SELECT per sport, so nothing is read back into Python.

    Only rows that say something new are written. Most slots look the same on
    every crawl, and re-stamping them all was two thirds of the database's row
    updates. A slot is written when it is new, when a stored value changes, when
    its last reading is older than SLOT_HISTORY_HEARTBEAT, or when it starts within
    SLOT_HISTORY_ALWAYS_WRITE_BEFORE_START. So `last_seen` and `last_available_at`
    can trail the latest crawl by up to the heartbeat while a slot is hours away,
    and `observations` counts writes, not crawls.

    A slot that drops to 0 within BOOKING_CUTOFF of its start is not written: its
    booking window closed, and the last real count is what occupancy needs.
    """
    sport = TableForLoading.__tablename__
    if sport not in _SLOT_TABLES:
        raise ValueError(f"Unknown slot table: {sport!r}")
    indoor_expr = "indoor" if sport in _INDOOR_OUTDOOR_SPORT_TABLES else "NULL::boolean"
    now_london = datetime.now(ZoneInfo("Europe/London")).replace(tzinfo=None)

    ensure_slot_history_table(engine)
    statement = text(f"""
        INSERT INTO public.slot_history AS h (
            sport, composite_key, date, starting_time, ending_time, starts_at,
            duration_min, price, price_gbp, first_spaces, last_spaces, max_spaces,
            spaces_unit, capacity, indoor, first_seen, last_seen, observations,
            last_available_at, sold_out_at, reopened
        )
        SELECT
            :sport, n.composite_key, n.date, n.starting_time, n.ending_time, n.starts_at,
            n.duration_min, n.price, n.price_gbp, n.spaces, n.spaces, n.spaces,
            n.spaces_unit, n.capacity, n.indoor, :now_london, :now_london, 1,
            -- Timing: a slot first seen at 0 was never observed selling out.
            CASE WHEN n.spaces > 0 THEN CAST(:now_london AS timestamp) END, NULL, 0
        FROM (
            SELECT
                composite_key, date, starting_time, ending_time,
                (date + starting_time) AS starts_at,
                ((EXTRACT(EPOCH FROM (ending_time - starting_time)) / 60)::int + 1440) % 1440 AS duration_min,
                price,
                -- "~" marks a price the pipeline estimated (fill_estimated_prices),
                -- sometimes from a sport-wide default; keep it out of market figures.
                CASE WHEN price ~ '^[£ ]*[0-9]+([.][0-9]+)?[ ]*$'
                     THEN regexp_replace(price, '[£ ]', '', 'g')::numeric END AS price_gbp,
                spaces, spaces_unit, capacity, {indoor_expr} AS indoor
            FROM public.{sport}
            WHERE last_refreshed >= :refreshed_since
              AND (date + starting_time) > :now_london
        ) n
        LEFT JOIN public.slot_history h
          ON h.sport = :sport
         AND h.composite_key = n.composite_key
         AND h.date = n.date
         AND h.starting_time = n.starting_time
         AND h.ending_time = n.ending_time
        WHERE NOT (n.spaces = 0 AND COALESCE(h.last_spaces, 0) > 0
                   AND n.starts_at <= :booking_cutoff_until)
          AND (h.sport IS NULL
           OR n.starts_at <= :always_write_until
           OR h.last_seen <= :heartbeat_cutoff
           OR h.last_spaces <> n.spaces
           -- Same conditions as the SET list below, so a value the update would
           -- not store never counts as a change.
           OR ((n.price_gbp > 0 OR (n.price_gbp = 0 AND n.spaces > 0))
               AND h.price IS DISTINCT FROM n.price)
           OR h.spaces_unit <> n.spaces_unit
           OR (n.capacity IS NOT NULL AND h.capacity IS DISTINCT FROM n.capacity)
           OR (n.indoor IS NOT NULL AND h.indoor IS DISTINCT FROM n.indoor))
        ON CONFLICT (sport, composite_key, date, starting_time, ending_time) DO UPDATE SET
            last_spaces = EXCLUDED.last_spaces,
            max_spaces = GREATEST(h.max_spaces, EXCLUDED.last_spaces),
            -- A slot that sells out drops its price on some providers; keep the
            -- last real price rather than overwriting it with an empty one.
            price = CASE WHEN EXCLUDED.price_gbp > 0 OR (EXCLUDED.price_gbp = 0 AND EXCLUDED.last_spaces > 0)
                         THEN EXCLUDED.price ELSE h.price END,
            price_gbp = CASE WHEN EXCLUDED.price_gbp > 0 OR (EXCLUDED.price_gbp = 0 AND EXCLUDED.last_spaces > 0)
                             THEN EXCLUDED.price_gbp ELSE h.price_gbp END,
            spaces_unit = EXCLUDED.spaces_unit,
            capacity = COALESCE(EXCLUDED.capacity, h.capacity),
            indoor = COALESCE(EXCLUDED.indoor, h.indoor),
            last_seen = EXCLUDED.last_seen,
            observations = h.observations + 1,
            -- Timing. Every expression below reads the OLD row (h.*), because
            -- ON CONFLICT DO UPDATE evaluates all SET expressions against the
            -- pre-update row, regardless of the order of the assignments.
            last_available_at = CASE WHEN EXCLUDED.last_spaces > 0
                                     THEN EXCLUDED.last_seen ELSE h.last_available_at END,
            sold_out_at = CASE WHEN EXCLUDED.last_spaces > 0 THEN NULL
                               WHEN h.last_spaces > 0 THEN EXCLUDED.last_seen
                               ELSE h.sold_out_at END,
            reopened = CASE WHEN EXCLUDED.last_spaces > 0 AND h.last_spaces = 0
                                 AND h.sold_out_at IS NOT NULL
                            THEN h.reopened + 1 ELSE h.reopened END
    """)
    retention = text(
        "DELETE FROM public.slot_history WHERE sport = :sport AND starts_at < :cutoff"
    )
    with Session(engine) as session:
        # Save observation-day prices before updating the final slot readings.
        # No carry-forward from slot_history: failed providers cannot produce
        # fresh quotes. Sold-out, absent, and pipeline-estimated prices are not
        # tariff observations. Keep explicit zero-price public sessions.
        session.execute(text(f"""
            INSERT INTO public.daily_supply_snapshot AS s
                (sport, composite_key, observed_on, courts, observed_at)
            SELECT :sport, composite_key, CAST(:now_london AS date),
                   MAX(GREATEST(COALESCE(capacity, spaces), spaces)), :now_london
            FROM public.{sport}
            WHERE last_refreshed >= :refreshed_since
              AND (date + starting_time) > :now_london
              AND spaces_unit = 'court'
            GROUP BY composite_key
            ON CONFLICT (sport, composite_key, observed_on) DO UPDATE
            SET courts = GREATEST(s.courts, EXCLUDED.courts), observed_at = EXCLUDED.observed_at
        """), dict(sport=sport, now_london=now_london, refreshed_since=refreshed_since))
        session.execute(text(
            "DELETE FROM public.daily_supply_snapshot WHERE sport = :sport AND observed_on < :cutoff"
        ), dict(sport=sport, cutoff=now_london.date() - timedelta(days=PRICE_HISTORY_RETENTION_DAYS)))
        session.execute(text(f"""
            WITH fresh AS (
                SELECT composite_key, CAST(:now_london AS date) AS observed_on,
                       EXTRACT(ISODOW FROM date)::int AS dow, starting_time, duration_min,
                       percentile_cont(0.5) WITHIN GROUP (ORDER BY quote * 60.0 / duration_min)
                           AS price_per_hour,
                       MIN(date - CAST(:now_london AS date)) AS days_ahead
                FROM (
                    SELECT *,
                        ((EXTRACT(EPOCH FROM (ending_time - starting_time)) / 60)::int + 1440) % 1440 AS duration_min,
                        CASE WHEN price ~ '^[£ ]*[0-9]+([.][0-9]+)?[ ]*$'
                             THEN regexp_replace(price, '[£ ]', '', 'g')::numeric END AS quote
                    FROM public.{sport}
                    WHERE last_refreshed >= :refreshed_since AND spaces > 0
                      AND spaces_unit = 'court'
                      AND date > CAST(:now_london AS date)
                      AND date <= CAST(:now_london AS date) + 7
                ) quotes
                WHERE quote >= 0 AND duration_min > 0
                GROUP BY composite_key, dow, starting_time, duration_min
            )
            INSERT INTO public.daily_price_snapshot AS p
                (sport, composite_key, observed_on, dow, starting_time,
                 duration_min, price_per_hour, observed_at, days_ahead)
            SELECT :sport, f.composite_key, f.observed_on, f.dow, f.starting_time,
                   f.duration_min, f.price_per_hour, :now_london, f.days_ahead
            FROM fresh f
            LEFT JOIN public.daily_price_snapshot d
              ON d.sport = :sport
             AND d.composite_key = f.composite_key
             AND d.observed_on = f.observed_on
             AND d.dow = f.dow
             AND d.starting_time = f.starting_time
             AND d.duration_min = f.duration_min
            -- Today's row is rewritten only when the quote moved.
            WHERE d.sport IS NULL
               OR d.price_per_hour IS DISTINCT FROM f.price_per_hour
               OR d.days_ahead IS DISTINCT FROM f.days_ahead
            ON CONFLICT (sport, composite_key, observed_on, dow, starting_time, duration_min)
            DO UPDATE SET price_per_hour = EXCLUDED.price_per_hour,
                          observed_at = EXCLUDED.observed_at, days_ahead = EXCLUDED.days_ahead
        """), dict(sport=sport, now_london=now_london, refreshed_since=refreshed_since))
        session.execute(text(
            "DELETE FROM public.daily_price_snapshot WHERE sport = :sport AND observed_on < :cutoff"
        ), dict(sport=sport, cutoff=now_london.date() - timedelta(days=PRICE_HISTORY_RETENTION_DAYS)))
        result = session.execute(
            statement,
            dict(
                sport=sport,
                now_london=now_london,
                refreshed_since=refreshed_since,
                heartbeat_cutoff=now_london - SLOT_HISTORY_HEARTBEAT,
                booking_cutoff_until=now_london + BOOKING_CUTOFF,
                always_write_until=now_london + SLOT_HISTORY_ALWAYS_WRITE_BEFORE_START,
            ),
        )
        session.execute(
            retention,
            dict(sport=sport, cutoff=now_london - timedelta(days=SLOT_HISTORY_RETENTION_DAYS)),
        )
        session.commit()
    logging.success(f"Wrote {result.rowcount} new or changed {sport} slots to slot_history")


def delete_past_slots(TableForLoading: sqlmodel.main.SQLModelMetaclass) -> int:
    """Housekeeping: delete slots whose date has already passed.

    The crawl window only ever moves forward and search/display surface only
    future slots (starting_time > NOW()), so past-date rows are pure dead weight.
    Without this, each day the date that ages out of the crawl window is never
    touched again and lingers forever, so the table grows unbounded. Padel — the
    highest-volume sport — hit the DB size limit within ~2 weeks (over half its
    rows were past-date orphans). Runs every pipeline for every sport.
    """
    with Session(engine) as session:
        result = session.exec(
            delete(TableForLoading).where(TableForLoading.date < date.today())
        )
        session.commit()
        logging.info(
            f"Housekeeping: deleted {result.rowcount} past-date rows from {TableForLoading.__tablename__}"
        )
        return result.rowcount


if __name__ == "__main__":
    logging.info("Database being initialised, cache deleted and mappings reloaded")
    initialize_db_and_tables(engine)
