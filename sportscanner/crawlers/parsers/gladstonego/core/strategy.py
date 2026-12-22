"""Gladstone Go request strategies for the multi-tenant venues.

Reuses ``GladstoneGoResponseParserStrategy`` and the anonymous-JWT helper from
the Mytime Active adapter. The only difference is that the portal host, site id
and activity ids come from ``GLADSTONE_TENANTS`` instead of being hardcoded to
a single tenant, and the activity ids are selected per sport.

One request per activity id, not one request with all of a site's ids joined
together: tenants commonly list the same courts once per duration or price
variant ("Badminton 55min" and "Badminton 1hr 55mins", weekday and weekend
activities). The shared parser sums availability across whatever a single
response contains, so joining them would report the same court two or more
times. Separate requests also give each slot the booking deep link for the
activity it actually came from.

Badminton and pickleball add ``dateTo`` to the request: without it the endpoint
returns every future session for the site, which reaches 11 MB per response,
while a single day stays at 100 to 250 KB. Padel keeps its original
``dateFrom``-only URL so the existing padel rows are unchanged.
"""

from datetime import date
from typing import List, Optional

from sportscanner.crawlers.helpers import override
from sportscanner.crawlers.parsers.core.interfaces import AbstractRequestStrategy
from sportscanner.crawlers.parsers.core.schemas import (
    AdditionalRequestMetadata,
    RequestDetailsWithMetadata,
)
from sportscanner.crawlers.parsers.gladstonego.core.venues import (
    GLADSTONE_TENANTS,
)
from sportscanner.storage.postgres.tables import SportsVenue

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36"
)


class GladstoneGoTenantRequestStrategy(AbstractRequestStrategy):
    """Builds one availability request per activity id for one tenant site."""

    # Pin the response to the requested day (see module docstring).
    single_day_window: bool = True

    def __init__(self, category: str, sport: str):
        self.category = category
        self.sport = sport

    @override
    def generate_request_details(
        self, sports_venue: SportsVenue, fetch_date: date, token: Optional[str] = None
    ) -> List[RequestDetailsWithMetadata]:
        tenant = GLADSTONE_TENANTS.get(sports_venue.slug)
        if not tenant:
            return []
        activity_ids = tenant["activity_ids"].get(self.sport) or []
        if not activity_ids:
            return []
        headers = {
            "accept": "application/json",
            "user-agent": USER_AGENT,
            "x-use-sso": "1",
        }
        if token:
            headers["Cookie"] = f"Jwt={token}"

        requests: List[RequestDetailsWithMetadata] = []
        for activity_id in activity_ids:
            url = (
                f"https://{tenant['host']}/api/availability/V2/sessions"
                f"?siteIds={tenant['site_id']}"
                f"&activityIDs={activity_id}"
                f"&webBookableOnly=false"
                f"&dateFrom={fetch_date.isoformat()}"
            )
            if self.single_day_window:
                url += f"T00:00:00&dateTo={fetch_date.isoformat()}T23:59:59"
            requests.append(
                RequestDetailsWithMetadata(
                    url=url,
                    headers=headers,
                    payload={},
                    token=token,
                    cookies=None,
                    metadata=AdditionalRequestMetadata(
                        category=self.category,
                        date=fetch_date,
                        price="",
                        booking_url=(
                            f"https://{tenant['host']}/book/calendar/"
                            f"{activity_id}?activityDate={fetch_date.isoformat()}"
                        ),
                        sportsCentre=sports_venue,
                        provider_site_id=tenant["site_id"],
                    ),
                )
            )
        return requests


class GladstoneGoPadelRequestStrategy(GladstoneGoTenantRequestStrategy):
    single_day_window = False

    def __init__(self):
        super().__init__(category="Padel", sport="padel")


class GladstoneGoBadmintonRequestStrategy(GladstoneGoTenantRequestStrategy):
    def __init__(self):
        super().__init__(category="Badminton", sport="badminton")


class GladstoneGoPickleballRequestStrategy(GladstoneGoTenantRequestStrategy):
    def __init__(self):
        super().__init__(category="Pickleball", sport="pickleball")


class GladstoneGoSquashRequestStrategy(GladstoneGoTenantRequestStrategy):
    def __init__(self):
        super().__init__(category="Squash", sport="squash")
