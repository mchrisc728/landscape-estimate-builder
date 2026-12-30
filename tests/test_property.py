import pytest

from estimator.property import (
    FOOTPRINTS_URL,
    OPA_URL,
    PARCELS_URL,
    PropertyLookupError,
    check_philadelphia,
    lookup_property,
)


def fake_city(ais=True, parcel=2400, footprints=(900,), opa=None):
    """A stand-in for the city's APIs, keyed by URL."""
    opa = opa if opa is not None else {
        "total_area": 2380, "frontage": 20, "depth": 120, "total_livable_area": 1800,
        "number_stories": 2, "building_code_description": "ROW 2 STY MASONRY",
    }

    def get_json(url, params):
        if url.startswith("https://api.phila.gov/ais/"):
            if not ais:
                return None
            return {"features": [{"properties": {
                "street_address": "100 EXAMPLE ST", "zip_code": "19100",
                "pwd_parcel_id": "123", "opa_account_num": "999999999",
            }}]}
        if url == PARCELS_URL:
            return {"features": [{"attributes": {"gross_area": parcel}}] if parcel else []}
        if url == FOOTPRINTS_URL:
            return {"features": [{"attributes": {"square_ft": a}} for a in footprints]}
        if url == OPA_URL:
            return {"rows": [opa] if opa else []}
        raise AssertionError(url)

    return get_json


def test_yard_is_lot_minus_building_outlines():
    info = lookup_property("100 Example St", fake_city(footprints=(900, 200)))
    assert info.lot_sqft == 2400
    assert info.footprint_sqft == 1100 and info.buildings == 2
    assert info.footprint_source == "building outlines"
    assert info.yard_sqft == 1300
    assert (info.frontage, info.depth, info.stories) == (20, 120, 2)
    assert info.building_type == "Row 2 Sty Masonry"


def test_falls_back_to_living_area_over_stories():
    info = lookup_property("100 Example St", fake_city(footprints=()))
    assert info.footprint_sqft == 900  # 1,800 sq ft living area / 2 stories
    assert info.footprint_source == "living area"
    assert info.yard_sqft == 1500


def test_uses_assessment_lot_size_when_parcel_missing():
    info = lookup_property("100 Example St", fake_city(parcel=None))
    assert info.lot_sqft == 2380


def test_yard_never_negative():
    info = lookup_property("100 Example St", fake_city(parcel=500, footprints=(900,)))
    assert info.yard_sqft == 0


def test_unknown_address():
    with pytest.raises(PropertyLookupError, match="Couldn't find"):
        lookup_property("1 Nowhere Ln", fake_city(ais=False))


def test_no_lot_size_anywhere():
    with pytest.raises(PropertyLookupError, match="no lot size"):
        lookup_property("100 Example St", fake_city(parcel=None, opa={"frontage": 0}))


@pytest.mark.parametrize("address", [
    "100 Example St",
    "100 Example St, Philadelphia, PA 19100",
    "100 Example St, Phila PA",
    "100 Example St 19100",
])
def test_philadelphia_addresses_accepted(address):
    assert check_philadelphia(address)


@pytest.mark.parametrize("address", [
    "100 Example Ave, Pittsburgh, PA 15222",
    "100 Example Ave, Harrisburg PA",
    "100 Example Ave 15222",
    "   ",
])
def test_other_places_rejected(address):
    with pytest.raises(PropertyLookupError):
        check_philadelphia(address)
