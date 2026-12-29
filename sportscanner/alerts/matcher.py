"""Finds newly opened courts for each alert and sends them.

Runs every few minutes inside the API process (see `run_forever`), because that
sees every crawler's writes and needs no extra schedule. One pass is a handful
of indexed reads, and none at all while nobody has an active alert.
"""

import secrets
import time as clock
from collections import defaultdict
from datetime import datetime, time, timedelta
from typing import List, Optional

from sqlalchemy import text
from sqlmodel import Session, select

from sportscanner.alerts import channels, emails
from sportscanner.alerts.models import (
    AlertDelivery, AlertMessage, AlertSeen, CourtAlert, PushSubscription,
    ensure_tables, now_london,
)
from sportscanner.logger import logging
from sportscanner.members_only import members_only_keys
from sportscanner.variables import settings

SPORTS = ("badminton", "squash", "pickleball", "padel", "tennis")
_RUN_LOCK_KEY = 0x5C0A14

# A court whose data is older than this may already be gone, so it is not
# announced. Two hours covers the slowest regular crawl.
MAX_DATA_AGE = timedelta(hours=2)
# Too late to travel to.
MIN_NOTICE = timedelta(minutes=45)
# A slot that keeps flipping is usually the booking site misreporting it.
MAX_REOPENED = 3
MIN_GAP = timedelta(minutes=30)
MAX_INSTANT_PER_DAY = 4
COURTS_PER_EMAIL = 6
QUIET_FROM, QUIET_UNTIL = time(22, 0), time(7, 0)

# Table names cannot be bound, so `sport` must come from SPORTS.
# A venue matches by key when the alert names venues, otherwise by distance.
_OPEN_COURTS = """
    SELECT a.id AS alert_id, s.composite_key, s.date, s.starting_time, s.ending_time,
           s.starts_at, max(s.price) AS price, max(s.booking_url) AS booking_url,
           max(s.last_refreshed) AS last_refreshed, v.venue_name, d.miles
    FROM public.court_alert a
    CROSS JOIN LATERAL jsonb_to_recordset(a.windows)
        AS w(day int, "start" time, "end" time)
    JOIN public.sportsvenue v
      ON (a.venue_keys IS NOT NULL AND v.composite_key = ANY(a.venue_keys))
      OR (a.venue_keys IS NULL
          AND NOT v.composite_key = ANY(:members_only)
          AND abs(v.latitude - a.latitude) < a.radius_miles / 69.0
          AND abs(v.longitude - a.longitude)
              < a.radius_miles / (69.0 * cos(radians(a.latitude))))
    CROSS JOIN LATERAL (SELECT 3959 * 2 * asin(sqrt(
        power(sin(radians(v.latitude - a.latitude) / 2), 2)
        + cos(radians(a.latitude)) * cos(radians(v.latitude))
          * power(sin(radians(v.longitude - a.longitude) / 2), 2))) AS miles) d
    JOIN public.{sport} s
      ON s.composite_key = v.composite_key AND s.spaces > 0
     AND s.date >= CAST(:now AS date)
     AND (a.on_date IS NULL OR s.date = a.on_date)
     AND EXTRACT(ISODOW FROM s.date) = w.day
     AND s.starting_time >= w."start" AND s.ending_time <= w."end"
     AND s.ending_time > s.starting_time
    WHERE a.id = ANY(:alert_ids)
      AND s.starts_at > :earliest
      AND s.spaces_unit = 'court'
      AND (a.venue_keys IS NOT NULL OR d.miles <= a.radius_miles)
    GROUP BY a.id, s.composite_key, s.date, s.starting_time, s.ending_time,
             s.starts_at, v.venue_name, d.miles
    ORDER BY s.starts_at, d.miles NULLS LAST
"""

_FORGET_CLOSED = """
    DELETE FROM public.alert_seen e
    USING public.court_alert a
    WHERE a.id = e.alert_id AND a.sport = :sport
      AND NOT EXISTS (
          SELECT 1 FROM public.{sport} s
          WHERE s.composite_key = e.composite_key AND s.date = e.date
            AND s.starting_time = e.starting_time AND s.ending_time = e.ending_time
            AND s.spaces > 0)
"""


