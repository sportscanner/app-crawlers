"""A shared shortlist: pick a few courts, send the link, friends vote.

No account needed: the website sends an id for the browser, or one derived from the
account when signed in, so one person has one vote on every device. Ids are never
returned. The link is unguessable, everything shown about a court comes from
our own tables, and the list with its votes is deleted after the last court.
"""

import secrets
from datetime import date, datetime, time, timedelta
from typing import List, Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlmodel import Session, select

import sportscanner.storage.postgres.database as db
from sportscanner.alerts.models import Shortlist, ShortlistVote, now_london
from sportscanner.api.routers.core.schemas import SportscannerSupportedSports

router = APIRouter()
MAX_VOTERS = 30


class CourtRef(BaseModel):
    sport: SportscannerSupportedSports
    composite_key: str = Field(max_length=16)
    date: date
    start: time
    end: time


class ShortlistIn(BaseModel):
    courts: List[CourtRef] = Field(min_length=1, max_length=6)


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
        SELECT v.venue_name, v.address, max(s.price) AS price, max(s.booking_url) AS booking_url,
               bool_or(s.spaces > 0) AS open, max(s.last_refreshed) AS checked
        FROM public.{SportscannerSupportedSports(court["sport"]).value} s
        JOIN public.sportsvenue v ON v.composite_key = s.composite_key
        WHERE s.composite_key = :key AND s.date = :date
          AND s.starting_time = :start AND s.ending_time = :end
        GROUP BY v.venue_name, v.address
    """), {"key": court["composite_key"], "date": court["date"],
           "start": court["start"], "end": court["end"]}).first()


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
            items.append({**item, "venue": row.venue_name, "address": row.address})
            last = max(last, starts_at)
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
        courts.append({
            **item, "open": bool(row and row.open and upcoming),
            "price": row.price if row else None,
            "booking_url": row.booking_url if row else None,
            "voters": [v.name for v in votes if index in v.picks],
        })
    mine = next((v for v in votes if voter_id and v.voter_id == voter_id), None)
    return {
        "id": shortlist.id, "courts": courts, "none_suit": [v.name for v in votes if not v.picks],
        "votes": len(votes), "mine": {"name": mine.name, "picks": mine.picks} if mine else None,
    }


@router.get("/{shortlist_id}")
def get_shortlist(shortlist_id: str, x_voter_id: Optional[str] = Header(default=None)) -> dict:
    with Session(db.engine) as session:
        return _output(session, _get(session, shortlist_id), x_voter_id)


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
