from sportscanner.api.routers.core.schemas import PostcodeAPIResponse


def _payload(region, eastings=325000, northings=673000):
    return {
        "status": 200,
        "result": {
            "postcode": "EH5 2HU",
            "region": region,
            "longitude": -3.2,
            "latitude": 55.97,
            "eastings": eastings,
            "northings": northings,
        },
    }


def test_postcode_outside_england_has_null_region():
    # postcodes.io returns region=null for Scotland, Wales and Northern Ireland.
    parsed = PostcodeAPIResponse(**_payload(region=None))
    assert parsed.result is not None
    assert parsed.result.region is None


def test_postcode_with_null_grid_refs():
    parsed = PostcodeAPIResponse(**_payload(region=None, eastings=None, northings=None))
    assert parsed.result.latitude == 55.97


def test_english_postcode_still_parses():
    parsed = PostcodeAPIResponse(**_payload(region="North East"))
    assert parsed.result.region == "North East"


def _terminated_payload():
    return {
        "status": 404,
        "error": "Postcode not found",
        "terminated": {
            "postcode": "E20 3HB",
            "year_terminated": 2016,
            "month_terminated": 3,
            "longitude": -0.019925,
            "latitude": 51.544217,
        },
    }


def test_terminated_postcode_parses_and_keeps_coordinates():
    from sportscanner.api.routers.venues.utils import postcode_coordinates

    parsed = PostcodeAPIResponse(**_terminated_payload())
    assert parsed.result is None
    assert parsed.terminated.postcode == "E20 3HB"
    assert postcode_coordinates(parsed) == (-0.019925, 51.544217)


def test_live_postcode_coordinates():
    from sportscanner.api.routers.venues.utils import postcode_coordinates

    parsed = PostcodeAPIResponse(**_payload(region="London"))
    assert postcode_coordinates(parsed) == (-3.2, 55.97)


def test_unknown_postcode_has_no_coordinates():
    from sportscanner.api.routers.venues.utils import postcode_coordinates

    assert postcode_coordinates(PostcodeAPIResponse(status=404)) is None


def test_valid_postcode_without_coordinates_has_no_coordinates():
    from sportscanner.api.routers.venues.utils import postcode_coordinates

    parsed = PostcodeAPIResponse(
        status=200,
        result={
            "postcode": "GY9 3XF",
            "region": None,
            "longitude": None,
            "latitude": None,
            "eastings": None,
            "northings": None,
        },
    )
    assert parsed.result.postcode == "GY9 3XF"
    assert postcode_coordinates(parsed) is None


def test_nearby_search_accepts_terminated_postcode(monkeypatch):
    import asyncio

    from sportscanner.api.routers.venues import utils

    async def geocode(postcode):
        return PostcodeAPIResponse(**_terminated_payload())

    captured = {}

    def rows(engine, table, statement):
        captured["params"] = statement.compile().params
        return []

    monkeypatch.setattr(utils, "cache_get_json", lambda key: None)
    monkeypatch.setattr(utils, "cache_set_json", lambda key, value: None)
    monkeypatch.setattr(utils, "geocode_postcode", geocode)
    monkeypatch.setattr(utils.db, "get_all_rows", rows)

    assert asyncio.run(utils.get_venues_near_postcode("E20 3HB")) == []
    assert captured["params"]["lon"] == -0.019925
    assert captured["params"]["lat"] == 51.544217
