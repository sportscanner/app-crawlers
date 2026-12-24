"""Outgoing channels: email through Resend, browser push through VAPID, and
opt-in product analytics. Each is off until its key is configured."""

import json
from typing import Optional
from urllib.parse import urlparse

import httpx

from sportscanner.logger import logging
from sportscanner.variables import settings

# The server posts to an address the browser supplies, so only real push
# services are accepted.
_PUSH_HOSTS = (
    "fcm.googleapis.com",
    ".push.services.mozilla.com",
    ".push.apple.com",
    ".notify.windows.com",
)


def email_enabled() -> bool:
    return bool(settings.RESEND_API_KEY)


def push_enabled() -> bool:
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def send_email(to: str, subject: str, html: str, text: str, unsubscribe_url: Optional[str] = None) -> None:
    """Raises on failure so the caller can retry on its next pass."""
    message = {
        "from": settings.ALERTS_FROM_EMAIL,
        "to": [to],
        "subject": subject,
        "html": html,
        "text": text,
    }
    if settings.ALERTS_REPLY_TO:
        message["reply_to"] = settings.ALERTS_REPLY_TO
    if unsubscribe_url:
        message["headers"] = {
            "List-Unsubscribe": f"<{unsubscribe_url}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        }
    response = httpx.post(
        "https://api.resend.com/emails",
        headers={"Authorization": f"Bearer {settings.RESEND_API_KEY}"},
        json=message,
        timeout=15,
    )
    if response.status_code >= 300:
        # Never log the address or body.
        raise RuntimeError(f"email provider answered {response.status_code}")


def is_push_endpoint(endpoint: str) -> bool:
    url = urlparse(endpoint)
    host = url.hostname or ""
    return url.scheme == "https" and url.port in (None, 443) and any(
        host == allowed or (allowed.startswith(".") and host.endswith(allowed))
        for allowed in _PUSH_HOSTS
    )


def send_push(endpoint: str, p256dh: str, auth: str, payload: dict) -> bool:
    """False when the browser has dropped the subscription."""
    from pywebpush import WebPushException, webpush

    try:
        webpush(
            subscription_info={"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}},
            data=json.dumps(payload),
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims={"sub": f"mailto:{settings.ALERTS_REPLY_TO}"},
            ttl=3600,
            timeout=10,
        )
    except WebPushException as exc:
        status = getattr(exc.response, "status_code", None)
        if status in (404, 410):
            return False
        logging.warning(f"Push not delivered: {status}")
    return True


def track(event: str, email: str, properties: dict) -> None:
    """Server-side product event. Only call for people who accepted analytics."""
    if not settings.MIXPANEL_TOKEN:
        return
    try:
        httpx.post(
            f"{settings.MIXPANEL_API_HOST}/track",
            json=[{
                "event": event,
                "properties": {"token": settings.MIXPANEL_TOKEN, "distinct_id": email, "source": "api", **properties},
            }],
            timeout=5,
        )
    except httpx.HTTPError as exc:
        logging.warning(f"Analytics event not sent: {type(exc).__name__}")
