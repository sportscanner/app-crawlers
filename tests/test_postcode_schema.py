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
