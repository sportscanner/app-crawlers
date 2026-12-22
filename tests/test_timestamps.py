import os
import subprocess
import sys
from datetime import date, datetime

from sportscanner.api.routers.health.schema import VenueAvailability
from sportscanner.api.routers.notifications.schemas import NotificationOut


def test_last_refreshed_carries_the_uk_offset_in_winter_and_summer():
    def sent(refreshed):
        return VenueAvailability(
            venue_name="x", date=date(2026, 12, 22), latest_refresh=refreshed
        ).model_dump(mode="json")["latest_refresh"]

    assert datetime.fromisoformat(sent(datetime(2026, 12, 22, 1, 38))).isoformat() == "2026-12-22T01:38:00+00:00"
    assert datetime.fromisoformat(sent(datetime(2026, 7, 1, 13, 0))).isoformat() == "2026-07-01T13:00:00+01:00"


def test_notifications_are_sent_as_utc():
    when = datetime(2026, 7, 1, 12, 0)
    sent = NotificationOut(
        id="1", title="t", message="m", active=True, created_at=when, updated_at=when
    ).model_dump(mode="json")
    assert sent["created_at"] == "2026-07-01T12:00:00Z"
    assert sent["acknowledged_at"] is None


def test_every_process_uses_the_uk_clock_whatever_the_machine_is_set_to():
    code = (
        "import sportscanner, datetime as d, zoneinfo as z;"
        "uk = d.datetime.now(z.ZoneInfo('Europe/London')).replace(tzinfo=None);"
        "print(abs((d.datetime.now() - uk).total_seconds()) < 5)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, "TZ": "Asia/Qatar"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "True"
