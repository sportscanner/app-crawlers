"""
Playtomic strategy implementations.

tenant_id is a stable UUID assigned once when a club registers on Playtomic — it
never changes.  Rather than rediscovering it on every crawl run, the mapping is
hardcoded here.  When a new venue is added to venues.json, look up its tenant_id
once (e.g. from api.playtomic.io/v1/tenants) and add it to SLUG_TO_TENANT_ID.

The availability API returns slots in local venue time (UK time), so no timezone
conversion is needed.  Slots are aggregated by (start_time, duration) across
courts; `spaces` reflects the number of courts bookable at that time.

Booking URL note
----------------
The Playtomic API tenant_uid (stored as slug in venues.json) doesn't always match
the website URL.  Trailing dashes and triple-dash sequences in some tenant_uids
don't appear in the website URL.  _BOOKING_SLUG_OVERRIDES maps the API slug to
the correct website slug; None means no working public page exists for that venue.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time as _time
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Dict, FrozenSet, List, Optional, Tuple
from zoneinfo import ZoneInfo

import httpx
from curl_cffi.requests import AsyncSession as CurlAsyncSession

import sportscanner.storage.postgres.tables
from sportscanner.crawlers.anonymize.proxies import (
    get_with_proxy_fallback_on_403,
    next_impersonate_profile,
)
from sportscanner.crawlers.helpers import override
from sportscanner.crawlers.parsers.core.interfaces import (
    AbstractRequestStrategy,
    AbstractResponseParserStrategy,
)
from sportscanner.crawlers.parsers.core.schemas import (
    AdditionalRequestMetadata,
    RawResponseData,
    RequestDetailsWithMetadata,
    UnifiedParserSchema,
)
from sportscanner.crawlers.parsers.playtomic.core.schema import PlaytomicResource
from sportscanner.crawlers.parsers.utils import doubles_first_price
from sportscanner.logger import logging

PLAYTOMIC_ORGANISATION_WEBSITE = "https://playtomic.com"

_AVAILABILITY_API = "https://playtomic.com/api/clubs/availability"
PADEL_SPORT_ID = "PADEL"
# Confirmed live against a real dual-sport venue (Tennis England Club,
# tenant_id 2a31c6ce-b212-4448-abd2-b05a6bbde784): returns real, distinctly
# priced slots separate from that same venue's PADEL response.
TENNIS_SPORT_ID = "TENNIS"
# Confirmed live against Kensington Pickleball Club (Indoors & Outdoors),
# tenant_id 40805261-42ab-41b9-b35e-73bc5d4f299e: returns real, distinctly
# priced slots (£28/hr) separate from that venue's PADEL/other-sport responses.
PICKLEBALL_SPORT_ID = "PICKLEBALL"


class PlaytomicBlockedError(RuntimeError):
    """Every retry stage returned 403/429 for a Playtomic request.

    Callers that pace requests need to distinguish a real block from a normal
    empty availability response: an empty 200 means "no slots", while this
    error means "stop and back off".
    """


# Where the API tenant_uid differs from the website URL slug, list the correct
# website slug here.  None = no public booking page found for this venue.
_BOOKING_SLUG_OVERRIDES: Dict[str, Optional[str]] = {
    "padel-4-everyone---noak-hill": "padel4everyone-harold-hill-central-park",
    "the-padel-hub-n20-ltd": "the-padel-hub-n20-north-london",
    "brent-x": "social-sports-brent-cross",
    "wembley-padel": "social-sports-wembley",
    "padel-padel-eltham": "padel-padel-greenwich",
    "cpadel-cholmondeley-rackets-club": "cholmondeley-rackets-club",
}
# Note: newly added venues whose API tenant_uids match their public club-page
# slugs need no override.


def _booking_url(tenant_uid: str, slot_date: date, category: str = "Padel") -> Optional[str]:
    website_slug = _BOOKING_SLUG_OVERRIDES.get(tenant_uid, tenant_uid)
    if website_slug is None:
        return None
    url = f"{PLAYTOMIC_ORGANISATION_WEBSITE}/clubs/{website_slug}?date={slot_date.isoformat()}"
    # The club page opens on padel unless told otherwise, and only reads capitals.
    sport = category.upper()
    return url if sport == PADEL_SPORT_ID else f"{url}&sport={sport}"


_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "en-GB,en;q=0.9",
    "user-agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "sec-ch-ua": '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"macOS"',
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
}


# Stable mapping of venues.json slug (= Playtomic tenant_uid) → tenant_id (UUID).
# tenant_id never changes — add new venues here when they are added to venues.json.
SLUG_TO_TENANT_ID: Dict[str, str] = {
    "acorn-padel-club": "3a492c47-4e29-4473-af3c-82bca3e2e5a9",
    "padel-united-north-london-bushey": "6e193412-cb73-4529-b3b2-947dbdc1f19b",
    "house-of-racquet": "c9939cde-0056-416a-a080-d4d6751c573e",
    "hybrid-fitness-wimbledon": "e1c407e5-5362-4e38-adeb-834fd207f3eb",
    "the-hive-london": "4ab18f91-d6bb-440e-b890-4d5422a786fc",
    "padel-box-bermondsey": "a95b1ddd-ea5a-4516-86a8-cf3825ebe760",
    "georgians-padel": "7c3575d5-8285-4199-a9e1-961118269bfe",
    "barn-elms-sports-centre": "6e1734ed-38bd-42bf-a336-e0e2aa74d0e2",
    "the-108": "67d29714-a14b-4c66-9eaf-aade676be071",
    "brent-x": "f76ac01f-b201-4f26-af36-5dc0d550a5c5",
    "padel-tree-finchley": "29e2d319-bea5-4957-9196-cda1b9bccb92",
    "wembley-padel": "c583d30b-3381-418d-8d4d-73c2460de8c7",
    "the-padel-hub-n20-ltd": "7a6f7a17-5a73-4468-9329-56c901f1ceba",
    "boxx-padel": "c95356d5-4ec5-4b24-bf61-2c7396174d66",
    "catford-padel-collective": "d690fb50-37bf-4e3f-bb13-294282bc3552",
    "padel-tree-brentford": "9b5b1052-d193-4b6f-a813-ca7a55dd9592",
    "cw-padel-club": "69777c06-4f64-4788-b62f-d235362abbe8",
    "padel-and-coffee": "95bc71fb-6a16-4004-b7a8-59d24cfaf4a6",
    "s3-padel-sutton": "82c2a7fc-e943-45ed-9752-1116d37a818b",
    "s3-finchley-rd": "113065cd-202c-46e7-9ef4-a2af650983cf",
    "the-padel-hub-kt19-epsom": "04dd6b80-e488-4af3-b740-78704af847ef",
    "essendon-country-club-uk": "88f92dcc-342f-4852-b1b6-19b2276c3e0a",
    "padel-united-erith": "fbd1bfa1-a581-48fb-9592-7ec3ceac538c",
    "woodford-wells-club": "182340a7-6a14-4c18-b6e2-c47a9e8df267",
    "powerleague-romford": "fa87d0cb-5c08-4249-bc61-71c6d408abf7",
    "padel-4-everyone---noak-hill": "48991fdc-d2d4-415a-b9ab-c3c911083d80",
    "padel-tree-arkley": "3b16a151-703d-45cd-b164-0f8422b56f03",
    "purley-sports-club": "3bfdd0e1-b304-4779-8574-5270ac0d74fa",
    # Tennis venue (confirmed live: 9 tennis courts + 4 padel courts, sport_id=TENNIS
    # returns real, distinctly-priced slots from this same tenant_id).
    "open-jan-2025-tennis-england-club": "2a31c6ce-b212-4448-abd2-b05a6bbde784",
    # Added August 2026. tenant_ids read off each venue's public club page
    # (playtomic.com/clubs/{slug} embeds tenant_id in its booking links) and
    # verified anonymously against the availability API for a real date.
    # Padel Social Club - Paddington: 4 padel courts, ~£80/hr.
    "padel-social-club-paddington": "0cf8af2e-6122-4c75-8195-c5ab4de58922",
    # Pickleball-only venues (sport_id=PICKLEBALL, no PADEL/TENNIS response).
    # West London Pickleball Club: 4 courts, ~£20/hr.
    "west-london-pickleball-club": "2af6b5fa-0c25-414b-87ae-93032eea1084",
    # Kensington Pickleball Club (Indoors & Outdoors): ~£28/hr, indoor + outdoor.
    "kensington-pickleball-club-indoors-outdoors": "40805261-42ab-41b9-b35e-73bc5d4f299e",
    # Newly audited London venues (August 2026)
    # Racketeer: 13 padel courts + 1 pickleball court, Park Royal / Harlesden NW10.
    "racketeer": "549a1bc8-d63e-43d4-b632-5a313e299845",
    # Padel Pals Sydenham: 4 padel courts, Bell Green Retail Park SE26.
    "padel-pals": "774d4c71-f3fc-4640-9a0f-83434c14879c",
    # Bannatyne Grove Park: 3 padel courts, Marvels Lane SE12.
    "bannatyne-grove-park": "b064140d-3157-4c93-aed1-15afd7e5b993",
    # Bannatyne Chafford Hundred: 3 padel courts, Grays RM16.
    "bannatyne-chafford-hundred": "d1906935-630b-466f-b918-2861ec29f5a6",
    # Padel Play London: 3 padel courts, Hermitage Road / Finsbury Park N4.
    "padel-play-london": "70041e91-3274-4fe7-8490-b3c4ca4c9450",
    # Padel United Willesden: 1 padel court, Willesden Sports Centre NW10.
    "padel-united-willesden": "d95b0249-2c67-4bc0-8392-8ad405801dab",
    # Powerleague Watford: 4 padel courts, Queens School Bushey WD23.
    "powerleague-watford": "4fe8baeb-0201-4dfb-a2c8-126705a1a0ed",
    # Kensington Tennis Club - Holland Park Villas: 2 tennis courts W8.
    "kensington-tennis-club-holland-park-villas-indoors-outdoors": "17073a7b-e226-484a-82cf-d2ca0dab9751",
    # Kensington Tennis Club - King's Road: 1 tennis court SW10.
    "kensington-tennis-club-kings-road": "6e4e1447-5ed3-44ec-98c5-5a202e98e251",
    # Ezeepadel Weybridge: 4 padel courts, KT13.
    "ezeepadel-weybridge": "1eb90d21-84ba-4f46-b523-61dffef0739f",
    # Epping Golf Course: 1 padel court, CM16.
    "epping-golf-course": "b4f2b7d2-b93d-4117-8483-4b6162b95302",
    # UK-wide additions (October 2026): venues resolved from the public
    # UK padel inventory. tenant_ids read from each venue's public
    # playtomic.com/clubs/{slug} page and verified anonymously against the
    # availability API for a live date (423/432 returned court resources).
    "22-padel": "1d36c4dc-4114-475a-921c-bb1da58a5074",
    "ace-padel-club": "da10d793-57b1-4789-b04d-4ca45651efa9",
    "ace-padel-culcheth": "64dcc2e1-64b0-4628-8ab1-928cca3c8365",
    "ace-padel-lytham-st-annes": "59daebc0-ab7e-4dfb-a15a-9e0ef2de44e5",
    "ace-padel-milton": "85ce7924-87fe-4f18-9946-bccbdc8cc7fe",
    "ace-padel-stoke": "09009c91-0418-4ce8-9b41-42233523e286",
    "adlington-padel": "cffcc0b3-76d3-476c-9ea4-b9949bcaee02",
    "agri-padel": "f656b849-9d0f-4b27-a329-e007f5ddbdfd",
    "akebar-park": "fd1d3069-c209-432d-93a6-40f715e1f8ed",
    "alderney-tennis-and-padel-club": "511840e3-8912-4a65-802d-7251e2128764",
    "alsager-padel": "64cf46ac-1d58-4696-81c5-b9f76f4baa3b",
    "apex-padel-bury": "2d3c7cf2-cf85-44be-825c-ecfd709a422f",
    "atc-padel": "4feb9af7-79ce-4a44-b34e-f1b20336abac",
    "atmos-padel-chesterfield": "8e99c127-ce28-4397-939f-ca3597c930ac",
    "atmos-padel-darlington": "e4ac2c1f-0837-44f4-92a7-fd5414b804ef",
    "atmos-padel-lowther-gardens": "fe6026e7-4994-49e2-87f5-27316774a115",
    "atmos-padel-potters-bar": "a70c49ff-12b0-4266-83f7-6f19cc400494",
    "atmos-padel-south-shields": "9370e079-ea40-41a4-9545-09d68b727bf6",
    "atmos-padel-worthing": "5b809ed6-9116-411a-9d61-d4c67bf5a54a",
    "axclub": "c7d9ea23-5003-4243-8093-7b421872a588",
    "bannatyne-beechdown": "6942a98a-4a96-4077-a9ad-a9159d5a61d4",
    "bannatyne-ingleby-barwick": "176b4a7f-f8ac-4608-8ed5-e43ec5749818",
    "bannatyne-livingston": "2651b2b0-581b-4ab7-a35f-f350c8eff92f",
    "bannatyne-norwich": "c99778e3-378a-4f40-8909-1cd814111e20",
    "barnsgrove": "3121306a-ffd4-4c14-8bfd-f35f1bd80790",
    "barnsley-padel-club": "1f6de465-192a-4199-aed8-c5a77024baa4",
    "barons-fitness": "06fa0d3b-7c24-4fd9-b108-8488dc6d2671",
    "battersea-park-millennium-arena": "0e86011b-7857-4bc9-b594-9334047316a4",
    "belfast-boat-club-padel": "531604fb-4acc-41a4-923f-a308573c376f",
    "benton-hall-golf-country-club": "14edeb00-da05-4704-af88-da61aae3cf20",
    "border-padel-co": "a684b348-b21b-4ef6-8520-102f48179606",
    "border-padel-co-central": "aa4c3fc3-3e35-40bb-9b9f-b1546e7d77a7",
    "bounc": "3ef27a5d-a35a-474e-a588-12b5b20fe8c1",
    "bradshaws-padel": "44278dce-517a-448d-bbec-1ac9cc545936",
    "brakepoint-padel-club": "b0ef6008-1587-4cce-acb8-ccd796ca4a39",
    "brampton-heath-golf-and-padel": "6f0344f0-7631-411b-a4fe-e1231cc15554",
    "brandesburton-rackets-club": "e285988c-6e6f-4b50-aacc-fddb882a448a",
    "branston-golf-and-country-club": "80f9247d-9f59-4d81-9f5e-c7c15b06ed24",
    "bunsay-padel": "e1844eb4-a9fc-47dc-803e-a97ce0220700",
    "burnley-padel-club": "fab79489-d533-4dbf-b3ac-52d8c2150b8c",
    "carbon-padel-club": "49f2c02d-eb18-4ff6-ac15-998707103e74",
    "carbon-padel-club-rochdale": "41b98e8d-68f5-45d2-82ae-daae862611e2",
    "cardiff-house-of-sport": "59f3dc44-5c87-4491-829b-e10181ac6f0e",
    "casadelpadelmalton": "3f275403-bf26-4010-a07a-b0803d4f31fe",
    "castle-padel-club": "44ec05be-2f8c-474a-9ed9-2d6675dedbd1",
    "centre-court-padel": "35c5611d-7146-48f0-bc33-06b5f19be611",
    "chalk-padel": "1422f717-53f6-4498-bcf7-00ab7c3466d1",
    "chalke-valley-padel-club": "6aadb21d-5240-4278-b044-a9353a8d7d2b",
    "cheshire-padel-crewe-vagrants-sports-club": "805ef29e-4598-4bf3-b549-d5d5b7be6618",
    "chiltern-padel-club": "dc30f744-d0e6-405f-938f-8e824f2f4464",
    "city-padel-exeter": "3198f517-efdd-44ff-94cc-50dd13491da0",
    "city-padel-plymouth": "ff706ca4-f764-43e4-8832-461197b2b4a5",
    "city-padel-taunton": "82c6e8b1-6286-4b52-8f64-aea8869211a2",
    "clonoe-padel": "9047365e-f47d-4035-ab4d-7a1b8aae89c1",
    "club-de-padel-sheffield": "d90f3cd9-880f-4ff2-8aca-47e7ec8d0bd0",
    "core-padel-nuneaton": "be97d572-fcf4-4bfb-a4a4-2256f85b2008",
    "core-padel-tyseley": "5ef5f05e-bdad-4aa2-a29f-b3551ac5980c",
    "cotswold-padel-club": "583d5196-ae31-4cd8-b6d5-506e94a8ec19",
    "cottesmore-hotel-golf-and-country-club": "f855d0e1-4660-4ee9-8498-7fddcbeaf1d1",
    "court-de-padel-hull": "8504cf3f-8e85-479c-9406-1abd5c996d93",
    "court-de-padel-prestatyn": "a597e437-506c-4650-9c68-73922e52a158",
    "courtfit-padel-cobham": "ab23b3e4-b416-493a-9c4d-a113bb5740a2",
    "cross-court-padel": "388665a8-1a76-43e7-822e-ed7c515e610f",
    "cross-padel": "95a60171-171f-458a-83d1-a08e527cf4a7",
    "d1-padel": "d445b511-2469-4f86-b03d-91ff0451647c",
    "derbyshire-tennis-centre": "2f4df0f6-dcdf-4cc7-a52f-2c0491456e7b",
    "destination-padel-cheadle": "0f131b2a-6ee3-4d0a-9ac3-04309db24238",
    "destination-padel-northwich": "96d85b68-b8a1-43a0-a803-2a45ad4e4d6c",
    "destino-padel": "74a26272-1b5c-4994-8cf5-7450edfee42a",
    "deuce-padel-centre": "b812aac7-3b18-421e-be62-17d2945103b8",
    "dhm-padel": "d965d56c-3d95-4c61-8d81-98835988702c",
    "doddington-padel-courts": "0de3ed3a-8a48-4f44-9f44-446925275c8c",
    "draycote-hotel-padel-club": "dbd7edfe-c59a-4047-9c6c-d81e1239fda1",
    "driffield-padel-club": "c392145d-c0d5-4015-adc5-383dde9519cf",
    "driffield-padel-court": "09c6f9fe-288b-4b78-b2ca-a2b453934874",
    "dynamic-padel": "1fecae87-2b91-411b-a156-528b1f893fd9",
    "east-coast-padel": "7502a187-e166-4f96-aeb8-f1e58be58d69",
    "east-coast-padel-cleethorpes": "69d4501d-5c08-47a8-86c2-871a463db98c",
    "east-dorset-padel": "da25ad46-c6d2-4266-b9da-2a00863b1919",
    "eastbourne-padel-club": "8907d4f9-38fc-416e-a302-116dbab2dfea",
    "eaton-park-padel": "a3a0620a-f1d0-4f0f-aab0-b81aa1530c8e",
    "eixo-padel": "95887934-f304-4194-a732-f6b6b9915188",
    "encourt-padel-wellness": "fb272fc4-ae55-40c5-bec5-60b9bd63aa83",
    "esperpadel": "014ad116-de54-4c96-a26d-831d1cdd14c9",
    "everybody-padel-the-barony": "e101525e-44e4-4f03-83ed-27fc9f7aef14",
    "everybody-padel-wilmslow": "3bee2ee2-9b55-460f-a648-10145ae75c2d",
    "factory-padel-uk": "5f6636d8-d97c-4f82-8fa8-2a2e8004da9c",
    "flex-padel": "bae1d89d-b4b7-4441-95a7-6fd583abcb78",
    "forever-padel": "d9e83566-5042-40ac-912a-c68e601d6117",
    "foundry-padel-club": "c3dd8518-a10a-4665-8578-d75bbca68daa",
    "fr-padel": "fb01cb77-7d64-47f8-bede-d96f090a0f5e",
    "frodsham-padel-club": "10857bbe-a646-4a95-a761-b59f52e06c9c",
    "galgorm-castle": "ae82f05e-c799-4c23-90c0-c160e597b580",
    "gatwick-padel": "2b3554c6-9d9a-4472-9567-39f86d701531",
    "glass-padel-club": "5e91a282-8cd0-4b61-b1e8-f7187e396a74",
    "glossop-padel": "f1f70b05-4aba-4122-bf05-7885b8fb0cb2",
    "goat-haus": "cd866f00-a08d-460d-bf4c-c9ac93e139d6",
    "gotpadelclub": "04ef428f-e4a6-46a6-a99a-f20f2e70aa3b",
    "grace-dieu-padel": "0893c37b-8306-45d7-bedc-37db2dd9e195",
    "gsm-padel": "b8d79cdf-d8c7-4e2e-b3d4-4c2b0b05328a",
    "hampton-in-arden-sports-club": "594478a5-02d1-4572-a59b-7766efea2730",
    "harbour-padel-littlehampton": "78fd4b40-5944-4e33-a38a-be6afff63e9e",
    "harrogate-spa-tennis-centre": "d6d04c01-6101-455f-8968-8de9f75bf384",
    "hartford-tennis-club": "d5112ac7-bf6c-4d09-9d11-665aef11416a",
    "hascombe-farm": "618fb2da-0c0b-426b-9fd5-b3d8949cf922",
    "hastings-padel-freedom-leisure": "578f9021-98a6-479b-afc3-d8ac4a9d5b0b",
    "hatton-sports-club": "4186328f-8b51-4e61-b8ec-481a29983e11",
    "headlands-farm-padel-club": "b4ec1161-a27c-4318-9b90-a8b34cc6c3e0",
    "heart-of-padel": "30cee76c-1156-4547-acfd-8b070a6753ef",
    "henley-padel": "0b02ad06-c15f-4fa0-bfad-147f5d84b6c2",
    "hexham-tennis-club": "cd3bf519-a3c6-4882-9cb2-dcaf8ce2bcee",
    "hg5-padel": "1c8f9c71-40f3-4e5a-ac6f-ebc4638c2a55",
    "holcombe-brook-sports-club": "edc1a0c7-1343-4018-b156-e8a49c01b818",
    "house-of-padel-belfast": "14a123d1-7e2d-405f-b7d0-792ec110a6bf",
    "ignite-padel-chesire-oaks": "0ce0d36f-9d1e-4c59-971d-ab23d0c77da3",
    "ignite-padel-speke": "9bb1d698-6a9a-4f05-9d51-d152ed4616e4",
    "its-padel": "1ce660d3-a7a8-4919-b7cd-c7d608b59454",
    "jaxx-padel": "835f85fa-a51d-4a62-9ce3-c48e459bed3e",
    "just-padel-blackpool": "7a0ab011-dfc0-4cd5-af83-4631b7d8763c",
    "just-padel-bolton": "ce3bdf50-01a0-4b68-9ead-5cd1b83a224a",
    "just-padel-preston": "dc2e4b7e-c0c5-4d0c-a716-53477e016bbb",
    "just-play-padel": "24c1162b-732f-423b-a6bb-070763964436",
    "kingfisher-padel-club": "f16ea267-d166-4d6a-88ca-b579412c600e",
    "kip-and-nook-padel": "05ebc118-ffd9-463e-a34c-7efccbc39802",
    "korta": "7ea9f212-7cc0-427d-ba55-20eae4893ac7",
    "lacey-green-loosley-row-padel-tennis": "fbefee6e-829f-4e09-bc7b-67ea018aa143",
    "lake-y": "492064d5-26c1-4b7d-aa73-6dcd52cf16c9",
    "last-sun-dance-padel-club": "69546bad-2cd7-4cb1-bc78-1ac349063a8a",
    "lets-go-padel-ballyclare": "cdf59d2f-7b6f-4cae-8eb5-262a0a090777",
    "lets-go-padel-ballygawley": "25be6dfa-871f-4fc4-b5ea-e4edacc2adfd",
    "lets-go-padel-ballymoney": "c73d2d9d-1cc7-4b5e-a8c4-aa8a77b9ab26",
    "lets-go-padel-carryduff": "f740073c-7452-4ffc-965d-238db8d43092",
    "lets-go-padel-crumlin-road": "9e156443-7671-48ef-9d69-0133cacf32d6",
    "lets-go-padel-derry": "39c39bf4-9108-49d7-ad0d-cd4b24c8c2da",
    "lets-go-padel-lurgan": "0e4498bc-ccb2-4394-8022-85b38d69223d",
    "lets-go-padel-omagh": "dc10fb31-1d70-4bff-882e-c47d6d70b5ff",
    "lets-go-padel-shorts-east-belfast": "67b531f5-5bc3-4baf-91df-9dee1a419cfe",
    "life-leisure-grand-central": "807cf7e9-9024-492f-b667-1b1f5ff51c55",
    "life-leisure-houldsworth-village-stockport": "d1e55ec3-025d-4cb2-8163-896de91810ae",
    "louth-padel-co": "db75c79e-8f6b-4ae4-b1f6-1e76789b7cf4",
    "mad-swans-mendips": "f2f20ce3-a70c-4259-ab60-c90381e3cefa",
    "mad-swans-south-downs": "ac282413-1e8f-4de6-b4af-b6a891c1e774",
    "manchester-padel-club": "811ddf98-330d-4902-939d-b5a6f2e8ff38",
    "manor-padel-club": "bc996828-c136-4f66-80e3-510523b847c3",
    "manton-sports-club": "e6a90e2f-2aa5-4e36-a7f0-af934989189a",
    "maurice-chandler-sports-leisure-centre": "475a67b8-9ff2-4ba4-a9a9-bad26f42f65e",
    "mickleover-padel-club": "6f55ff03-610d-4a1f-8058-50cd333376b0",
    "midfield-padel-wellness-centre": "94193940-d635-4a94-b0b1-e56c6567468a",
    "moorwood-padel": "21f4f377-2110-4a4b-95f9-bcd39edf16b5",
    "neighbourhood-padel": "2389141a-e433-4ce4-9c84-ad7db30ef14b",
    "neo-padel-gainsborough": "8672aa2a-eb55-4137-b3bc-132f087a2cb2",
    "nexo-padel": "dbc31ce4-c018-40bb-81cf-1b17430e3fb1",
    "northampton-county-lawn-tennis-club": "bcb8346f-c37a-41da-a024-c2cb8fa9e6a9",
    "on-padel-t1-golf-sports-village": "6a5ea6f6-bc7c-420f-9995-1d477b4963e4",
    "optimum-padel": "5d3d374a-958f-4012-83b0-afaedcb750f0",
    "overstone-padel": "3e9492bc-8d9b-4c3d-a169-7ba420ad5e15",
    "oxton-padel": "d7f9b060-de6c-44c4-ba9c-76a44ca131ff",
    "oxygen-padel": "c5560a67-b957-4013-98e7-64daf463251f",
    "padall-haverhill": "037b1c61-6f1c-4731-9367-2149e41e4141",
    "padel-16": "fcfe1ced-41fd-4d21-b4cb-7c0521a72665",
    "padel-18": "02298856-98b5-4fc3-b564-bf2a81b31fb5",
    "padel-500": "a8b6307a-181c-4478-9002-374eee97d860",
    "padel-54": "0e339a49-7fc6-49b0-b4b7-44165dc0a8d7",
    "padel-7-club": "8d0a1ae3-b178-41f3-96cd-aa99518c9833",
    "padel-at-cnw-golf-academy": "07185285-5fc7-4d1b-b44a-c58344112f01",
    "padel-at-cotswolds-hotel-spa": "e8f09e94-ca9f-402f-8c1a-49fa091e8a10",
    "padel-at-denham-grove": "d265b308-c4b0-4e43-914b-aa9954f69702",
    "padel-at-dunham-forest-golf-country-club": "8d30c300-199c-47b2-84d8-ef5908945896",
    "padel-at-floodbridge-farm": "4f2aa836-9427-4178-ac5b-f85ce59605dc",
    "padel-at-hartford-golf": "f9974b53-3c23-4157-b023-3b8ca39a5ee2",
    "padel-at-housedean": "369f2359-c143-45df-a78e-6f08d56cd153",
    "padel-at-the-toolroom": "0fcd857c-ac05-467f-9fc3-4991ab109d01",
    "padel-barn-at-crieff-hydro": "8cb1cdba-cee7-493c-a67c-4fdb19124ee3",
    "padel-bonito": "86ae97fd-b2c2-49f6-b511-7e1e97f289f4",
    "padel-boutique": "861b97eb-a18f-4930-a7cf-7ef4c9b4c163",
    "padel-central-partington": "c7ba711b-fc3c-400e-90c6-084d72e22584",
    "padel-chippenham": "0844b599-e79f-4ac5-83aa-a2b9d68e47e0",
    "padel-club-at-mytton": "278299a7-0bbb-4d72-ba0d-662f288d48b3",
    "padel-co": "a1453529-6046-4e7d-a77e-23046bf78842",
    "padel-court-club-newcastle": "3977c2b5-a86f-4a01-a9bb-17c37647d837",
    "padel-district-waltham-abbey": "5ccd5197-0083-411e-9e7f-de0a418c5b69",
    "padel-elite": "689d7cf8-1104-46b1-86c0-748c1f093cbd",
    "padel-inn-oldham": "e247e6fd-959e-479c-b64a-b8779dfcce8f",
    "padel-maidenhead": "2083cefd-b6a3-4bf9-b2a7-28a6ac704e25",
    "padel-master-doncaster": "eb0bce80-190c-4ea2-b967-ec9cc0106f8f",
    "padel-mk-milton-keynes": "e3acec99-d2e8-40bc-802e-afedaac78392",
    "padel-newark": "0aef2df3-1f73-43f3-a4d8-b07dc231dc7a",
    "padel-on-the-hill": "7d5cd08f-826f-4cf3-bdc7-e243db423f37",
    "padel-on-the-park": "8324bd81-1de0-4afa-970e-87ba581e4c64",
    "padel-padel-eltham": "60baf499-42ac-4dc6-8a55-4226a50697d2",
    "padel-pass-harpenden": "68df708a-501d-47ab-a3c2-c3547d4cb013",
    "padel-pass-luton": "c7554948-a4da-44dd-bb1c-86e8497e03b7",
    "padel-people-basingstoke": "ec4aa02a-15a6-4dad-b49b-dd75178f2eec",
    "padel-people-boston": "ae1d9547-c095-4932-8a0a-2c097946cae9",
    "padel-people-corsham": "2d7685dc-cbb2-40ae-8fb9-13d4e73b2e00",
    "padel-people-cricklade": "94b9a609-fbba-48b4-8c23-3a12fea9a923",
    "padel-people-sedlescombe": "0d841fc6-684d-4e9c-a502-a776014bdaf4",
    "padel-people-wimbledon": "4256b5d8-8d35-45bb-8c6d-e425afe94692",
    "padel-people-wimbourne": "3963c26e-1aac-4875-b014-944b574f4bf2",
    "padel-play-stratford-upon-avon": "8d6c55bf-457f-4975-a070-e022afc1ffe3",
    "padel-play-telford": "3c72e627-caa1-40c1-8382-49c196bd0041",
    "padel-play-worcester": "1025efc8-e777-4a9d-84d1-585daa8bafb3",
    "padel-powerhouse-burnham": "4d95d6f6-09a7-4e44-9291-f7ddc5b5624c",
    "padel-powerhouse-chesham": "b886b56b-1fde-4aab-89c2-6d836dcfaff7",
    "padel-republic": "01a87029-00a1-47f9-afb9-ef964c6170bb",
    "padel-rush-burton": "8494f61a-0f44-4696-9558-3247f0e8d780",
    "padel-shed-thirsk": "52f1102b-ab3c-4b36-8f01-91a4b2b9bc08",
    "padel-sheds-chester": "f4d88c7e-c349-46a9-bc50-ac01f7095a9a",
    "padel-social-club-earls-court": "1c97a3d1-ded7-4c4b-808e-8c37bb1b2a1f",
    "padel-social-club-the-o2": "9e79c4f9-3c2e-4fb8-a01f-ae514dc7e351",
    "padel-social-house": "9ce18ad4-f5b7-49cc-a0f9-2ccd48a8d496",
    "padel-squared": "7a7a1b62-1605-401e-a3f1-4fc55ab17d4f",
    "padel-studios-coventry": "5ca429ea-1e4e-4a46-920f-c3f21163a97c",
    "padel-tide-falmouth": "d287a1b5-126c-4527-82d0-fc822897356e",
    "padel-tree-harlow": "61cc76d9-45f3-495d-babd-516d3917d2b2",
    "padel-tree-hertfordshire": "0bbb54f0-8fa1-40a0-bf08-c2d821d2aab3",
    "padel-tree-peterborough": "ca670ec8-6cc7-41c1-9a2d-02aa37099922",
    "padel-tree-sutton-coldfield": "72433991-84aa-461c-8f10-59d47dd0c335",
    "padel-tree-whyteleafe": "3605b3f0-7987-40e6-81b9-53e08351c089",
    "padel-united-colchester": "c4704263-df22-468b-aeb6-ac5d1564ab36",
    "padel-united-dunmow": "e4e05642-91f0-42df-b088-f477c149cb3a",
    "padel-united-maldon": "ce373072-7575-4648-bb54-be40750796ba",
    "padel-united-plymouth": "b6271cdf-afe3-4956-86d5-e0975b45ff9c",
    "padel-united-saffron-walden": "5bc310cb-5961-4b2b-bf41-956727465fc6",
    "padel-united-stansted": "c2a85ce3-ec67-4f8d-a258-02ab25728c7b",
    "padel-united-the-wirral": "32109337-5db6-4b2a-b95f-07c3db54e625",
    "padel-united-torquay": "821e1bba-1e42-4825-a798-e7aa1249e306",
    "padel-up-knaresborough": "8a5c6a04-3326-4a99-8e63-b12ae1092dfb",
    "padel-up-mansfield": "6383e35e-fa9f-4fcb-8ae5-fdfd9d74d227",
    "padel-up-teesside": "e9a27b55-6133-44a8-865f-179bc9539b55",
    "padel-up-tyneside": "ee95d1af-5772-4ad7-8a9e-5666260ed390",
    "padel-warehouse-52": "dd7e3ef7-c45b-431b-b87c-163bfe2c8d5c",
    "padel-warehouse-52-tamworth": "37f0aeb9-8294-4581-8ed6-0a43203fe5d4",
    "padel-world-uk": "d0f59165-f8c1-4379-9e61-87c09cfd2887",
    "padel-xero-cannock": "b01ae613-ec8d-45ac-91e7-249e412b93b6",
    "padel-zest": "87cb3f01-c420-4ef5-b05a-cea4270962b9",
    "padelheim": "2a56b62a-d458-4a56-a9ce-0fdf66b10549",
    "padelhub-bs5-bristol": "6a5c7e43-29f2-42e9-8021-b3d2630f4df1",
    "padelpriv": "8f19617d-fd7d-4889-9590-aff42cfe000b",
    "padels-up": "7221a838-8a91-469f-bbcd-72b7d99d7385",
    "padelsphere": "e6bb3ffb-adfc-4d37-8173-7823ce9dc8a5",
    "padelstars-egham": "f27edc81-e439-4c3f-82bb-8fbea4eb25a5",
    "padelstars-stratford-upon-avon": "19ecab8c-9325-4584-b533-c563fcb44bd4",
    "park-padel-sports-club": "cfd7cedc-3c93-4bf3-a382-5fc03462b500",
    "park-view-padel": "a59ede24-1966-4bc4-bdc6-7be196d9cc2a",
    "peak-district-padel": "f1cfba0d-8f3f-4690-8c49-a8c7c45fbb44",
    "peak-padel-holmfirth": "f3a2fa43-7368-46a1-bde6-2300d1cc80e4",
    "pembrokeshire-padel": "7a336313-840d-4fba-b4bd-f220855164a0",
    "pendle-padel-club": "c186526d-b572-4475-83eb-52c71a572bda",
    "performance-padel": "e1118827-6e5c-4b5c-ac86-e4d204a5294b",
    "performance-padel-kendal": "5b1d4182-99c3-4fbe-802d-2c99aa5918b8",
    "picklepad-by-smeda-sports-ltd": "983df710-093e-4839-b3c7-2ce68cf46f93",
    "pickwick-cricket-padel-club": "f582c114-a29a-42ff-b27b-7d9baa4212ce",
    "pig-pen-padel": "8467cbc1-7026-43bd-9e13-e7651ab861d6",
    "pikuppadel": "8c39c0bd-cce0-4fa0-aa69-4bba00f70d6d",
    "pine-ridge-golf-club": "7ce31bab-07b9-4777-9cff-d61423998595",
    "platform-padel-amble": "e688a204-838d-4c1c-8664-24c2ffec061e",
    "play-padel-club-deal": "abe8c96f-df91-4673-a75f-a4a755dadbe9",
    "play-padel-grendon": "e61e0bcf-de4e-4bbe-a724-cb5d6742acdc",
    "play-padel-sheffield": "9e22e957-fffb-4509-a3cd-8ada63d8a10d",
    "play-pdl": "c85d42cc-d7fd-45d8-8a88-d7af4c2039a7",
    "pontyclun-padel": "6c4212ba-d08f-4515-8d1d-5aefeab19ee9",
    "pop-up-padel-trevear-farm": "b54fed17-bb65-4670-b7bd-af04670102ff",
    "poplars-padel": "cae31eeb-8c44-4c94-a243-cda33bd7509a",
    "porthcawl-padel": "5c57afa6-f00e-4a5a-b556-ae84f09b66fe",
    "poulton-padel-club": "be28bf16-d10c-42d1-b1e4-56d6522f5622",
    "powerhouse-padel": "7148eef5-c629-4992-8fc3-6030a900f2d5",
    "powerleague-birmingham": "3d893ef8-42ac-4835-8101-dbc329598f69",
    "powerleague-bolton": "32aecb65-d5d1-411b-bcbe-5a9dfa625a22",
    "powerleague-gateshead": "e159ef30-155a-4091-91ad-14ac97f8e310",
    "powerleague-mill-hill": "12338c4b-e078-4b3a-a50e-5568293183b3",
    "powerleague-milton-keynes": "55269de1-2357-46f6-9ec3-59b0edd9c6dc",
    "powerleague-paisley": "acf3e4a9-4136-4a1e-9829-730a4709abb2",
    "powerleague-portobello": "b3250997-600d-4c21-9a27-e7f6f3f78cdf",
    "powerleague-shoreditch": "2ab75436-9bb0-4e9c-9a6f-b12931a9ca4a",
    "powerleague-sighthill": "6106e15a-01c1-40d5-991a-8dd24a04d5a1",
    "powerleague-stoke-trentham-lakes": "de9f694e-6db4-4b4d-8add-49fbfe4ed0a7",
    "prees-cricket-and-recreation-club": "6804f2de-d174-49a5-b4c2-044dba3125f9",
    "prested-hall-health-club": "f517897c-3c0d-4d7c-86c7-c125f9d083fe",
    "project-padel-newcastle": "be103486-61ba-42fa-b440-7d410e9538f3",
    "pukka-padel-leeds": "745c6912-4914-45af-bda6-e8daf367aada",
    "pukkaa-padel-kidderminster": "ce2018c2-70a1-4015-8f58-d6fc6cf3b28e",
    "pure-padel-alderley-park": "078efe1d-26d9-4c70-9a89-d397e3c5c563",
    "pure-padel-darlington": "9fb4fa6c-423c-4688-bcc0-c134a3aefef7",
    "pure-padel-lightwater": "74909723-bcd9-4184-afbc-8244fdee1de5",
    "pure-padel-manchester": "0c489d33-19e1-495e-8cd2-59d9f1e42a24",
    "pure-padel-north-leeds": "1bb5a827-1dca-440c-88be-a4751903ab3d",
    "pure-padel-nottingham": "a7aea578-a29b-406b-b7fc-238444e2f666",
    "pure-padel-solihull": "b17450c7-fa89-40be-b158-587b48a9a2bd",
    "pure-padel-stockport": "1e515061-33a8-4d15-b818-c6d3af8bfa34",
    "pure-padel-york": "ae8feb3b-df9b-412c-a273-3102bdf31f78",
    "pure-swansea": "27fe83c1-35d5-47bb-9974-c8e2e2b20181",
    "purple-padel-club": "ab8eeb3e-078a-4ee2-8494-5d5bb0786b73",
    "quik-padel": "b4bd0a7d-6553-4e2c-97f7-e8f8a2915939",
    "racquet-club-24": "6a8ba427-c3c3-418d-80c9-d23ca452302b",
    "rally-yard": "10c7b9db-e84f-4db5-b664-90384e4aa1b3",
    "revolution-padel": "a975e6a8-8c52-47e8-ac6d-1d0c403c2440",
    "rhosneigr-sports-club": "6d4be33e-e294-45ae-9410-671d3d0b4092",
    "richmond-community-sport": "1a4de0bb-34d8-43d0-b1d0-6098c1dc3b54",
    "ripon-tennis-centre": "c4cb2db3-7b15-485a-8f61-7fb74b2050d6",
    "rocks-lane-barnes-london": "e2ec82b3-3862-4e42-90bb-bb41f59e737d",
    "rocks-lane-chiswick": "9c95ac87-5273-47a9-bf67-342c566caf79",
    "rocks-lane-dyrham-park-country-club": "e24d075d-b5a5-4a0d-a303-2c7e92d9e598",
    "rocks-lane-trevose-golf-country-club": "647e7faa-2a01-4d92-8bd8-a1e041bd3dea",
    "rulo-clubs": "1b0fa0b0-8e4a-42b0-92a0-b6ea026e48ac",
    "rustons-sports-ltd": "2189eb18-6a59-4170-a676-f14322d8088b",
    "s3-padel-derby": "f0560c52-c94a-42dd-972b-9b0e755c4efc",
    "salus-padel": "fd0a3113-b9a0-4ad7-a480-4acf84ff362f",
    "sandbach-padel-club": "39d76f3d-c304-470c-b4ba-e95d38c07e04",
    "selby-padel-club": "f51b0351-8819-4af0-8c4f-631b1fcd8867",
    "shelby-farm-padel": "2558e845-8a45-4f00-95b9-c082ed2d0e3b",
    "skegness-padel": "1ae39cc6-d811-4f5b-9ad2-d8a8a0ea73f4",
    "skill-school-hq": "2aec2d13-73c6-4e02-990c-cb83c8fff25c",
    "skipton-tennis-centre": "d41c866d-8e7a-41c5-bf58-8b71bbbf0b5e",
    "slazenger-padel-clubs-blackburn": "bd55eedd-5e76-475e-8d48-9a904c1be2f3",
    "slazenger-padel-clubs-exeter": "c56d04bc-ad1f-475d-b44d-1211826a598f",
    "slazenger-padel-clubs-leeds": "71819100-f453-4ff9-8de1-55a22dd91e50",
    "soul-padel-braehead": "6bab9a63-12c9-4791-a872-877500f41569",
    "soul-padel-stockport": "5a6c0fc0-e003-4ee8-a478-1bfb0ae8581d",
    "spa-padel": "41fc8202-80ef-4c07-a9bd-5572331acffd",
    "square-one-maidstone": "87006ea9-154b-4845-82d7-f89414bee839",
    "square-one-sittingbourne": "5e3e56b1-6422-41a2-b6eb-979744e0054f",
    "star-padel-bordon": "94f5675e-231b-4f29-83bc-efc9179e4737",
    "stay-padel": "0facd69e-8d76-4857-bfb7-4dafdb21b819",
    "stewkley-tennis-padel-club": "9b200744-5b25-4064-aa63-0cd2ecae1f74",
    "strike-padel": "6a854293-2156-410c-b8fe-a57abf8dc62d",
    "surge-padel-bristol": "0709653c-712d-4863-acd4-f690a3c179f1",
    "surge-padel-harrogate": "18fda907-f989-4d40-b124-b8bf98ecbbd2",
    "tc60-padel": "ad6ab49e-c404-41c6-9f6e-8d9909384fc3",
    "te-amo-padel-at-the-hayes": "65a78678-e0ab-41ca-bff3-87b66e1c0286",
    "tennis-world-middlesbrough": "4aa4b11e-b0eb-470c-bf80-bf4e41a08095",
    "that-padel-club": "380bd59a-833c-428c-85e4-d612c468e002",
    "that-padel-club-tuxford": "8cca4c31-22bf-4712-868f-dc0998254cd2",
    "the-atrium-health-club": "f2c9b1cb-3cc8-48a2-856d-964b1c39e222",
    "the-essex-golf-and-country-club": "cd8ccdec-0624-40c3-a5ac-5b2f03ed2a26",
    "the-hay-barn-padel": "5deade72-25fb-45d5-97c2-e49982e78dff",
    "the-hook-club-at-mottram-hall": "94c140b5-964f-45f1-8900-60faf7fbb3fc",
    "the-leisure-box": "23a3ba07-6ae1-4010-83c5-3b2432fb4414",
    "the-northern-padel-house": "c045ca98-de16-4942-91cb-99cf2b0fde3b",
    "the-padel-barn": "8e05bd8f-0e00-4524-8a90-1231e9133811",
    "the-padel-barn-leeming-bar": "cc687688-049d-49a2-97e8-325f1919970a",
    "the-padel-barn-round-meadows-farm": "216b0acf-8736-4ca3-9da6-e91c3dc0157e",
    "the-padel-casa": "dffd5971-e8ba-4eba-819f-df012e76c3b5",
    "the-padel-club-at-the-mount-golf-and-country-club": "75e2c5dd-f598-477b-9ecc-b9c7b0dbe870",
    "the-padel-club-cheltenham": "dbcf1573-b557-4449-8602-8a6bb73cb765",
    "the-padel-club-chester": "086055b2-3e08-4606-b7ae-d22ed057c5cf",
    "the-padel-club-gloucester-quays": "f8922a78-29ed-4a9b-821f-8def4184294b",
    "the-padel-club-handforth-dean": "3b481e6c-feac-447c-b530-c93c24db85c0",
    "the-padel-club-traffordcity": "525217d1-035b-4a25-92c1-1b9eabf15de9",
    "the-padel-club-wilmslow": "c1b6a3e4-3528-42fd-8b24-4b5ecfec947c",
    "the-padel-farm-york": "4752279d-c7c6-4e6e-ae90-addfc4f6a891",
    "the-padel-hanger": "67800469-27e0-4bf4-b198-64ba38baaab9",
    "the-padel-hub-gu52-fleet": "62316f10-7615-47ee-825a-1b43e6c3b2e2",
    "the-padel-hub-rg1-reading": "c7a63185-4474-45b1-97bd-a930d6cf4381",
    "the-padel-hub-rh17-crawley": "b505b163-8180-4b58-a9b4-1080245a0eb7",
    "the-padel-hub-sl2-slough": "41062339-4a0c-4167-8593-f3dc861fb415",
    "the-padel-hub-so16-southampton": "ea27a502-a158-4079-8681-63bd6d091f45",
    "the-padel-hub-tunbridge-wells": "36ca1e9e-1a73-40b8-ab16-525934e3a27d",
    "the-padel-inn": "d9c9ff9d-fd9e-44bb-bead-360e09da4799",
    "the-padel-shed-selby": "b41aa012-adcf-4092-bd31-90116676678b",
    "the-padel-spot": "cfda6891-025f-4bf2-9e4b-294ad7e7ed5b",
    "the-padel-team": "f4676d1c-0f9f-4871-92cf-ef4e08a8c2d3",
    "the-padel-unit": "0e8d1263-16f3-4dce-86b4-365dd2d69018",
    "the-point-at-polzeath-with-rocks-lane": "3f2c7805-d53a-45ce-bb60-caf4f2e57c83",
    "the-pollen-club": "a606f84e-65c1-402a-a6b5-f5fe0e3d42a1",
    "the-rally-hub": "58dbb0cd-4473-4a74-9914-286510485bb6",
    "the-ranch-padel": "76e3e129-2d08-4ded-9bd5-c34f55356b8f",
    "the-shed-chidham": "7c8742ea-217e-4f3f-9b60-a7529887544b",
    "the-tytherington-club": "d6056582-6471-42ed-b894-b16eda239732",
    "the-yard-padel": "560f8fcb-663b-4a98-836e-edda51ca591f",
    "this-is-padel-dronfield": "b4f46e3d-5415-4bb8-8c42-a0825cb5365c",
    "tilney-padel": "c5a8ba91-12d2-4e84-a93e-fa4fce7ed87b",
    "tilsworth-padel-club": "6c3f87b5-86cc-4147-a09d-7680d40e187a",
    "torquay-tennis-club": "86edc80d-da83-4ba9-afb0-af5b0a6ced4b",
    "tour-padel-avery-hill-campus": "df114d7a-6bf3-427d-8d7a-d4e88865efda",
    "tour-padel-medway-campus": "b8b7e62e-210e-4aa1-a9ce-450eaae16f60",
    "true-padel-durham": "fa2f222a-a793-42fa-8356-af20e37db45d",
    "true-padel-sunderland": "3ca30199-7e76-4ce1-ae6b-d451d342d673",
    "trumpington-padel": "74e35acf-1447-403b-879a-48aab20e0b7e",
    "uno-padel-club": "469310a3-7532-42d8-adf7-05074986ba4c",
    "velocity-padel": "7accff8b-4ac5-4fd2-b6be-3485adc5bb11",
    "velocity-padel-wigan": "64bbf7d1-6850-4c18-a6e5-8eed717274cb",
    "vibora-liverpool": "7a7a6dfc-a0fc-4ee4-9807-d010f5396f28",
    "vida-del-padel": "ae63c414-9c97-4f64-8179-7ec4b8dcd7c9",
    "vida-del-padel-chichester": "c0eacdc4-f75c-47e5-98b2-b218839df40b",
    "vida-del-padel-eston": "7847761d-123a-47c7-b004-17b7cd622d82",
    "vida-del-padel-guisborough": "6352f99f-e839-4cb8-9e6c-ab5ef561bad1",
    "vida-del-padel-hartlepool": "19a39899-a426-43e9-8fa6-c174e681b8fa",
    "vida-del-padel-hull": "e6ce93ab-4849-4503-b1ac-f2c07382fd6c",
    "vida-del-padel-sheffield": "d2d4e7a2-0e85-4a6e-9c83-597e1b93bc1d",
    "village-health-wellness-club-newcastle": "f00858fd-256c-41ef-b976-f24de252ac1a",
    "vip-padel-newton-le-willows": "f548beac-64a3-4004-ba6b-6b94d517598d",
    "volt-padel": "f3cf8742-d2c7-4c53-8361-79299af7b60e",
    "volt-padel-club": "3f36ca37-d60e-4875-9271-ed10af2ddc25",
    "wadswick-padel": "e66243c8-5243-4fe4-883b-7beabc51d1c6",
    "wakefield-sports-padel-club": "202184e9-7113-4bb5-bed2-d554919de8ac",
    "weplay-padel": "af0acf02-2f2f-4350-a4c9-b3d235a56e59",
    "west-derby-padel": "03d83c77-826c-4ae9-bfae-9fdeca36f747",
    "wetherby-padel-club": "d009033b-b7ff-4a4a-a935-36b2561fbd6f",
    "widnes-padel-club": "9992884b-35d0-4add-9f03-ec13fa2d1492",
    "wigan-sports-club": "7b37e87d-5f96-4c3e-9514-c3cb5048a22d",
    "windsor-tennis-club-belfast": "c3e428e0-9536-4110-9063-287c933a1fb2",
    "wold-padel": "f29891a3-2148-4f46-9e72-cd6686ae2928",
    "wombourne-padel": "2d039433-7429-49c4-94bd-b1ab6e29c60d",
    "woodbury-park": "a0d5ffc6-67cf-461e-bdc9-490c753a041a",
    "woodby-padel": "f9f32f51-97a5-4a26-bdd8-43bfc07ade1d",
    "wressle-grange-padel-club": "5f5f4aa5-b55e-4892-8746-2547cce18019",
    "wrexham-tennis-padel-centre": "5d3685f6-4981-4b4e-9057-8ff5ddf69684",
    "york-st-john-university-padel": "b350ce06-74f6-47ab-a15e-5eaf7951e2c0",
    "yorkshire-barns": "507488a4-e111-411a-b2fb-9757327d54c2",
    # UK-wide additions (December 2026): the remaining Playtomic padel tenants from
    # the public club sitemap that we did not cover. tenant_ids are read from each
    # venue's public playtomic.com/clubs/{slug} page (its embedded tenant object);
    # the eight slugs that also list a PICKLEBALL resource are tagged for the
    # pickleball crawler too (same map, tenant_id identifies the club not the sport).
    "ace-padel-fenton": "54d88339-ada6-4bd1-895f-d1b51e676316",
    "af-padel": "1cbe88d3-232a-4adc-a755-e56097ef2850",
    "arda-windsor-berkshire": "48536e6f-1c66-4b15-b011-47b24337f9b2",
    "ark-padel": "a36266bd-9cf0-43c0-993e-8e758bd6054f",
    "barnton-cricket-club-coming-soon-planning-to-open-in-mid-april": "46d91832-5621-4c1c-90d7-9e1088c33552",
    "basildon-padel-club": "1c0603de-414b-4f11-be76-291a37a1c60e",
    "beacon-farm": "8a52695e-eb6b-4c6b-9593-a9a86365372d",
    "beacon-of-light": "b1b8735d-a430-4270-a1a2-b823de574831",
    "beacon-park-padel-courts": "26243680-cf3b-4cae-a469-104a419ec787",
    "ben-courty": "a39326c9-e352-4b6c-9e02-71ab7c963b72",
    "berkhamsted-and-hemel-hempstead-hockey-club": "7fae091a-2118-4f50-b24e-8b475124dfbb",
    "best": "2e121208-ee1a-479d-a02e-6ec9d775e70b",
    "blackburn-northern": "cd20ba29-b1b4-4c14-94cd-2989b4e0b527",
    "blake-house-padel": "68b9a909-d034-4756-954a-015df5e191c5",
    "bridge-of-allan-sports-club": "c8b81035-15ed-4b12-8876-48c8b898fe35",
    "chiltern-padel": "8a84d4bd-b1eb-407c-bd8c-6392f7335082",
    "cinderford-padel-club": "4da516d5-70cc-46f3-b82a-cd9d9e4a988f",
    "club-de-padel": "7dcb3c42-67e2-4a82-878e-827772a00f9f",
    "clubhouse-blackburn": "590bcea9-52bd-41a5-8e73-b2da10a967f9",
    "coed-y-mwstwr-hotel": "3c9996f3-e680-4db4-8e34-3f0e4d0ec3b9",
    "colwick-padel-ltd": "95260536-a4aa-46d3-b8a0-d44fc7196011",
    "coming-soon-lr-padel-club": "5e9f80f5-cff0-463e-b116-e6da557fe1ee",
    "court-de-padel": "04a4fdf5-418b-4ebb-888b-1ed46cfa8d9c",
    "courthause-padel": "20c45903-b492-485a-8e54-c2d822643a3c",
    "coventry-north-warwickshire-sports-club": "3393ffda-3728-4efe-a9f6-25dc0e46ea58",
    "cpadel-cholmondeley-rackets-club": "72162ade-51a6-408e-9779-50a37243ab6b",
    "cpadel-telford-wrekin": "02d1345e-8301-42f3-8121-91b13fdd75d0",
    "cpase-health-club": "72b731e8-2a3f-4085-92d0-df5ddafc149c",
    "cross-court-padel-canford-magna": "f1524969-b154-46ee-a442-91754288dfa8",
    "cwrt-club": "e1c763cd-82f0-4d2c-98ec-57c02a0cbebc",
    "daisy-bank-hall": "bec8640f-13c3-406d-8ccc-936f28e6c044",
    "dillington-estate": "9762c201-7ee9-4882-a563-e7008d780986",
    "eat-sleep-padel-lincoln": "5cd90095-5cab-4b75-b3d6-ebaaa02bd5d8",
    "fa": "b67fbb6c-e5a6-4158-8b09-b1d204d0e7db",
    "fitbox-padel-court-adidas-north": "3071373c-ed3f-4fd7-8773-06a287a0a917",
    "flint-padel": "1067084b-05f9-4e75-ae22-54ac99c42345",
    "fort-dunlop-opening-mid-april-2025": "1f9b1bfe-74b4-4b6c-8753-79b0db15566c",
    "glass-padel-club-bredbury": "1ceb1ae9-4874-476c-aa55-faa02977fe25",
    "hamptworth-golf-and-country-club": "e4e63005-c6e9-4eb7-b07f-f1d0ee1ccdba",
    "henley-in-arden-tennis-club": "77f6b18b-de27-4ecb-80df-45434f956d75",
    "holderness-padel": "e2ea8493-ec9e-45e2-8e83-505b9220703f",
    "holmes-chapel-community-centre": "86f7d73f-07e1-4b02-af09-8de457b0b3ef",
    "iu-padel-club": "6ed50b00-7666-4dd4-9923-fa84bfa7c12a",
    "jcb-golf-country-club": "f9534b35-9fa4-4434-af20-a0b6c33be40a",
    "just-padel-bradford": "d75f7a29-c06b-461c-9d3a-896cd15dd7e3",
    "lets-go-padel-enniskillen-coming-soon": "7fd75163-6d18-47ad-9204-5967da753359",
    "lets-go-padel-newry": "339dd758-5a44-49c1-83d8-913b05c42890",
    "lets-go-padel-strabane-coming-soon": "27875746-5e4b-48f2-ae21-08e94bb2d14b",
    "lets-go-padel-weavers-cross-coming-soon": "24f0f4ca-34e9-40d8-a120-d7937c795de7",
    "loco-padel-club": "7263e6cf-5364-4921-849f-b8fb3a6138b3",
    "love-padel-trent-lock-padel-club": "18c75627-6fcf-49aa-9f51-482524759db3",
    "m-club-spa-and-fitness": "67669964-df08-4359-bd34-6eddaf89ea6f",
    "machynys-padel-wizard": "916b8996-a10c-478a-9643-9a902f6f4ada",
    "meadows-padel": "45396bc8-d431-4f62-aaa6-37339e41be2d",
    "mobile-padel-barrow-in-furness": "45085334-90ff-48e1-b574-9c2a502ceec5",
    "olibee": "234fabe1-d618-4383-bb37-825aec37e120",
    "one-club-hartlepool": "c5c9a16f-62ae-4978-9864-82002ffee6f5",
    "padel-8-dewsbury": "d44cfb10-a31b-4aca-a2d6-7ddee35aa307",
    "padel-at-hale-country-club": "7aad4abe-6630-4363-bf38-3db1da9ae763",
    "padel-at-lrsp-london-road": "396e93d6-1489-4cc5-98d7-4606e1145c2e",
    "padel-at-the-notleys-golf-club": "e565af98-c9b3-4baa-b954-f4a2aac8f024",
    "padel-at-the-pub-black-horse": "4ef65e5b-2385-48bd-bc21-8390531d8c6d",
    "padel-f1-tournament-only": "96979fd9-20e3-4fa3-aff4-0faa80cdb03d",
    "padel-haus-studios-nuneaton": "7a20d95e-fb0a-4674-bb01-b8bd462dd187",
    "padel-inn-radcliffe-opening-soon": "7ef51427-9cf3-4f79-8f46-64fcebed327a",
    "padel-on-basildon": "de1dba5c-88a7-4bdf-86a7-764ed3eca9e8",
    "padel-out": "b2073b10-fac6-49d2-91a6-d62bca6c0b3e",
    "padel-people-st-hughs": "27499b1a-364b-40f4-a6e5-a9bd65c3445c",
    "padel-play-burntwood": "29ca78b0-fd99-4cd7-a62f-b5a9205b4e88",
    "padel-point-wrexham": "a8a6d831-f8db-4028-9dd0-52ce1eab6245",
    "padel-republic-salford": "ee87e02f-131b-4a3c-b23b-3653d0be5fb2",
    "padel-republic-wallasey": "d29a9baf-1579-4d9c-8f00-c6ac82d4dabc",
    "padel-soccerworld": "896ae6b4-47b4-4c96-b496-3b05b98438eb",
    "padel-society-ni": "027347f1-7c73-440d-9d82-5d5a5b0ba767",
    "padel-tree-bushey": "92fa2270-5b9e-4b98-9564-0ec6f7e62dab",
    "padel-tree-warlingham": "24642711-26b9-48f8-aeb9-7bfefaf4bc26",
    "padel-united-chelmsford-great-baddow": "976e6dc5-6c10-4105-b489-aa928e0763e0",
    "padel-united-redbridge": "850402c6-207f-4836-9879-0d541db59f3a",
    "padel-world-conwy": "47cfbe6c-50af-42b3-8d2f-d86fbc7f558e",
    "padel4pawb-bfscc": "32c2a41a-a5dc-457f-a5ed-e326dcef7098",
    "padelhub-ha1-harrow": "0be4152f-406e-4524-afb4-da7688e5063a",
    "padello": "7cf9a6c3-32c6-4c95-afca-0b68569a3a29",
    "padelparcs-rossendale": "cfe5ef98-cecc-4e19-9ac2-c6bf26744634",
    "padelplex-nottingham": "100ea9b7-b971-4ff5-b7ee-a8084164f377",
    "padelpower": "95214d52-1a73-44be-b5f8-7aafee310010",
    "padelstars-chichester": "486224b7-0445-463c-a06d-ad55943492ff",
    "padeltonic": "8c17028d-1643-4b4d-b03d-564034b15c69",
    "panoramic-padel": "6c78c057-718e-470f-b8b3-168cb8db8b04",
    "park-rose-padel": "c2bf3c1a-34ca-418f-8f2f-709ad0dc516d",
    "pinks-padel-and-social": "5061219c-ab2c-44a9-8dd1-ef39afe7d7a7",
    "play-padel-meadowhall": "e27b9000-237a-4121-b929-e2b37de7266b",
    "playfootball": "784ad7ee-71c9-4fad-a005-aa1e517388a8",
    "poppleton-lawn-tennis-club-coming-soon": "e80049e7-7f64-466b-8d57-a75b76e41949",
    "power-padel-leeds-west": "862b8c65-1a2c-42db-a4fe-0f5d87840d10",
    "powerleague-enfield": "6ea4daa0-74e7-4344-8246-a70f8eaabaee",
    "powerleague-liverpool": "303e76bc-e613-408c-b162-925948873144",
    "powerleague-manchester-nicholls": "2818e9b1-1da5-4ea2-ae45-7fe87deaf6f1",
    "powerleague-peterborough": "36dca7b5-ee56-4d68-84a4-e2614fd4fc96",
    "primo-padel-and-fitness": "13c6779f-4666-440e-af35-8e6cf548200f",
    "project-padel-silverlink": "066057ef-2971-4973-bc3a-1a3d4fac933d",
    "pure-padel-croydon": "022743c4-b8e6-4a9e-8f86-e47768f70071",
    "pure-padel-glasgow": "d022b8b6-947c-434c-a265-27c464fb105f",
    "red-dragon-padel": "0b5616e1-012d-49c2-807c-c6eeed55261d",
    "ribble-valley-tennis-centre": "92e4be12-1a6d-419c-8d77-68ca79561b38",
    "roca-padel-and-wellness": "e44f6bb6-a0c1-42ff-ae3a-022c4f05d0d8",
    "roscoes": "5c2ccc0d-2de3-46a6-820f-785e041849f0",
    "ross-padel": "be0c6d85-da94-40ac-a38f-62a4b804f8e4",
    "s3-bristol-filton-park": "e94ad9e1-75b8-4dbe-9c05-fc3b72414bb9",
    "sandwell-padel": "bbd76f65-2503-4007-ac62-b5e7d05fbc2f",
    "select-padel": "bc884cbf-7c1b-4a3c-8993-239fec474f92",
    "shepton-mallet": "18d99acc-7bad-46c8-a52f-2ac911db3854",
    "shrewsbury-school": "86ceead9-e452-4c2f-93dc-f9c897b6557e",
    "slazenger-padel-clubs-swindon": "3ce1466e-33c0-4332-a094-add3d19d7491",
    "soul-padel-warrington": "688a6725-b8df-4f45-b2da-8cb4ca74bd3e",
    "square-one-indoor-padel-club": "ab1f66ba-c7bf-4100-b9eb-ad62205593ed",
    "square-one-new-romney": "a62fae61-c43d-41c7-8eba-129d8a34dbf0",
    "st-helens": "357c84d0-c7a2-4259-8a6e-c831fcd13acd",
    "stanley-sports-hub": "38cb20eb-e128-4e78-b86f-8b4138ce425a",
    "strikers-aberdeen": "91dd429f-d2f4-4489-98b6-7f9dc0d034be",
    "the-court-glasgow": "a693bc60-9bab-4b88-9f2e-aed5dd3d1c33",
    "the-frogmill-padel-club": "abb3ba9a-b498-4949-83ea-ad28116527a0",
    "the-galtres-centre": "e532e11f-ce71-4f53-a62a-c84fd4880806",
    "the-linden-padel": "11956891-fcd9-468d-895e-37db35ce11cf",
    "the-mere": "064e3f85-5d43-447f-912b-a9bd36ddcfaf",
    "the-northern-kraft-barbering": "6891675b-51ac-406c-9024-56fb24e83991",
    "the-padel-den": "ed346d3a-69e4-47cc-a677-b5a6f2a0d865",
    "the-padel-factor": "5391b92b-b9d1-4ad1-936d-427e981bf763",
    "the-padel-house-co": "78bb0ea5-5247-46d2-a157-756b87755b3d",
    "the-padel-loft-aston": "e034e385-12de-4ec0-a607-338c53968f4d",
    "the-padel-studio": "9b533fd8-bb22-42c4-b009-55b1dd63f266",
    "the-retreat-elcot-park": "334d0d17-d5b8-44ed-892e-f8528a8e0f18",
    "the-shed-west-ashling": "ef0710ff-b5ff-42b5-9568-c971b517f620",
    "the-sports-warehouse-flint-ltd": "b0970c3a-af17-457b-9a04-e6df051a4eea",
    "the-streetly-academy": "bf86aaa5-0df2-43b2-bc64-caa13749d3f3",
    "the-warwickshire": "bb664da4-1abe-4238-a988-21062d9d9d17",
    "think-padel": "7ce95bfc-2a80-4ec9-a333-ec098fe3aef8",
    "thorpe-farm-padel-barn": "6f6f9861-e040-4a78-bc76-f636fb0650f5",
    "unity-holidays-unity-beach": "437121b6-f51e-456f-b119-3a4c53a97f2b",
    "urban-padel-hub": "9141e1fc-88e3-4bfb-a9af-f1d6dba47273",
    "vibe-padel": "2c8fcdc4-eaa7-4138-98a8-0a534ba6e4e0",
    "vida-del-padel-wakefield": "b6427061-6c3a-406b-8b3c-07e9a9619234",
    "village-gym-wirall": "5d410a2e-476d-43a6-b3e4-bb13f3b7600f",
    "village-health-wellness-club-warrington": "1e66e3a7-722a-48c8-9e0a-8583c9477dc4",
    "village-heath-wellness-club-blackpool": "a6e5c86a-9cb5-406f-941f-a75caef1f72b",
    "we-are-padel-derby": "f33c3aee-f075-408a-a69c-6c50309f0df2",
    "wealden": "32d2d6a0-09fb-44e5-a283-4c97d1800a6f",
    "wellhouse-padel": "bb65062f-c50f-48a0-8f10-7beda25cd573",
    "without-a-padel": "9a72c9d0-0a99-49d2-888a-ae2fba04e568",
    "wokingham-padel": "1994df67-f33f-4b9b-97c6-64a04ba5c486",
    "worldham-padel-alton": "e6ec5602-4b8e-4758-99b6-b16b119ae894",
    "your-padel-uttoxeter": "acaf6e97-1ba9-406c-8b89-8b7f5d8ac356",
}


_LONDON_TZ = ZoneInfo("Europe/London")


def _utc_to_london(time_str: str, slot_date: date) -> time:
    """Convert a UTC HH:MM:SS string to UK local time for the given date.

    The date is required so ZoneInfo can apply the correct BST/GMT offset —
    Europe/London is UTC+1 in summer and UTC+0 in winter.
    """
    h, m, s = map(int, time_str.split(":"))
    dt_utc = datetime(
        slot_date.year, slot_date.month, slot_date.day, h, m, s, tzinfo=timezone.utc
    )
    return dt_utc.astimezone(_LONDON_TZ).time().replace(second=0, microsecond=0)


def _format_price(price_str: str) -> str:
    """Convert '68 GBP' to '£68.00'."""
    parts = price_str.strip().split()
    try:
        amount = float(parts[0])
        return f"£{amount:.2f}"
    except (ValueError, IndexError):
        return price_str


def _price_to_show(courts: List[Tuple[str, bool]]) -> str:
    """Price of the cheapest free doubles court, from (price, is singles) pairs."""
    amounts = []
    for price, single in courts:
        try:
            amounts.append((float(price.strip().split()[0]), single))
        except (ValueError, IndexError):
            continue
    amount = doubles_first_price(amounts)
    return _format_price(courts[0][0]) if amount is None else f"£{amount:.2f}"


def _add_minutes(t: time, minutes: int) -> time:
    dummy = datetime(2000, 1, 1, t.hour, t.minute, t.second)
    return (dummy + timedelta(minutes=minutes)).time()


def _resources_to_unified(
    resources: List[PlaytomicResource],
    venue: sportscanner.storage.postgres.tables.SportsVenue,
    fetch_date: date,
    category: str = "Padel",
    resource_indoor_map: Optional[Dict[str, bool]] = None,
    single_courts: FrozenSet[str] = frozenset(),
) -> List[UnifiedParserSchema]:
    """Aggregate availability across courts into one record per
    (start_time, duration, indoor). `indoor` is part of the grouping key, not
    just an extra column - a venue can have both indoor and outdoor courts
    (confirmed live, e.g. Kensington Pickleball Club), and merging their
    `spaces` counts together would make the indoor/outdoor split unfilterable
    and silently misreport which courts are actually available."""
    resource_indoor_map = resource_indoor_map or {}
    slot_map: Dict[tuple, List[Tuple[str, bool]]] = defaultdict(list)

    for resource in resources:
        indoor = resource_indoor_map.get(resource.resource_id)
        for slot in resource.slots:
            slot_map[(slot.start_time, slot.duration, indoor)].append(
                (slot.price, resource.resource_id in single_courts)
            )

    results: List[UnifiedParserSchema] = []
    for (start_time_str, duration_min, indoor), prices in slot_map.items():
        try:
            start_t = _utc_to_london(start_time_str, fetch_date)
        except (ValueError, AttributeError):
            logging.warning(
                f"Playtomic: unparseable start_time '{start_time_str}' — skipping"
            )
            continue

        results.append(
            UnifiedParserSchema(
                category=category,
                starting_time=start_t,
                ending_time=_add_minutes(start_t, duration_min),
                date=fetch_date,
                price=_price_to_show(prices),
                spaces=len(prices),
                composite_key=venue.composite_key,
                last_refreshed=datetime.now(),
                booking_url=_booking_url(venue.slug, fetch_date, category),
                indoor=indoor,
            )
        )

    return results


# Strips the backslash-escaping the club page's embedded JSON carries when
# nested inside a JS string literal (confirmed live: the raw response has
# literal `\"resourceId\"` etc, not `"resourceId"`), then matches the plain
# {"resourceId":...,"name":...,"sport":...,"features":[...]} shape directly -
# same "normalise then regex" pattern as Places Leisure's schedule scrape.
_RESOURCE_FEATURES_PATTERN = re.compile(
    r'"resourceId":"([^"]+)","name":"[^"]*","sport":"[^"]*","features":\[([^\]]*)\]'
)

# venue.slug -> {resource_id: indoor bool}, populated once per slug and
# reused across every date that venue is crawled for. This is static facility
# metadata, not availability, so refetching it per date would be hundreds of
# wasted requests per venue over a multi-week crawl window. The in-memory map
# is backed by a small JSON file because the residential padel worker starts a
# fresh process every tick; without the disk cache every run re-fetched one
# club page per venue, which was a material part of Playtomic's rate-limit
# budget.
_resource_indoor_cache: Dict[str, Dict[str, bool]] = {}
_resource_indoor_cache_fetched_at: Dict[str, float] = {}
# Singles courts per venue, read from the same page and kept in the same file.
_single_courts: Dict[str, FrozenSet[str]] = {}
_resource_indoor_cache_loaded = False
_resource_indoor_cache_locks: Dict[str, asyncio.Lock] = {}
_INDOOR_CACHE_TTL_SECONDS = int(
    os.environ.get("PLAYTOMIC_INDOOR_CACHE_TTL_SECONDS", str(7 * 24 * 3600))
)
_INDOOR_REQUEST_INTERVAL_SECONDS = float(
    os.environ.get("PLAYTOMIC_INDOOR_REQUEST_INTERVAL_SECONDS", "0")
)
_indoor_request_lock = asyncio.Lock()
_indoor_last_request_at = 0.0


async def _pace_indoor_request() -> None:
    global _indoor_last_request_at
    if _INDOOR_REQUEST_INTERVAL_SECONDS <= 0:
        return
    async with _indoor_request_lock:
        wait = _INDOOR_REQUEST_INTERVAL_SECONDS - (
            _time.monotonic() - _indoor_last_request_at
        )
        if wait > 0:
            await asyncio.sleep(wait)
        _indoor_last_request_at = _time.monotonic()


def _indoor_cache_path() -> Path:
    configured = os.environ.get("PLAYTOMIC_INDOOR_CACHE_PATH")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".cache" / "sportscanner" / "playtomic-indoor.json"


def _load_resource_indoor_cache() -> None:
    global _resource_indoor_cache_loaded
    if _resource_indoor_cache_loaded:
        return
    _resource_indoor_cache_loaded = True
    path = _indoor_cache_path()
    try:
        payload = json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return
    now = _time.time()
    for slug, entry in payload.items():
        if not isinstance(entry, dict):
            continue
        fetched_at = float(entry.get("fetched_at", 0))
        if _INDOOR_CACHE_TTL_SECONDS and now - fetched_at > _INDOOR_CACHE_TTL_SECONDS:
            continue
        mapping = entry.get("map")
        singles = entry.get("single")
        # Saved before singles courts were read: fetch the page again.
        if isinstance(mapping, dict) and isinstance(singles, list):
            _single_courts[slug] = frozenset(singles)
            _resource_indoor_cache[slug] = {
                key: bool(value) for key, value in mapping.items()
            }
            _resource_indoor_cache_fetched_at[slug] = fetched_at


def _save_resource_indoor_cache() -> None:
    path = _indoor_cache_path()
    payload = {
        slug: {
            "fetched_at": _resource_indoor_cache_fetched_at.get(slug, 0),
            "map": mapping,
            "single": sorted(_single_courts.get(slug, ())),
        }
        for slug, mapping in _resource_indoor_cache.items()
        if mapping
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True))
        os.replace(tmp_path, path)
    except OSError as exc:
        logging.warning(f"Playtomic: could not write indoor cache {path}: {exc}")


async def _fetch_resource_indoor_map(slug: str) -> Dict[str, bool]:
    """Fetch and cache {resource_id: indoor} for one venue's public club page.

    Returns {} (not raising) on any failure - callers already handle a
    resource missing from the map as "indoor unknown" via .get(), so a failed
    fetch just means this run's availability rows have indoor=None for that
    venue rather than blocking the crawl."""
    _load_resource_indoor_cache()
    if slug in _resource_indoor_cache:
        return _resource_indoor_cache[slug]
    lock = _resource_indoor_cache_locks.setdefault(slug, asyncio.Lock())
    async with lock:
        if slug in _resource_indoor_cache:  # populated while we waited for the lock
            return _resource_indoor_cache[slug]
        try:
            await _pace_indoor_request()
            async with CurlAsyncSession() as session:
                resp = await session.get(
                    f"{PLAYTOMIC_ORGANISATION_WEBSITE}/clubs/"
                    f"{_BOOKING_SLUG_OVERRIDES.get(slug) or slug}",
                    headers=_HEADERS,
                    impersonate=next_impersonate_profile(),
                    timeout=20,
                )
            content = resp.text.replace("\\", "")
            result = {}
            singles = set()
            for resource_id, features_raw in _RESOURCE_FEATURES_PATTERN.findall(
                content
            ):
                features = features_raw.lower()
                if '"single"' in features:
                    singles.add(resource_id)
                if "indoor" in features:
                    result[resource_id] = True
                elif "outdoor" in features:
                    result[resource_id] = False
            _single_courts[slug] = frozenset(singles)
            _resource_indoor_cache[slug] = result
            _resource_indoor_cache_fetched_at[slug] = _time.time()
            if result:
                _save_resource_indoor_cache()
            return result
        except Exception as exc:
            logging.warning(
                f"Playtomic: failed to fetch indoor/outdoor metadata for {slug}: {exc}"
            )
            _resource_indoor_cache[slug] = {}
            return {}


# ---------------------------------------------------------------------------
# Strategy classes
# ---------------------------------------------------------------------------


class PlaytomicRequestStrategy(AbstractRequestStrategy):
    """Stub — Playtomic crawler bypasses the standard per-venue request loop."""

    @override
    def generate_request_details(
        self,
        sports_venue: sportscanner.storage.postgres.tables.SportsVenue,
        fetch_date: date,
        token: Optional[str] = None,
    ) -> List[RequestDetailsWithMetadata]:
        return [
            RequestDetailsWithMetadata(
                url=_AVAILABILITY_API,
                headers=_HEADERS,
                payload=None,
                metadata=AdditionalRequestMetadata(
                    category="Padel",
                    date=fetch_date,
                    sportsCentre=sports_venue,
                ),
            )
        ]


class PlaytomicTennisRequestStrategy(AbstractRequestStrategy):
    """Stub — Playtomic crawler bypasses the standard per-venue request loop."""

    @override
    def generate_request_details(
        self,
        sports_venue: sportscanner.storage.postgres.tables.SportsVenue,
        fetch_date: date,
        token: Optional[str] = None,
    ) -> List[RequestDetailsWithMetadata]:
        return [
            RequestDetailsWithMetadata(
                url=_AVAILABILITY_API,
                headers=_HEADERS,
                payload=None,
                metadata=AdditionalRequestMetadata(
                    category="Tennis",
                    date=fetch_date,
                    sportsCentre=sports_venue,
                ),
            )
        ]


class PlaytomicPickleballRequestStrategy(AbstractRequestStrategy):
    """Stub — Playtomic crawler bypasses the standard per-venue request loop."""

    @override
    def generate_request_details(
        self,
        sports_venue: sportscanner.storage.postgres.tables.SportsVenue,
        fetch_date: date,
        token: Optional[str] = None,
    ) -> List[RequestDetailsWithMetadata]:
        return [
            RequestDetailsWithMetadata(
                url=_AVAILABILITY_API,
                headers=_HEADERS,
                payload=None,
                metadata=AdditionalRequestMetadata(
                    category="Pickleball",
                    date=fetch_date,
                    sportsCentre=sports_venue,
                ),
            )
        ]


class PlaytomicResponseParserStrategy(AbstractResponseParserStrategy):
    """Pass-through — content is already List[UnifiedParserSchema]."""

    @override
    def parse(self, raw_response: RawResponseData) -> List[UnifiedParserSchema]:
        return raw_response.content


class _RequestGate:
    """One queue for every Playtomic availability request in this process.

    Playtomic limits requests per address, not per sport, so padel, tennis and
    pickleball have to share the spacing. When only padel was spaced out, the
    540 unspaced pickleball requests that ran beside it used up the allowance
    and padel was blocked after about six venues.
    """

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._next_at = 0.0
        self._closed_until = 0.0
        self._blocks_in_a_row = 0

    @property
    def closed(self) -> bool:
        return _time.monotonic() < self._closed_until

    async def wait_turn(self, interval: float) -> None:
        # No await between reading and writing _next_at, so no lock is needed.
        now = _time.monotonic()
        turn = max(now, self._next_at)
        self._next_at = turn + interval
        if turn > now:
            await asyncio.sleep(turn - now)

    def record(self, blocked: bool) -> None:
        if not blocked:
            self._blocks_in_a_row = 0
            return
        self._blocks_in_a_row += 1
        if self._blocks_in_a_row >= _BLOCKS_BEFORE_STOPPING and not self.closed:
            self._closed_until = _time.monotonic() + _BLOCK_COOLDOWN_SECONDS
            logging.warning(
                f"Playtomic: {self._blocks_in_a_row} requests in a row were blocked; "
                f"sending nothing more for {_BLOCK_COOLDOWN_SECONDS:.0f}s"
            )


_MIN_REQUEST_INTERVAL_SECONDS = float(
    os.environ.get("PLAYTOMIC_MIN_REQUEST_INTERVAL_SECONDS", "2.0")
)
_BLOCK_COOLDOWN_SECONDS = float(
    os.environ.get("PLAYTOMIC_BLOCK_COOLDOWN_SECONDS", "1800")
)
_BLOCKS_BEFORE_STOPPING = 5
_request_gate = _RequestGate()


class PlaytomicAvailabilityFetcher:
    """Fetches per-(venue, date) availability using hardcoded tenant_ids.

    Not a BaseCrawler strategy — PlaytomicPadelCrawler/PlaytomicTennisCrawler
    override ScraperCoroutines and drive this helper directly (the availability
    API is queried by tenant_id query-param, not the per-venue URL loop the
    standard crawlers use). `sport_id`/`category` are threaded through per
    instance rather than hardcoded, so the same fetcher class serves both
    sports on the identical API/response shape (Playtomic's response schema
    carries no sport field either way — the value requested is the value you get).
    """

    def __init__(
        self,
        sport_id: str = PADEL_SPORT_ID,
        category: str = "Padel",
        min_request_interval: Optional[float] = None,
        tls_attempts: int = 0,
        request_timeout: float = 30.0,
    ):
        self.sport_id = sport_id
        self.category = category
        self.min_request_interval = max(
            0.0,
            (
                _MIN_REQUEST_INTERVAL_SECONDS
                if min_request_interval is None
                else min_request_interval
            ),
        )
        # A block is a request to slow down, so it is not retried by default.
        self.tls_attempts = tls_attempts
        self.request_timeout = max(1.0, request_timeout)

    async def fetch_venue_date(
        self,
        client: httpx.AsyncClient,
        venue: sportscanner.storage.postgres.tables.SportsVenue,
        tenant_id: str,
        fetch_date: date,
        semaphore: asyncio.Semaphore,
    ) -> List[UnifiedParserSchema]:
        """Fetch and parse availability for one venue + date.

        Raises `PlaytomicBlockedError` on a 403/429, so a caller can tell a real
        block apart from a venue with no slots. After several in a row it raises
        without sending anything until the cooldown passes.
        """
        try:
            async with semaphore:
                if not _request_gate.closed:
                    await _request_gate.wait_turn(self.min_request_interval)
                if _request_gate.closed:
                    raise PlaytomicBlockedError(
                        f"Playtomic {venue.venue_name} {fetch_date}: "
                        "not sent, waiting out a block"
                    )
                resp = await get_with_proxy_fallback_on_403(
                    client,
                    _AVAILABILITY_API,
                    params={
                        "tenant_id": tenant_id,
                        "date": fetch_date.isoformat(),
                        "sport_id": self.sport_id,
                    },
                    headers={
                        **_HEADERS,
                        "referer": f"{PLAYTOMIC_ORGANISATION_WEBSITE}/clubs/{venue.slug}",
                    },
                    timeout=self.request_timeout,
                    log_label=f"Playtomic {venue.venue_name} {fetch_date}",
                    tls_attempts=self.tls_attempts,
                )
                _request_gate.record(blocked=resp is None)
            if resp is None:
                raise PlaytomicBlockedError(
                    f"Playtomic {venue.venue_name} {fetch_date}: "
                    "blocked (403/429)"
                )
            resources = [PlaytomicResource(**r) for r in resp.json()]
            if not resources:
                # No courts listed, so there is nothing for the indoor map to
                # annotate. Skipping the club-page request here removes a large
                # number of wasted requests across a 457-venue rotation.
                return []
            resource_indoor_map = await _fetch_resource_indoor_map(venue.slug)
            slots = _resources_to_unified(
                resources,
                venue,
                fetch_date,
                category=self.category,
                resource_indoor_map=resource_indoor_map,
                single_courts=_single_courts.get(venue.slug, frozenset()),
            )
            logging.debug(
                f"Playtomic: {venue.venue_name} {fetch_date} → {len(slots)} slot groups"
            )
            return slots
        except PlaytomicBlockedError:
            raise
        except httpx.HTTPStatusError as exc:
            logging.warning(
                f"Playtomic: HTTP {exc.response.status_code} for "
                f"{venue.venue_name} on {fetch_date}"
            )
            return []
        except Exception as exc:
            logging.error(
                f"Playtomic: failed for {venue.venue_name} on {fetch_date}: {exc}"
            )
            return []
