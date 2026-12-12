"""Geographic validation against a configurable reference point and radius.

No live geocoder is used in the prototype. An offline lookup of approximate
postcode-AREA and town centroids gives an indicative distance. Anything that
cannot be located, or falls near the boundary, goes to MANUAL location review
rather than being presented as verified.

Production: swap OfflineGeocoder for a GeocoderAdapter backed by e.g.
postcodes.io / Ordnance Survey Places API (see docs/ARCHITECTURE.md).
"""
from __future__ import annotations

import math
import re
from typing import Protocol

from .config import Geography
from .models import LocationCheck, LocationStatus

# Approximate centroids (principal town of each postcode area). Indicative only.
POSTCODE_AREAS: dict[str, tuple[float, float]] = {
    "LS": (53.80, -1.55), "BD": (53.79, -1.75), "HX": (53.72, -1.86), "HD": (53.65, -1.78),
    "WF": (53.68, -1.50), "HG": (54.00, -1.54), "YO": (53.96, -1.08), "S": (53.38, -1.47),
    "DN": (53.52, -1.13), "HU": (53.74, -0.33), "M": (53.48, -2.24), "OL": (53.54, -2.12),
    "BB": (53.75, -2.48), "BL": (53.58, -2.43), "SK": (53.41, -2.16), "WN": (53.55, -2.63),
    "PR": (53.76, -2.70), "DL": (54.52, -1.55), "TS": (54.57, -1.23), "NE": (54.97, -1.61),
    "SR": (54.91, -1.38), "DH": (54.78, -1.57), "LA": (54.05, -2.80), "CA": (54.89, -2.93),
    "L": (53.41, -2.98), "WA": (53.39, -2.59), "CH": (53.19, -2.89), "LN": (53.23, -0.54),
    "NG": (52.95, -1.15), "DE": (52.92, -1.48), "LE": (52.64, -1.13), "CV": (52.41, -1.51),
    "B": (52.49, -1.89), "ST": (53.00, -2.18), "PE": (52.57, -0.24), "NR": (52.63, 1.30),
    "CB": (52.21, 0.12), "BS": (51.45, -2.59), "CF": (51.48, -3.18), "G": (55.86, -4.25),
    "EH": (55.95, -3.19), "EC": (51.52, -0.09), "WC": (51.52, -0.12), "E": (51.53, -0.03),
    "N": (51.57, -0.11), "NW": (51.55, -0.18), "SE": (51.47, -0.05), "SW": (51.46, -0.17),
    "W": (51.51, -0.22), "OX": (51.75, -1.26), "MK": (52.04, -0.76),
}

TOWNS: dict[str, tuple[float, float]] = {
    "leeds": (53.80, -1.55), "bradford": (53.79, -1.75), "wakefield": (53.68, -1.50),
    "harrogate": (53.99, -1.54), "york": (53.96, -1.08), "sheffield": (53.38, -1.47),
    "hull": (53.74, -0.33), "doncaster": (53.52, -1.13), "huddersfield": (53.65, -1.78),
    "halifax": (53.72, -1.86), "barnsley": (53.55, -1.48), "rotherham": (53.43, -1.36),
    "keighley": (53.87, -1.91), "skipton": (53.96, -2.02), "ilkley": (53.93, -1.82),
    "otley": (53.91, -1.69), "wetherby": (53.93, -1.39), "castleford": (53.72, -1.36),
    "pontefract": (53.69, -1.31), "selby": (53.78, -1.07), "dewsbury": (53.69, -1.63),
    "batley": (53.71, -1.63), "morley": (53.74, -1.60), "pudsey": (53.80, -1.66),
    "ripon": (54.14, -1.52), "scarborough": (54.28, -0.40), "whitby": (54.49, -0.61),
    "manchester": (53.48, -2.24), "oldham": (53.54, -2.12), "rochdale": (53.62, -2.16),
    "bolton": (53.58, -2.43), "preston": (53.76, -2.70), "liverpool": (53.41, -2.98),
    "darlington": (54.52, -1.55), "middlesbrough": (54.57, -1.23), "newcastle": (54.97, -1.61),
    "sunderland": (54.91, -1.38), "durham": (54.78, -1.57), "lincoln": (53.23, -0.54),
    "nottingham": (52.95, -1.15), "derby": (52.92, -1.48), "leicester": (52.64, -1.13),
    "birmingham": (52.49, -1.89), "london": (51.51, -0.13), "bristol": (51.45, -2.59),
    "cardiff": (51.48, -3.18), "glasgow": (55.86, -4.25), "edinburgh": (55.95, -3.19),
    "norwich": (52.63, 1.30), "cambridge": (52.21, 0.12), "kendal": (54.33, -2.75),
}

