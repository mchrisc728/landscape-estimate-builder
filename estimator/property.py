"""Look up a Philadelphia property's lot size and building footprint from public city data.

Three free, keyless City of Philadelphia sources:

1. AIS (address search) turns a typed address into the city's parcel ids.
2. PWD parcels give the lot's area; L&I building footprints give the outline area
   of every building on that parcel (house, garage, shed).
3. OPA property assessments add frontage, depth, stories and building type.

Yard ~= lot area - building footprints. It still includes driveways, patios and
walks, so treat it as a starting point, not a measurement.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable
from urllib.parse import quote

import requests

AIS_URL = "https://api.phila.gov/ais/v1/search/{address}"
ARCGIS = "https://services.arcgis.com/fLeGjb7u4uXqeF9q/arcgis/rest/services"
PARCELS_URL = ARCGIS + "/PWD_PARCELS/FeatureServer/0/query"
FOOTPRINTS_URL = ARCGIS + "/LI_BUILDING_FOOTPRINTS/FeatureServer/0/query"
OPA_URL = "https://phl.carto.com/api/v2/sql"

PHILLY_NAMES = {"philadelphia", "phila", "philly"}
ZIP = re.compile(r"\b(\d{5})(?:-\d{4})?\b")

GetJson = Callable[[str, dict | None], dict | None]


class PropertyLookupError(Exception):
    """The address couldn't be looked up; the message is safe to show the user."""


@dataclass
class PropertyInfo:
    address: str
    zip_code: str
    lot_sqft: int | None
    footprint_sqft: int | None
    footprint_source: str  # "building outlines", "living area" or ""
    buildings: int = 0
    frontage: float | None = None
    depth: float | None = None
    stories: int | None = None
    building_type: str = ""

    @property
    def yard_sqft(self) -> int | None:
        if self.lot_sqft is None or self.footprint_sqft is None:
            return None
        return max(self.lot_sqft - self.footprint_sqft, 0)

    def to_dict(self) -> dict:
        return {
            "address": self.address,
            "zip_code": self.zip_code,
            "lot_sqft": self.lot_sqft,
            "footprint_sqft": self.footprint_sqft,
            "footprint_source": self.footprint_source,
            "buildings": self.buildings,
            "yard_sqft": self.yard_sqft,
            "frontage": self.frontage,
            "depth": self.depth,
            "stories": self.stories,
            "building_type": self.building_type,
        }


def _get_json(url: str, params: dict | None = None) -> dict | None:
    """GET JSON; None for a 404. Raises PropertyLookupError on network trouble."""
    try:
        resp = requests.get(url, params=params, timeout=15)
    except requests.RequestException:
        raise PropertyLookupError("Couldn't reach the city's property data. Try again in a minute.")
    if resp.status_code == 404:
        return None
    if not resp.ok:
        raise PropertyLookupError("The city's property data returned an error. Try again in a minute.")
    return resp.json()


def check_philadelphia(address: str) -> str:
    """Reject addresses that are clearly outside Philadelphia; return the cleaned text."""
    address = " ".join(address.split())
    if not address:
        raise PropertyLookupError("Enter the job address first.")
    zips = ZIP.findall(address)
    if zips and not zips[-1].startswith("191"):
        raise PropertyLookupError("Lot lookup only covers Philadelphia addresses for now.")
    parts = [p.strip().lower() for p in address.split(",")[1:]]
    for part in parts:
        words = set(re.sub(r"[^a-z ]", " ", part).split()) - {"pa", "penn", "pennsylvania"}
        if words and not words & PHILLY_NAMES:
            raise PropertyLookupError("Lot lookup only covers Philadelphia addresses for now.")
    return address


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def lookup_property(address: str, get_json: GetJson = _get_json) -> PropertyInfo:
    address = check_philadelphia(address)

    found = get_json(AIS_URL.format(address=quote(address, safe="")), None)
    features = (found or {}).get("features") or []
    if not features:
        raise PropertyLookupError(f"Couldn't find \"{address}\" in Philadelphia's address list.")
    ais = features[0]["properties"]
    parcel_id = str(ais.get("pwd_parcel_id") or "")
    opa_account = str(ais.get("opa_account_num") or "")

    lot = None
    if parcel_id.isdigit():
        parcels = get_json(PARCELS_URL, {
            "where": f"PARCELID={parcel_id}",
            "outFields": "gross_area",
            "returnGeometry": "false",
            "f": "json",
        })
        rows = (parcels or {}).get("features") or []
        if rows:
            lot = _number(rows[0]["attributes"].get("gross_area"))

    footprint, buildings = None, 0
    if parcel_id.isdigit():
        outlines = get_json(FOOTPRINTS_URL, {
            "where": f"parcel_id_num='{parcel_id}'",
            "outFields": "square_ft",
            "returnGeometry": "false",
            "f": "json",
        })
        areas = [
            _number(row["attributes"].get("square_ft"))
            for row in (outlines or {}).get("features") or []
        ]
        areas = [a for a in areas if a]
        if areas:
            footprint, buildings = sum(areas), len(areas)

    opa = {}
    if opa_account.isdigit():
        result = get_json(OPA_URL, {
            "q": (
                "SELECT total_area, frontage, depth, total_livable_area, number_stories, "
                "building_code_description FROM opa_properties_public "
                f"WHERE parcel_number = '{opa_account}'"
            )
        })
        opa = ((result or {}).get("rows") or [{}])[0]

    lot = lot or _number(opa.get("total_area"))
    stories = int(opa["number_stories"]) if _number(opa.get("number_stories")) else None
    source = "building outlines" if footprint else ""
    if not footprint and _number(opa.get("total_livable_area")):
        footprint = _number(opa["total_livable_area"]) / (stories or 1)
        source = "living area"

    if lot is None:
        raise PropertyLookupError(f"Found {ais.get('street_address', address)}, but the city has no lot size for it.")

    return PropertyInfo(
        address=ais.get("street_address") or address,
        zip_code=ais.get("zip_code") or "",
        lot_sqft=round(lot),
        footprint_sqft=round(footprint) if footprint else None,
        footprint_source=source,
        buildings=buildings,
        frontage=_number(opa.get("frontage")),
        depth=_number(opa.get("depth")),
        stories=stories,
        building_type=(opa.get("building_code_description") or "").strip().title(),
    )
