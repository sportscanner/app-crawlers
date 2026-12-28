"""Court alerts. Works without an account: the signed link in each email is the
login for that address. See docs/alerts.md."""

import secrets
import threading
import time as clock
from collections import defaultdict, deque
from typing import List, Optional
from urllib.parse import urlencode

from fastapi import APIRouter, Header, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import func, text
from sqlmodel import Session, select
from starlette.concurrency import run_in_threadpool

import sportscanner.storage.postgres.database as db
from sportscanner.alerts import channels, emails, matcher
from sportscanner.alerts.models import (
    AlertDelivery, AlertSeen, CourtAlert, PushSubscription, now_london,
)
from sportscanner.alerts.tokens import verify
from sportscanner.api.routers.alerts.schemas import (
    AlertCreated, AlertIn, AlertOut, AlertPatch, OutcomeIn, PushIn,
)
from sportscanner.api.routers.venues.utils import geocode_postcode, postcode_coordinates
from sportscanner.core.kinde.auth import get_kinde_access_token, get_kinde_user_details
from sportscanner.logger import logging
from sportscanner.storage.postgres.tables import SportsVenue
from sportscanner.variables import settings

router = APIRouter()

MAX_ALERTS_PER_EMAIL = 10
MAX_PENDING_PER_EMAIL = 3
_CREATES_PER_HOUR = 10
_recent: dict = defaultdict(deque)
_recent_lock = threading.Lock()


def _limit_by_ip(request: Request) -> None:
    """Confirmation emails go to whatever address is typed, so one visitor may
    only trigger a few. Per process, which is enough on a single instance."""
    ip = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (
        request.client.host if request.client else "unknown"
    )
    now = clock.monotonic()
    with _recent_lock:
        if len(_recent) > 5000:
            _recent.clear()
        times = _recent[ip]
        while times and now - times[0] > 3600:
            times.popleft()
        if len(times) >= _CREATES_PER_HOUR:
            raise HTTPException(429, "Too many alerts created. Try again in an hour.")
        times.append(now)


def _account_email(authorization: str) -> str:
    details = get_kinde_user_details(get_kinde_access_token(refresh_token=authorization))
    email = (details.get("preferred_email") or "").strip().lower()
    if not email:
        raise HTTPException(400, "This account has no email address")
    return email


def _owner(session: Session, authorization: Optional[str], token: Optional[str]) -> str:
    """The email address the caller has proved they control."""
    if token:
        alert = session.get(CourtAlert, verify("manage", token) or "")
        if alert is None:
            raise HTTPException(401, "This link no longer works")
        return alert.email
    if authorization:
        return _account_email(authorization)
    raise HTTPException(401, "Sign in or use the link in your email")


def _owned_alert(session: Session, alert_id: str, email: str) -> CourtAlert:
    alert = session.get(CourtAlert, alert_id)
    if alert is None or alert.email != email:
        raise HTTPException(404, "Alert not found")
    return alert


def _require_enabled() -> None:
    if not channels.email_enabled():
        raise HTTPException(503, "Court alerts are not available yet")


@router.get("/status")
def alerts_status() -> dict:
    """What the website may offer."""
    push = channels.push_enabled() and channels.email_enabled()
    return {
        "enabled": channels.email_enabled(),
        "push_public_key": settings.VAPID_PUBLIC_KEY if push else None,
    }


@router.post("/", response_model=AlertCreated, status_code=201)
async def create_alert(body: AlertIn, request: Request, authorization: Optional[str] = Header(default=None)):
    _require_enabled()
    _limit_by_ip(request)
    latitude = longitude = None
    if body.venue_keys is None:
        try:
            coordinates = postcode_coordinates(await geocode_postcode(body.postcode))
        except Exception:
            raise HTTPException(503, "Could not look up that postcode. Try again shortly.")
        if coordinates is None:
            raise HTTPException(400, "That is not a valid UK postcode")
        longitude, latitude = coordinates
    return await run_in_threadpool(_create, body, authorization, latitude, longitude)


