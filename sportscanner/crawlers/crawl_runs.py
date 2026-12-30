"""A short record of each crawl run, kept for 30 days."""

from datetime import datetime, timedelta, timezone
from typing import List

from sqlalchemy import delete, inspect, select

from sportscanner.storage.postgres.tables import CrawlRun

KEEP_DAYS = 30


def record_run(engine, run: CrawlRun) -> None:
    """Save one run and drop the ones older than KEEP_DAYS."""
    table = CrawlRun.__table__
    table.create(bind=engine, checkfirst=True)
    cutoff = datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)
    with engine.begin() as conn:
        conn.execute(delete(table).where(table.c.started_at < cutoff))
        conn.execute(table.insert().values(**run.model_dump()))


def recent_runs(engine, provider: str, hours: int) -> List[dict]:
    """Runs of the last `hours`, newest first. Empty until the first run is saved."""
    table = CrawlRun.__table__
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    with engine.connect() as conn:
        if not inspect(conn).has_table(table.name, schema=table.schema):
            return []
        rows = conn.execute(
            select(table)
            .where(table.c.provider == provider, table.c.started_at >= since)
            .order_by(table.c.started_at.desc())
        ).mappings()
        return [dict(row) for row in rows]
