from datetime import datetime, date, timezone
from typing import Dict

from sportscanner.crawlers.parsers.core.schemas import (
    AdditionalRequestMetadata,
    RequestDetailsWithMetadata,
)
from sportscanner.storage.postgres.tables import SportsVenue

AVAILABILITY_ENDPOINT = (
    "https://caching.everyoneactive.com/aws/api/activity/availability"
)
AUTHENTICATION_KEY = "M0bi1eProB00king$"


def build_availability_request(
    sports_venue: SportsVenue,
    fetch_date: date,
    activity_id: str,
    category: str,
    price: str,
    estimate_price: bool = True,
) -> RequestDetailsWithMetadata:
    """One availability request for a venue/date/activityId.

    Every Everyone Active sport hits the same endpoint with the same header and
    only differs in which activityId it maps a venue slug to.
    """
    from_utc, to_utc = get_utc_timestamps(fetch_date)
    url = (
        f"{AVAILABILITY_ENDPOINT}?toUTC={to_utc}&activityId={activity_id}"
        f"&fromUTC={from_utc}&locale=en_GB"
    )
    headers: Dict = {
        "Host": "caching.everyoneactive.com",
        "AuthenticationKey": AUTHENTICATION_KEY,
    }
    return RequestDetailsWithMetadata(
        url=url,
        headers=headers,
        payload={},
        token=None,
        cookies=None,
        metadata=AdditionalRequestMetadata(
            category=category,
            date=fetch_date,
            price=price,
            estimate_price=estimate_price,
            booking_url=f"https://www.everyoneactive.com/centre/{sports_venue.slug}/",
            sportsCentre=sports_venue,
        ),
    )


def extend_to(request: RequestDetailsWithMetadata, last_date: date) -> None:
    """Make a one-day request cover every day up to `last_date`.

    The endpoint takes any time range and answers two weeks with the same slots
    as fourteen one-day requests.
    """
    _, first_end = get_utc_timestamps(request.metadata.date)
    _, last_end = get_utc_timestamps(last_date)
    request.url = request.url.replace(f"toUTC={first_end}", f"toUTC={last_end}")


def get_utc_timestamps(date_obj: date):
    """
    Convert a given Python date object to fromUTC and toUTC values.

    :param date_obj: date, a Python date object
    :return: tuple (fromUTC, toUTC)
    """
    from_utc = int(
        datetime.combine(date_obj, datetime.min.time(), tzinfo=timezone.utc).timestamp()
    )
    to_utc = int(
        datetime.combine(date_obj, datetime.max.time(), tzinfo=timezone.utc).timestamp()
    )

    return from_utc, to_utc


def convert_sUTC_to_datetime(sUTC):
    return datetime.utcfromtimestamp(sUTC).strftime(
        "%Y-%m-%d"
    ), datetime.utcfromtimestamp(sUTC).strftime("%H:%M")


if __name__ == "__main__":
    # Example usage
    sUTC_values = [1740902400, 1740906000, 1740909600]
    converted_dates = [convert_sUTC_to_datetime(s) for s in sUTC_values]

    # Example usage
    date_str = "19-08-2025"
    date = datetime.strptime(date_str, "%d-%m-%Y").date()
    from_utc, to_utc = get_utc_timestamps(date)
    print(f"fromUTC: {from_utc}, toUTC: {to_utc}")

    print(converted_dates)
