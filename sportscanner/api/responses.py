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

# Encoded body of each cached report, keyed by the URL it answers. The insights
# caches hand back the same dict until a rebuild replaces it, and re-encoding is
# not free on the production CPU: the 2MB tennis planning summary took ~0.45s per
# request to serialise and gzip although the summary itself was cached.
#
# An entry is only reused for the identical object, so a rebuilt report is encoded
# again and takes its predecessor's place. Keying by object identity instead kept
# every replaced report alive: 64 old copies of /venues/ alone are about 135MB on a
# 512MB server. Callers must not mutate a payload after responding with it.
_ENCODED_MAX_ENTRIES = 64
# Total size of the uncompressed bodies held. The dict behind a body takes about
# five times its size. Every report that is kept warm adds up to roughly 6MB.
_ENCODED_MAX_BYTES = 12 * 1024 * 1024
_encoded: "OrderedDict[str, list]" = OrderedDict()
_encoded_lock = threading.Lock()


def _encode(payload: Any) -> bytes:
    return json.dumps(
        payload, default=_json_default, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _encoded_body(key: str, payload: Any, want_gzip: bool) -> tuple:
    """(body, gzipped) for `payload`, reusing earlier encodings of the same object."""
    with _encoded_lock:
        entry = _encoded.get(key)
    if entry is None or entry[0] is not payload:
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
        held = sum(len(e[1]) for e in _encoded.values())
        while len(_encoded) > _ENCODED_MAX_ENTRIES or (
            held > _ENCODED_MAX_BYTES and len(_encoded) > 1
        ):
            _, dropped = _encoded.popitem(last=False)
            held -= len(dropped[1])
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
    key = f"{request.url.path}?{request.url.query}"
    body, gzipped = _encoded_body(key, payload, accepts_gzip)
    if gzipped:
        headers["Content-Encoding"] = "gzip"

    return Response(content=body, media_type="application/json", headers=headers)
