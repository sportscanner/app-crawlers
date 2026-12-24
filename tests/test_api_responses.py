"""Tests for the origin-side gzip JSON response helper.

The response bytes must stay exactly what FastAPI produced before compression
was added, because the market report and venue list payloads are a public
contract.
"""

import gzip
import json
from datetime import date, datetime
from decimal import Decimal

import pytest
from fastapi.encoders import jsonable_encoder
from starlette.requests import Request
from starlette.responses import JSONResponse

from sportscanner.api.responses import json_response

PAYLOAD = {
    "sport": "padel",
    "generated_at": datetime(2026, 11, 4, 7, 30, 15, 123456),
    "history_started": date(2026, 9, 1),
    "median_price_per_hour": Decimal("12.50"),
    "label": "London · all venues",
    "venues": [{"name": f"Venue {i}", "courts": i % 7} for i in range(200)],
}


def make_request(accept_encoding: str, path: str = "/insights/padel", query: str = "") -> Request:
    return Request(
        {
            "type": "http",
            "path": path,
            "query_string": query.encode(),
            "headers": [(b"accept-encoding", accept_encoding.encode())],
        }
    )


def legacy_body(payload) -> bytes:
    """Exactly what FastAPI emitted before the helper existed."""
    return JSONResponse(jsonable_encoder(payload)).body


def test_gzipped_body_matches_the_previous_fastapi_output():
    response = json_response(PAYLOAD, make_request("gzip, deflate, br"))
    assert response.headers["content-encoding"] == "gzip"
    assert response.headers["vary"] == "Accept-Encoding"
    assert gzip.decompress(response.body) == legacy_body(PAYLOAD)


def test_uncompressed_body_matches_the_previous_fastapi_output():
    response = json_response(PAYLOAD, make_request("identity"))
    assert "content-encoding" not in response.headers
    assert response.body == legacy_body(PAYLOAD)


def test_compression_shrinks_a_large_repetitive_payload():
    response = json_response(PAYLOAD, make_request("gzip"))
    assert len(response.body) < len(legacy_body(PAYLOAD)) / 3


def test_small_payloads_are_not_compressed():
    response = json_response({"a": 1}, make_request("gzip"))
    assert "content-encoding" not in response.headers


def test_cache_control_is_passed_through():
    response = json_response(PAYLOAD, make_request("gzip"), "public, max-age=300")
    assert response.headers["cache-control"] == "public, max-age=300"


def test_gzip_is_case_insensitive_in_accept_encoding():
    response = json_response(PAYLOAD, make_request("GZIP"))
    assert response.headers["content-encoding"] == "gzip"


def test_same_cached_object_is_encoded_once(monkeypatch):
    from sportscanner.api import responses

    calls = []
    real = responses._encode
    monkeypatch.setattr(responses, "_encode", lambda p: calls.append(1) or real(p))
    payload = {**PAYLOAD}

    first = json_response(payload, make_request("gzip"))
    second = json_response(payload, make_request("gzip"))
    plain = json_response(payload, make_request("identity"))

    assert len(calls) == 1
    assert first.body == second.body
    assert gzip.decompress(first.body) == plain.body == legacy_body(payload)


def test_a_rebuilt_report_is_encoded_fresh():
    first = {**PAYLOAD, "sport": "padel"}
    second = {**PAYLOAD, "sport": "tennis"}
    assert (
        json.loads(json_response(first, make_request("identity")).body)["sport"]
        == "padel"
    )
    assert (
        json.loads(json_response(second, make_request("identity")).body)["sport"]
        == "tennis"
    )


def test_a_rebuilt_report_replaces_the_old_one():
    """Old copies used to stay in memory until 64 newer responses pushed them out."""
    from sportscanner.api import responses

    responses._encoded.clear()
    for build in range(5):
        latest = {**PAYLOAD, "build": build}
        json_response(latest, make_request("gzip"))
    assert [entry[0] for entry in responses._encoded.values()] == [latest]


def test_urls_do_not_share_an_encoded_body():
    limited = json_response({"n": 1}, make_request("identity", "/venues/", "limit=1"))
    everything = json_response({"n": 2}, make_request("identity", "/venues/"))
    assert limited.body != everything.body


def test_encoded_cache_is_bounded(monkeypatch):
    from sportscanner.api import responses

    responses._encoded.clear()
    for i in range(responses._ENCODED_MAX_ENTRIES + 10):
        json_response({"i": i, "pad": "x" * 2000}, make_request("gzip", query=f"i={i}"))
    assert len(responses._encoded) == responses._ENCODED_MAX_ENTRIES

    monkeypatch.setattr(responses, "_ENCODED_MAX_BYTES", 5000)
    json_response({"i": "last", "pad": "x" * 2000}, make_request("gzip", query="last"))
    assert sum(len(entry[1]) for entry in responses._encoded.values()) <= 5000

    # A body over the limit on its own is still served and kept.
    json_response({"pad": "x" * 9000}, make_request("gzip", query="big"))
    assert len(responses._encoded) == 1
