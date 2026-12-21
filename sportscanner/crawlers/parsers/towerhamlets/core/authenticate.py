import time
from typing import Optional

from playwright.sync_api import sync_playwright

from sportscanner.logger import logging

BOOKING_PAGE_URL = "https://towerhamletscouncil.gladstonego.cloud/book"
LOGIN_ATTEMPTS = 2
PAGE_TIMEOUT_MS = 30_000
COOKIE_WAIT_SECONDS = 15


def _read_jwt_from_booking_page() -> Optional[str]:
    """Opens the booking page and waits for its script to set the Jwt cookie."""
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True, args=["--ignore-certificate-errors"]
        )
        try:
            page = browser.new_page(ignore_https_errors=True)
            # Only the cookie matters, so do not wait for every image and
            # third-party script to finish loading.
            page.goto(
                BOOKING_PAGE_URL,
                wait_until="domcontentloaded",
                timeout=PAGE_TIMEOUT_MS,
            )
            deadline = time.monotonic() + COOKIE_WAIT_SECONDS
            while time.monotonic() < deadline:
                for cookie in page.context.cookies():
                    if cookie["name"].lower() == "jwt":
                        return cookie["value"]
                page.wait_for_timeout(500)
            return None
        finally:
            browser.close()


def get_authorization_token() -> Optional[str]:
    """Returns the token needed by the BeWell API, or None if login fails.

    Never raises: this runs before the badminton pipeline has saved anything, so
    an exception here would discard every other provider's results.
    """
    for attempt in range(1, LOGIN_ATTEMPTS + 1):
        try:
            token = _read_jwt_from_booking_page()
            if token:
                logging.success("Extracted JWT cookie for TowerHamlets website")
                return token
            reason = "JWT cookie not found"
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}"
        logging.warning(
            f"TowerHamlets login attempt {attempt}/{LOGIN_ATTEMPTS} failed: {reason}"
        )
    logging.error("TowerHamlets login failed")
    return None


if __name__ == "__main__":
    print("Token received" if get_authorization_token() else "No token")