def _key(row) -> tuple:
    return (row.composite_key, row.date, row.starting_time, row.ending_time)


def _open_courts(session: Session, sport: str, alert_ids: List[str], now: datetime) -> dict:
    assert sport in SPORTS
    rows = session.execute(
        text(_OPEN_COURTS.format(sport=sport)),
        {"alert_ids": alert_ids, "now": now, "earliest": now + MIN_NOTICE,
         "members_only": members_only_keys()},
    ).all()
    by_alert = defaultdict(list)
    for row in rows:
        by_alert[row.alert_id].append(row)
    return by_alert


def _is_flapping(session: Session, sport: str, row) -> bool:
    reopened = session.execute(
        text("""SELECT reopened FROM public.slot_history
                WHERE sport = :sport AND composite_key = :key AND date = :date
                  AND starting_time = :start AND ending_time = :end"""),
        {"sport": sport, "key": row.composite_key, "date": row.date,
         "start": row.starting_time, "end": row.ending_time},
    ).scalar()
    return (reopened or 0) > MAX_REOPENED


def _remember(session: Session, alert_id: str, rows) -> None:
    for row in rows:
        session.execute(
            text("""INSERT INTO public.alert_seen
                    (alert_id, composite_key, date, starting_time, ending_time)
                    VALUES (:alert, :key, :date, :start, :end) ON CONFLICT DO NOTHING"""),
            {"alert": alert_id, "key": row.composite_key, "date": row.date,
             "start": row.starting_time, "end": row.ending_time},
        )


def baseline(session: Session, alert: CourtAlert, now: Optional[datetime] = None) -> None:
    """Record what is open right now without announcing it."""
    now = now or now_london()
    _remember(session, alert.id, _open_courts(session, alert.sport, [alert.id], now)[alert.id])
    alert.baselined_at = now
    session.add(alert)


def emails_left_today(session: Session, now: datetime) -> int:
    sent = session.execute(
        text("SELECT count(*) FROM public.alert_message WHERE sent_at >= :day"),
        {"day": now.replace(hour=0, minute=0, second=0, microsecond=0)},
    ).scalar_one()
    return settings.ALERTS_DAILY_EMAIL_LIMIT - sent


def deliver(session: Session, to: str, alert_id: Optional[str], kind: str, email, now: datetime) -> bool:
    """Send one email and log it. False when the daily limit is used up."""
    if emails_left_today(session, now) <= 0:
        logging.warning("Alert email limit reached for today")
        return False
    channels.send_email(to, email.subject, email.html, email.text, email.unsubscribe_url)
    session.add(AlertMessage(
        id=secrets.token_hex(12), email=to, alert_id=alert_id, kind=kind, sent_at=now,
    ))
    return True


def _push(session: Session, alert: CourtAlert, email, url: str) -> None:
    if not channels.push_enabled():
        return
    for sub in session.exec(select(PushSubscription).where(PushSubscription.email == alert.email)).all():
        alive = channels.send_push(sub.endpoint, sub.p256dh, sub.auth, {
            "title": email.subject,
            "body": alert.label,
            "url": url,
        })
        if not alive:
            session.delete(sub)