def _create(body: AlertIn, authorization: Optional[str], latitude, longitude) -> AlertCreated:
    signed_in = bool(authorization)
    email = _account_email(authorization) if signed_in else (body.email or "").strip().lower()
    if not email:
        raise HTTPException(422, "Enter an email address")
    now = now_london()
    with Session(db.engine) as session:
        # Serialise per address so two taps cannot pass the limits together.
        session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:e))"), {"e": email})
        existing = session.exec(select(CourtAlert).where(CourtAlert.email == email)).all()
        pending = [a for a in existing if a.status == "pending"]
        if signed_in and len(existing) >= MAX_ALERTS_PER_EMAIL:
            raise HTTPException(409, f"You can have up to {MAX_ALERTS_PER_EMAIL} alerts. Delete one first.")
        if not signed_in and (len(pending) >= MAX_PENDING_PER_EMAIL or len(existing) >= MAX_ALERTS_PER_EMAIL):
            # Same answer as a normal request, so nobody can probe an address.
            return AlertCreated(status="pending")
        label = body.label.strip()
        if body.venue_keys:
            venues = session.exec(select(SportsVenue).where(SportsVenue.composite_key.in_(body.venue_keys))).all()
            if len(venues) != len(set(body.venue_keys)):
                raise HTTPException(400, "Unknown venue")
            # Names come from us: this text is emailed to an unconfirmed address.
            label = venues[0].venue_name if len(venues) == 1 else f"{len(venues)} venues"
        else:
            label = body.postcode.upper() if not signed_in else (label or body.postcode.upper())
        alert = CourtAlert(
            id=secrets.token_hex(12), email=email, sport=body.sport.value, label=label[:60],
            postcode=body.postcode, latitude=latitude, longitude=longitude,
            radius_miles=body.radius_miles, venue_keys=body.venue_keys,
            windows=[w.model_dump(mode="json") for w in body.windows],
            on_date=body.on_date, instant=body.instant, weekly=body.weekly,
            status="active" if signed_in else "pending", analytics=body.analytics,
            created_at=now, confirmed_at=now if signed_in else None,
        )
        session.add(alert)
        session.flush()
        if signed_in:
            matcher.baseline(session, alert, now)
        else:
            try:
                sent = matcher.deliver(
                    session, email, alert.id, "confirm",
                    emails.confirm_email(alert.id, f"{alert.sport} near {alert.label}" if not body.venue_keys else f"{alert.sport} at {alert.label}"),
                    now,
                )
            except Exception as exc:
                logging.error(f"Confirmation email failed: {exc!r}")
                sent = False
            if not sent:
                raise HTTPException(503, "We could not send the confirmation email. Try again later.")
        session.commit()
        return AlertCreated(status="active" if signed_in else "pending")


@router.get("/", response_model=List[AlertOut])
def list_alerts(authorization: Optional[str] = Header(default=None), x_alert_token: Optional[str] = Header(default=None)):
    with Session(db.engine) as session:
        email = _owner(session, authorization, x_alert_token)
        rows = session.exec(
            select(CourtAlert).where(CourtAlert.email == email).order_by(CourtAlert.created_at.desc())
        ).all()
        return [AlertOut(**row.model_dump(include=set(AlertOut.model_fields))) for row in rows]


@router.post("/confirm", response_model=AlertOut)
def confirm_alert(x_alert_token: str = Header(...)):
    with Session(db.engine) as session:
        email = _owner(session, None, x_alert_token)
        alert = _owned_alert(session, verify("manage", x_alert_token), email)
        if alert.status == "pending":
            alert.status, alert.confirmed_at = "active", now_london()
            matcher.baseline(session, alert)
            session.commit()
            session.refresh(alert)
        return AlertOut(**alert.model_dump(include=set(AlertOut.model_fields)))


@router.patch("/{alert_id}", response_model=AlertOut)
def update_alert(alert_id: str, body: AlertPatch, authorization: Optional[str] = Header(default=None), x_alert_token: Optional[str] = Header(default=None)):
    with Session(db.engine) as session:
        alert = _owned_alert(session, alert_id, _owner(session, authorization, x_alert_token))
        changes = body.model_dump(exclude_none=True)
        if not changes.get("instant", alert.instant) and not changes.get("weekly", alert.weekly):
            raise HTTPException(422, "Keep one kind of email on, or pause the alert")
        resumed = changes.get("status") == "active" and alert.status != "active"
        for field, value in changes.items():
            setattr(alert, field, value)
        if resumed:
            # Do not announce everything that opened while it was paused.
            alert.confirmed_at = alert.confirmed_at or now_london()
            matcher.baseline(session, alert)
        session.add(alert)
        session.commit()
        session.refresh(alert)
        return AlertOut(**alert.model_dump(include=set(AlertOut.model_fields)))


