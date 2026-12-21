"""
Places Leisure venue -> siteId mapping.

siteId is read off the `<input id="site-id" value="...">` element embedded in
each centre's own page (e.g. https://www.placesleisure.org/centres/{slug}/).
Unlike Matchi/Playtomic's facility/tenant ID maps, activity IDs are NOT
hardcoded here - they're discovered fresh on every crawl by parsing the
centre page's embedded schedule (see core/strategy.py), since venues expose
multiple, inconsistent activity IDs for the same sport (e.g. Tolworth has 4
separate badminton activity IDs) that don't follow a derivable pattern from
siteId, and hardcoding them risks silently going stale.

To add a new venue: visit its centre page, confirm `"ag":"BADMINTON"`,
`"ag":"SQUASH"` or `"ag":"PICKLEBALL"` session entries exist in the page source, and read
site-id from the page.
"""

from typing import Dict

SLUG_TO_SITE_ID: Dict[str, str] = {
    "alfreton-leisure-centre": "41",
    "andover-leisure-centre": "172",
    "arborfield-green-leisure-centre": "197",
    "ashington-leisure-centre": "208",
    "aston-cum-aughton-leisure-centre": "101",
    "balham-leisure-centre": "14",
    "battersea-sports-centre": "229",
    "berwick-sports-and-leisure-centre": "209",
    "blyth-sports-centre": "210",
    "brackenbury-sports-centre": "76",
    "bulmershe-leisure-centre": "195",
    "chessington-sports-centre": "231",
    "concordia-leisure-centre": "211",
    "court-garden-leisure-complex": "148",
    "dengie-hundred-sports-centre": "155",
    "dover-district-leisure-centre": "191",
    "eclipse-leisure-centre": "206",
    "epping-leisure-centre": "219",
    "fairfield-leisure": "166",
    "ferndown-leisure-centre": "90",
    "gosport-leisure-centre": "133",
    "hinckley-leisure-centre": "162",
    "kings-centre": "151",
    "knightwood-leisure-centre": "174",
    "latchmere-leisure-centre": "13",
    "leiston-leisure-centre": "75",
    "loddon-valley-leisure-centre": "192",
    "malden-centre": "98",
    "maltby-leisure-centre": "102",
    "morpeth-sports-and-leisure-centre": "212",
    "newbiggin-sports-and-community-hub": "213",
    "ongar-leisure-centre": "179",
    "parish-wharf-leisure-centre": "85",
    "places-leisure-camberley": "199",
    "places-leisure-eastleigh": "30",
    "ponteland-leisure-centre": "214",
    "rainbow-leisure-centre": "230",
    "redwell-leisure-centre": "6",
    "ripley-leisure-centre": "43",
    "roehampton-sports-and-fitness-centre": "18",
    "romsey-rapids-sports-complex": "175",
    "rotherham-leisure-complex": "103",
    "ryeish-green-sports-hub": "196",
    "steyning-leisure-centre": "7",
    "strode-leisure-centre": "86",
    "sunbury-leisure-centre": "207",
    "the-bridge-leisure-centre": "189",
    "the-dolphin": "150",
    "the-pavilions-in-the-park": "9",
    "tolworth-recreation-centre": "33",
    "tooting-leisure-centre": "15",
    "wandle-recreation-centre": "16",
    "wentworth-leisure-centre": "216",
    "west-bromwich-leisure-centre": "139",
    "william-gregg-vc-leisure-centre": "42",
    "willowburn-sports-and-leisure-centre": "217",
    "wokingham-leisure-centre": "203",
    "wycombe-leisure-centre": "141",
    "wyre-forest-leisure-centre": "163",
}
