"""A shared shortlist: pick a few courts and send the link to a group chat.

The group answers there with a letter, which is the court's place in the list. The
link shows what is still open, and which one was booked. Older links also had votes.

No account needed: the website sends an id for the browser, or one derived from the
account when signed in, so one person has one vote on every device. Ids are never
returned. The link is unguessable, everything shown about a court comes from
our own tables, and the list with its votes is deleted after the last court.
"""

import secrets
from datetime import date, datetime, time, timedelta
from typing import List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlmodel import Session, select

import sportscanner.storage.postgres.database as db
from sportscanner.alerts.models import Shortlist, ShortlistVote, now_london
from sportscanner.api.routers.core.schemas import SportscannerSupportedSports
from sportscanner.api.routers.games.endpoints import GAMES_ORGANISATIONS
from sportscanner.members_only import members_only_keys
from sportscanner.open_data import credit

router = APIRouter()
MAX_VOTERS = 30
# A court that has gone is replaced by one this near, in miles.
CLOSEST_WITHIN = 3


class CourtRef(BaseModel):
    sport: SportscannerSupportedSports
    composite_key: str = Field(max_length=16)
    date: date
    start: time
    end: time


class ShortlistIn(BaseModel):
    courts: List[CourtRef] = Field(min_length=1, max_length=6)
    # Refuse courts that have gone. Not for telling a group about a court that was
    # just booked, which is gone for that very reason.
    must_be_open: bool = False


class BookedIn(BaseModel):
    index: int = Field(ge=0, le=5)