def _delete_rows(session: Session, alert: CourtAlert) -> None:
    for table in ("alert_seen", "alert_delivery"):
        session.execute(text(f"DELETE FROM public.{table} WHERE alert_id = :id"), {"id": alert.id})
    session.delete(alert)
    session.flush()
    left = session.exec(select(func.count()).select_from(CourtAlert).where(CourtAlert.email == alert.email)).one()
    if left == 0:
        # Last alert gone: keep nothing about this address except today's count.
        session.execute(text("DELETE FROM public.push_subscription WHERE email = :e"), {"e": alert.email})
        session.execute(text("UPDATE public.alert_message SET email = '' WHERE email = :e"), {"e": alert.email})


@router.delete("/{alert_id}", status_code=204)
def delete_alert(alert_id: str, authorization: Optional[str] = Header(default=None), x_alert_token: Optional[str] = Header(default=None)):
    with Session(db.engine) as session:
        _delete_rows(session, _owned_alert(session, alert_id, _owner(session, authorization, x_alert_token)))
        session.commit()
    return Response(status_code=204)


@router.post("/unsubscribe/{token}", status_code=200)
def one_click_unsubscribe(token: str) -> dict:
    """The mail app's own unsubscribe button (RFC 8058). POST only, because mail
    scanners open GET links."""
    with Session(db.engine) as session:
        alert = session.get(CourtAlert, verify("manage", token) or "")
        if alert is not None and alert.status == "active":
            alert.status = "paused"
            session.add(alert)
            session.commit()
    return {"status": "paused"}


@router.get("/unsubscribe/{token}")
def unsubscribe_page(token: str):
    return RedirectResponse(f"{settings.WEBSITE_URL}/alerts#{urlencode({'t': token})}", 302)


@router.get("/go/{token}")
def open_court(token: str):
    """Link in an alert email: record the visit, then go to the venue's page.
    The address comes from our own table, never from the link."""
    with Session(db.engine) as session:
        delivery = session.get(AlertDelivery, verify("go", token) or "")
        if delivery is None:
            return RedirectResponse(settings.WEBSITE_URL, 302)
        alert = session.get(CourtAlert, delivery.alert_id)
        target = delivery.booking_url or f"{settings.WEBSITE_URL}/venue/{delivery.composite_key}"
        if delivery.clicked_at is None:
            delivery.clicked_at = now_london()
            session.add(delivery)
            session.commit()
            if alert is not None and alert.analytics:
                threading.Thread(target=channels.track, daemon=True, args=(
                    "Alert Clicked", alert.email, {"sport": alert.sport, "kind": delivery.kind},
                )).start()
    return RedirectResponse(target, 302)


@router.post("/outcome", status_code=204)
def record_outcome(body: OutcomeIn):
    with Session(db.engine) as session:
        delivery = session.get(AlertDelivery, verify("go", body.delivery) or "")
        if delivery is None:
            raise HTTPException(404, "Link not recognised")
        delivery.outcome = body.outcome
        session.add(delivery)
        session.commit()
    return Response(status_code=204)


@router.post("/push", status_code=204)
def add_push(body: PushIn, authorization: Optional[str] = Header(default=None), x_alert_token: Optional[str] = Header(default=None)):
    if not channels.push_enabled():
        raise HTTPException(503, "Browser notifications are not available yet")
    if not channels.is_push_endpoint(body.endpoint):
        raise HTTPException(400, "Unsupported push service")
    with Session(db.engine) as session:
        email = _owner(session, authorization, x_alert_token)
        session.merge(PushSubscription(
            endpoint=body.endpoint, email=email, p256dh=body.keys.p256dh,
            auth=body.keys.auth, created_at=now_london(),
        ))
        session.commit()
    return Response(status_code=204)