def _send_courts(session: Session, alert: CourtAlert, rows, kind: str, now: datetime) -> bool:
    listed = rows[:COURTS_PER_EMAIL]
    courts, deliveries = [], []
    for row in listed:
        delivery = AlertDelivery(
            id=secrets.token_hex(12), alert_id=alert.id, kind=kind,
            composite_key=row.composite_key, date=row.date,
            starting_time=row.starting_time, ending_time=row.ending_time,
            booking_url=row.booking_url, sent_at=now,
        )
        deliveries.append(delivery)
        courts.append({
            "delivery_id": delivery.id, "venue": row.venue_name, "date": row.date,
            "start": row.starting_time, "end": row.ending_time,
            # "~" marks an estimate; an alert should not quote one.
            "price": row.price if row.price and row.price[0] in "£0123456789" else None,
            "distance": row.miles if alert.venue_keys is None else None,
        })
    first_day = min(row.date for row in listed)
    url = emails.results_url(alert.sport, alert.label, alert.postcode, alert.venue_keys, first_day)
    email = emails.courts_email(
        alert.id, alert.label, alert.sport, courts, kind == "weekly", len(rows) - len(listed), url,
    )
    if not deliver(session, alert.email, alert.id, kind, email, now):
        return False
    session.add_all(deliveries)
    if kind == "instant":
        _push(session, alert, email, url)
    if alert.analytics:
        channels.track("Alert Sent", alert.email, {
            "kind": kind, "sport": alert.sport, "courts": len(rows),
        })
    return True


def _last_sent(session: Session, alert_id: str, kind: str) -> List[datetime]:
    return list(session.exec(
        select(AlertMessage.sent_at)
        .where(AlertMessage.alert_id == alert_id, AlertMessage.kind == kind)
        .order_by(AlertMessage.sent_at.desc()).limit(MAX_INSTANT_PER_DAY)
    ).all())


def _instant(session: Session, alert: CourtAlert, rows, now: datetime) -> None:
    if QUIET_FROM <= now.time() or now.time() < QUIET_UNTIL:
        return  # not remembered, so still-open courts go out in the morning
    sent = _last_sent(session, alert.id, "instant")
    if sent and now - sent[0] < MIN_GAP:
        return
    if len(sent) == MAX_INSTANT_PER_DAY and sent[-1].date() == now.date():
        return
    known = {_key(row) for row in session.exec(select(AlertSeen).where(AlertSeen.alert_id == alert.id)).all()}
    fresh = [r for r in rows if _key(r) not in known and now - r.last_refreshed <= MAX_DATA_AGE]
    steady = [r for r in fresh if not _is_flapping(session, alert.sport, r)]
    if not steady or _send_courts(session, alert, steady, "instant", now):
        _remember(session, alert.id, fresh)


def _weekly(session: Session, alert: CourtAlert, rows, now: datetime) -> None:
    if now.isoweekday() != 7 or not time(17, 0) <= now.time() < QUIET_FROM:
        return
    sent = _last_sent(session, alert.id, "weekly")
    if sent and now - sent[0] < timedelta(days=5):
        return
    week = [r for r in rows if r.date <= now.date() + timedelta(days=7) and now - r.last_refreshed <= MAX_DATA_AGE]
    if not week:
        return
    # One court per day first, so the email covers the week, not just Monday.
    first_of_day, rest, days = [], [], set()
    for row in week:
        (rest if row.date in days else first_of_day).append(row)
        days.add(row.date)
    _send_courts(session, alert, first_of_day + rest, "weekly", now)


def _followups(session: Session, now: datetime) -> None:
    """The morning after someone opened a court link, ask how it went, once."""
    if not time(10, 0) <= now.time() < time(20, 0):
        return
    rows = session.execute(text("""
        SELECT DISTINCT ON (d.alert_id) d.id, d.alert_id, d.date, d.starting_time,
               a.email, a.label, a.sport, v.venue_name
        FROM public.alert_delivery d
        JOIN public.court_alert a ON a.id = d.alert_id AND a.status = 'active'
        JOIN public.sportsvenue v ON v.composite_key = d.composite_key
        WHERE d.clicked_at IS NOT NULL AND d.clicked_at < :today
          AND d.clicked_at > CAST(:today AS timestamp) - interval '2 days'
          AND d.outcome IS NULL AND d.followup_at IS NULL
          AND NOT EXISTS (SELECT 1 FROM public.alert_message m
                          WHERE m.alert_id = d.alert_id AND m.kind = 'followup'
                            AND m.sent_at > CAST(:today AS timestamp) - interval '7 days')
        ORDER BY d.alert_id, d.clicked_at DESC
    """), {"today": now.replace(hour=0, minute=0, second=0, microsecond=0)}).all()
    for row in rows:
        email = emails.followup_email(
            row.alert_id, row.label, row.venue_name,
            f"{emails.day_label(row.date)}, {emails.clock_label(row.starting_time)}", row.id, row.sport,
        )
        try:
            if deliver(session, row.email, row.alert_id, "followup", email, now):
                session.execute(
                    text("UPDATE public.alert_delivery SET followup_at = :now WHERE id = :id"),
                    {"now": now, "id": row.id},
                )
            session.commit()
        except Exception as exc:
            session.rollback()
            logging.error(f"Follow-up {row.alert_id} failed: {exc!r}")