POSTCODE_AREA_RE = re.compile(r"\b([A-Z]{1,2})\d[A-Z\d]?\s*\d[A-Z]{2}\b", re.IGNORECASE)
OUTWARD_RE = re.compile(r"\b([A-Z]{1,2})\d{1,2}[A-Z]?\b")


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 3958.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


class GeocoderAdapter(Protocol):
    def locate(self, postcode: str | None, address: str | None) -> tuple[float, float, str] | None: ...


class OfflineGeocoder:
    """Approximate offline lookup. Returns (lat, lon, matched_on) or None."""

    def locate(self, postcode: str | None, address: str | None) -> tuple[float, float, str] | None:
        # A named town is more precise than a (large) postcode area; when several towns appear
        # ("Leeds Road, Bradford") the last one - nearest the postcode - is used.
        if address:
            low = address.lower()
            hits = [(m.start(), t) for t in TOWNS for m in re.finditer(rf"\b{t}\b", low)]
            if hits:
                town = max(hits)[1]
                lat, lon = TOWNS[town]
                return lat, lon, f"town '{town.title()}'"
        for source in (postcode, address):
            if not source:
                continue
            m = POSTCODE_AREA_RE.search(source)
            if m and m.group(1).upper() in POSTCODE_AREAS:
                area = m.group(1).upper()
                lat, lon = POSTCODE_AREAS[area]
                return lat, lon, f"postcode area {area}"
        if address:
            m = OUTWARD_RE.search(address.upper())
            if m and m.group(1) in POSTCODE_AREAS:
                lat, lon = POSTCODE_AREAS[m.group(1)]
                return lat, lon, f"partial postcode area {m.group(1)}"
        return None


def check_location(
    postcode: str | None, address: str | None, geo: Geography, geocoder: GeocoderAdapter | None = None,
    free_text: str | None = None,
) -> LocationCheck:
    geocoder = geocoder or OfflineGeocoder()
    hit = geocoder.locate(postcode, address) or (geocoder.locate(None, free_text) if free_text else None)
    if hit is None:
        return LocationCheck(
            status=LocationStatus.UNKNOWN,
            note="Site location could not be determined - manual location review required.",
        )
    lat, lon, matched = hit
    dist = round(haversine_miles(geo.reference_lat, geo.reference_lon, lat, lon), 1)
    lo, hi = geo.radius_miles - geo.borderline_margin_miles, geo.radius_miles + geo.borderline_margin_miles
    if dist <= lo:
        status, note = LocationStatus.WITHIN_AREA, f"Approx. {dist} miles from {geo.reference_name}."
    elif dist >= hi:
        status, note = LocationStatus.OUTSIDE_AREA, f"Approx. {dist} miles from {geo.reference_name} (limit {geo.radius_miles})."
    else:
        status = LocationStatus.BORDERLINE
        note = (f"Approx. {dist} miles - within ±{geo.borderline_margin_miles} mi of the {geo.radius_miles}-mile limit; "
                "approximate lookup cannot decide. Manual review required.")
    return LocationCheck(status=status, distance_miles=dist, matched_on=matched, note=note)
