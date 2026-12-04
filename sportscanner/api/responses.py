"""JSON responses with explicit gzip compression.

Cloudflare already compresses responses for the browser, but the origin to edge
hop is uncompressed, and that is the leg the user waits on: a 450KB market
report spent about 0.35s in transit to the edge before the first byte reached
the client. The JSON here is highly repetitive, so gzip cuts it roughly tenfold.

Large responses only, and only when the caller asked for gzip, so small payloads
are not worth the CPU. Streaming endpoints (agent chat) do not use this helper.
"""

import gzip
import json
import threading
from collections import OrderedDict
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from starlette.requests import Request
from starlette.responses import Response

_GZIP_MIN_BYTES = 1024

# Encoded bodies of the cached report objects, keyed by object identity. The
# insights caches hand back the same dict until a rebuild replaces it, and
# re-encoding is not free on the production CPU: the 2MB tennis planning
# summary took ~0.45s per request to serialise and gzip although the summary
# itself was cached. The payload is held here as well, so its id cannot be
# reused by another object while the entry lives; a replaced report is simply
# a miss. Callers must not mutate a payload after responding with it.
_ENCODED_MAX_ENTRIES = 64
_encoded: "OrderedDict[int, tuple]" = OrderedDict()
_encoded_lock = threading.Lock()


def _encode(payload: Any) -> bytes:
    return json.dumps(
        payload, default=_json_default, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _encoded_body(payload: Any, want_gzip: bool) -> tuple:
    """(body, gzipped) for `payload`, reusing earlier encodings of the same object."""
    key = id(payload)
    with _encoded_lock:
        entry = _encoded.get(key)
        if entry is not None and entry[0] is payload:
            _encoded.move_to_end(key)
        else:
            entry = None
    if entry is None:
        entry = [payload, _encode(payload), None]
    raw = entry[1]
    if not want_gzip or len(raw) < _GZIP_MIN_BYTES:
        body, gzipped = raw, False
    else:
        if entry[2] is None:
            entry[2] = gzip.compress(raw, compresslevel=6)
        body, gzipped = entry[2], True
    with _encoded_lock:
        _encoded[key] = entry
        _encoded.move_to_end(key)
        while len(_encoded) > _ENCODED_MAX_ENTRIES:
            _encoded.popitem(last=False)
    return body, gzipped


def _json_default(value: Any):
    """Match what FastAPI's jsonable_encoder produces for the types we return."""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serialisable")


def json_response(
    payload: Any,
    request: Request,
    cache_control: Optional[str] = None,
) -> Response:
    headers = {"Vary": "Accept-Encoding"}
    if cache_control:
        headers["Cache-Control"] = cache_control

    accepts_gzip = "gzip" in request.headers.get("accept-encoding", "").lower()
    body, gzipped = _encoded_body(payload, accepts_gzip)
    if gzipped:
        headers["Content-Encoding"] = "gzip"

    return Response(content=body, media_type="application/json", headers=headers)