def _tidy(session: Session, now: datetime) -> None:
    day = now.date()
    session.execute(text("DELETE FROM public.alert_seen WHERE date < :day"), {"day": day})
    # Finished one-off alerts and addresses nobody confirmed are not kept.
    session.execute(text(
        "DELETE FROM public.court_alert WHERE on_date < CAST(:day AS date) - 7 "
        "OR (status = 'pending' AND created_at < CAST(:day AS date) - 7)"
    ), {"day": day})
    for table in ("alert_message", "alert_delivery"):
        session.execute(text(
            f"DELETE FROM public.{table} WHERE sent_at < CAST(:day AS date) - 90"
        ), {"day": day})
    session.commit()


def run_once(engine, now: Optional[datetime] = None) -> int:
    """One pass over every active alert. Returns how many were checked."""
    now = now or now_london()
    with engine.connect() as conn:
        # During a deploy the old and new instance overlap; only one may send.
        if not conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": _RUN_LOCK_KEY}).scalar():
            return 0
        # The lock belongs to the connection and survives this commit. Without it
        # the session's commits would only be savepoints inside this transaction.
        conn.commit()
        try:
            with Session(bind=conn) as session:
                _tidy(session, now)
                alerts = session.exec(select(CourtAlert).where(CourtAlert.status == "active")).all()
                by_sport = defaultdict(list)
                for alert in alerts:
                    if alert.on_date is None or alert.on_date >= now.date():
                        by_sport[alert.sport].append(alert)
                for sport, group in by_sport.items():
                    session.execute(text(_FORGET_CLOSED.format(sport=sport)), {"sport": sport})
                    session.commit()
                    ids = [alert.id for alert in group]
                    courts = _open_courts(session, sport, ids, now)
                    for alert_id in ids:
                        try:
                            alert = session.get(CourtAlert, alert_id)
                            if alert is None or alert.status != "active":
                                continue
                            if alert.baselined_at is None:
                                _remember(session, alert.id, courts[alert_id])
                                alert.baselined_at = now
                                session.add(alert)
                            elif alert.instant:
                                _instant(session, alert, courts[alert_id], now)
                            if alert.weekly:
                                _weekly(session, alert, courts[alert_id], now)
                            session.commit()
                        except Exception as exc:
                            # Nothing was remembered, so the next pass retries.
                            session.rollback()
                            logging.error(f"Alert {alert_id} failed: {exc!r}")
                _followups(session, now)
                return len(alerts)
        finally:
            conn.rollback()
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _RUN_LOCK_KEY})
            conn.commit()


def run_forever(engine) -> None:
    """Background loop started with the API. Never raises."""
    while True:
        try:
            ensure_tables(engine)
            break
        except Exception as exc:
            logging.error(f"Alert tables not ready: {exc!r}")
            clock.sleep(60)
    if not channels.email_enabled():
        logging.info("Court alerts are off: RESEND_API_KEY is not set")
        return
    while True:
        try:
            started = clock.perf_counter()
            checked = run_once(engine)
            if checked:
                logging.info(f"Checked {checked} court alert(s) in {clock.perf_counter() - started:.1f}s")
        except Exception as exc:
            logging.error(f"Alert pass failed: {exc!r}")
        clock.sleep(settings.ALERTS_POLL_SECONDS)
