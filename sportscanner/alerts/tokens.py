"""Signed links for people without an account.

A token is `<id>.<signature>`. Manage tokens are only ever sent to the alert's
own address (or shown to its signed-in owner), so holding one proves access.
"""

import hashlib
import hmac
from typing import Optional

from sportscanner.variables import settings


def _signature(purpose: str, value: str) -> str:
    return hmac.new(
        settings.JWT_SECRET.encode(), f"{purpose}:{value}".encode(), hashlib.sha256
    ).hexdigest()[:40]


def sign(purpose: str, value: str) -> str:
    return f"{value}.{_signature(purpose, value)}"


def verify(purpose: str, token: Optional[str]) -> Optional[str]:
    """The signed value, or None when the token is missing or wrong."""
    value, _, signature = (token or "").rpartition(".")
    if not value or not hmac.compare_digest(
        signature.encode(), _signature(purpose, value).encode()
    ):
        return None
    return value