class VoteIn(BaseModel):
    voter_id: str = Field(min_length=8, max_length=64)
    # A vote the same person made in this browser before signing in.
    replaces: Optional[str] = Field(default=None, min_length=8, max_length=64)
    name: str = Field(min_length=1, max_length=24)
    # Indexes of the courts that suit them; empty means none do.
    picks: List[int] = Field(max_length=6)

    @field_validator("name")
    @classmethod
    def _clean(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Enter a name")
        return value


def _live(session: Session, court: dict):
    return session.execute(text(f"""
        SELECT v.venue_name, v.address, v.organisation, v.organisation_website, v.slug, max(s.price) AS price, max(s.booking_url) AS booking_url,
               bool_or(s.spaces > 0) AS open, max(s.last_refreshed) AS checked,
               -- Some venues list places in a session, not courts: never call those courts.
               -- Capacity 1 is a single court, or a hall where only "some court is free" is known.
               max(s.spaces) FILTER (WHERE s.spaces_unit = 'court' AND s.capacity IS DISTINCT FROM 1) AS courts_open
        FROM public.{SportscannerSupportedSports(court["sport"]).value} s
        JOIN public.sportsvenue v ON v.composite_key = s.composite_key
        WHERE s.composite_key = :key AND s.date = :date
          AND s.starting_time = :start AND s.ending_time = :end
        GROUP BY v.venue_name, v.address, v.organisation, v.organisation_website, v.slug
    """), {"key": court["composite_key"], "date": court["date"],
           "start": court["start"], "end": court["end"]}).first()


def _uk(moment: Optional[datetime]) -> Optional[str]:
    """Stored times are UK wall-clock; sent with their offset so any browser reads them right."""
    return moment.replace(tzinfo=ZoneInfo("Europe/London")).isoformat() if moment else None


def _history(session: Session, court: dict, live, is_open: bool) -> dict:
    """What our own checks saw of one slot, so a group can see why it is open or gone.

    A slot goes between two checks, so there is a last time it was open and a first
    time it was not, never an exact moment. `slot_history` skips checks that saw
    nothing new, so `last_open` can be up to 90 minutes before the true last one."""
    row = session.execute(text("""
        SELECT first_seen, first_spaces, last_available_at, sold_out_at, reopened
        FROM public.slot_history
        WHERE sport = :sport AND composite_key = :key AND date = :date
          AND starting_time = :start AND ending_time = :end
    """), {"sport": court["sport"], "key": court["composite_key"], "date": court["date"],
           "start": court["start"], "end": court["end"]}).first()
    gone = None
    if not is_open:
        # The slot table is saved moments before its history, so the history may still say open.
        gone = (row and row.sold_out_at) or (live and row and row.last_available_at and live.checked) or None
    return {
        "first_seen": _uk(row.first_seen) if row else None,
        "first_open": bool(row and row.first_spaces > 0),
        "last_open": _uk(row.last_available_at) if row else None,
        "gone": _uk(gone),
        "reopened": row.reopened if row else 0,
    }


def _closest(session: Session, court: dict, listed: list, now: datetime) -> Optional[dict]:
    """The open court most like one that has gone, and not already on the list: near its time first, then at the
    same venue or close by. Half an hour's shift is worth about as much as a venue
    change plus three miles."""
    sport = SportscannerSupportedSports(court["sport"]).value
    row = session.execute(text(f"""
        SELECT s.composite_key, v.venue_name, v.address, v.organisation, v.organisation_website, v.slug, s.starting_time, s.ending_time,
               max(s.price) AS price, max(s.booking_url) AS booking_url
        FROM public.sportsvenue home
        CROSS JOIN LATERAL (
            SELECT o.composite_key, o.venue_name, o.address, o.organisation, o.organisation_website, o.slug,
                   3959 * 2 * asin(sqrt(
                     power(sin(radians(o.latitude - home.latitude) / 2), 2)
                     + cos(radians(home.latitude)) * cos(radians(o.latitude))
                       * power(sin(radians(o.longitude - home.longitude) / 2), 2))) AS miles
            FROM public.sportsvenue o WHERE :sport = ANY(o.sports) AND NOT o.organisation = ANY(:games)
              AND (NOT o.composite_key = ANY(:members_only) OR o.composite_key = home.composite_key)
        ) v
        JOIN public.{sport} s ON s.composite_key = v.composite_key
        WHERE home.composite_key = :key AND v.miles <= :within
          AND s.date = :date AND s.spaces > 0 AND s.starts_at > :now
          AND NOT (s.composite_key || to_char(s.starting_time, 'HH24:MI:SS')) = ANY(:listed)
        GROUP BY s.composite_key, v.venue_name, v.address, v.organisation, v.organisation_website, v.slug, v.miles, home.composite_key, s.starting_time, s.ending_time
        ORDER BY abs(extract(epoch FROM s.starting_time - CAST(:start AS time))) / 60
                 + CASE WHEN s.composite_key = home.composite_key THEN 0 ELSE 15 + 5 * v.miles END,
                 s.starting_time
        LIMIT 1
    """), {"sport": sport, "key": court["composite_key"], "within": CLOSEST_WITHIN, "date": court["date"],
           "start": court["start"], "now": now, "games": list(GAMES_ORGANISATIONS),
           "members_only": members_only_keys(),
           "listed": [f"{c['composite_key']}{c['start']}" for c in listed if c["date"] == court["date"]]}).first()
    if row is None:
        return None
    return {
        "sport": sport, "composite_key": row.composite_key, "venue": row.venue_name, "address": row.address,
        "date": court["date"], "start": f"{row.starting_time:%H:%M:%S}", "end": f"{row.ending_time:%H:%M:%S}",
        "price": row.price, "booking_url": row.booking_url,
        "source": credit(row.organisation, row.organisation_website, row.slug),
    }


@router.post("/", status_code=201)
def create_shortlist(body: ShortlistIn) -> dict:
    now = now_london()
    with Session(db.engine) as session:
        items, last = [], now
        for court in body.courts:
            item = court.model_dump(mode="json")
            starts_at = datetime.combine(court.date, court.start)
            if starts_at < now or starts_at > now + timedelta(days=60):
                raise HTTPException(400, "One of those courts is no longer available")
            row = _live(session, item)
            if row is None:
                raise HTTPException(400, "One of those courts is no longer available")
            if body.must_be_open and not row.open:
                raise HTTPException(409, f"{court.start:%H:%M} at {row.venue_name} has just gone. Pick another time.")
            items.append({**item, "venue": row.venue_name, "address": row.address, "courts_open_then": row.courts_open})
            last = max(last, starts_at)
        # The picture, the page and the replies all go by this order: A, B, C.
        items.sort(key=lambda item: (item["date"], item["start"], item["venue"]))
        for table, column in (("shortlist_vote", "shortlist_id"), ("shortlist", "id")):
            session.execute(text(
                f"DELETE FROM public.{table} WHERE {column} IN "
                "(SELECT id FROM public.shortlist WHERE expires_at < :now)"
            ), {"now": now})
        shortlist = Shortlist(
            id=secrets.token_urlsafe(9), items=items, created_at=now,
            expires_at=last + timedelta(days=2),
        )
        session.add(shortlist)
        session.commit()
        return {"id": shortlist.id}


def _get(session: Session, shortlist_id: str) -> Shortlist:
    shortlist = session.get(Shortlist, shortlist_id)
    if shortlist is None or shortlist.expires_at < now_london():
        raise HTTPException(404, "This shortlist has ended")
    return shortlist


def _output(session: Session, shortlist: Shortlist, voter_id: Optional[str] = None) -> dict:
    votes = session.exec(
        select(ShortlistVote).where(ShortlistVote.shortlist_id == shortlist.id).order_by(ShortlistVote.voted_at)
    ).all()
    now = now_london()
    courts = []
    for index, item in enumerate(shortlist.items):
        row = _live(session, item)
        upcoming = datetime.combine(date.fromisoformat(item["date"]), time.fromisoformat(item["start"])) > now
        is_open = bool(row and row.open and upcoming)
        taken = any(other.get("booked") for other in shortlist.items)
        courts.append({
            **item, "open": is_open, "booked": bool(item.get("booked")), "started": not upcoming,
            "checked": _uk(row.checked) if row else None,
            "courts_open": row.courts_open if row and is_open else None,
            # Once play starts the venue stops listing the slot, which is not the same as gone.
            "history": _history(session, item, row, bool(row and row.open) or not upcoming),
            "closest": None if is_open or taken or not upcoming else _closest(session, item, shortlist.items, now),
            "price": row.price if row else None,
            "booking_url": row.booking_url if row else None,
            "source": credit(row.organisation, row.organisation_website, row.slug) if row else None,
            "voters": [v.name for v in votes if index in v.picks],
        })
    mine = next((v for v in votes if voter_id and v.voter_id == voter_id), None)
    return {
        "id": shortlist.id, "created_at": _uk(shortlist.created_at), "courts": courts, "none_suit": [v.name for v in votes if not v.picks],
        "votes": len(votes), "mine": {"name": mine.name, "picks": mine.picks} if mine else None,
    }


@router.get("/{shortlist_id}")
def get_shortlist(shortlist_id: str, x_voter_id: Optional[str] = Header(default=None)) -> dict:
    with Session(db.engine) as session:
        return _output(session, _get(session, shortlist_id), x_voter_id)


@router.post("/{shortlist_id}/booked")
def mark_booked(shortlist_id: str, body: BookedIn) -> dict:
    """Someone in the group has the court. Anyone with the link may say so, and a
    later answer replaces an earlier one."""
    with Session(db.engine) as session:
        shortlist = _get(session, shortlist_id)
        if body.index >= len(shortlist.items):
            raise HTTPException(400, "Unknown court")
        shortlist.items = [
            {**{k: v for k, v in item.items() if k != "booked"}, **({"booked": True} if i == body.index else {})}
            for i, item in enumerate(shortlist.items)
        ]
        session.add(shortlist)
        session.commit()
        return _output(session, shortlist)


@router.post("/{shortlist_id}/votes")
def vote(shortlist_id: str, body: VoteIn) -> dict:
    with Session(db.engine) as session:
        shortlist = _get(session, shortlist_id)
        if any(pick not in range(len(shortlist.items)) for pick in body.picks):
            raise HTTPException(400, "Unknown court")
        if body.replaces and body.replaces != body.voter_id:
            session.execute(
                text("DELETE FROM public.shortlist_vote WHERE shortlist_id = :list AND voter_id = :voter"),
                {"list": shortlist_id, "voter": body.replaces},
            )
        voters = session.exec(select(ShortlistVote.voter_id).where(ShortlistVote.shortlist_id == shortlist_id)).all()
        if body.voter_id not in voters and len(voters) >= MAX_VOTERS:
            raise HTTPException(409, "This shortlist already has the most votes it can take")
        session.merge(ShortlistVote(
            shortlist_id=shortlist_id, voter_id=body.voter_id, name=body.name,
            picks=sorted(set(body.picks)), voted_at=now_london(),
        ))
        session.commit()
        return _output(session, shortlist, body.voter_id)
