"""US sources for :mod:`gravel.services`: facilities from USGS, people from the Census.

::

    from gravel.services import us

    area = (-84.4, 35.0, -82.7, 35.8)              # west, south, east, north
    places = us.facilities(area, services=["hospital", "fire_station"])
    people = us.population(area)
    print(places.summary())

Both are public-domain federal data and need a network connection. :func:`emergency_departments`
picks out the hospitals that have one, from two Medicare files you download.
``pip install gravel-fragility[datasets]``.
"""

from __future__ import annotations

import io
import json
import warnings
from collections.abc import Iterable
from urllib.parse import urlencode
from urllib.request import Request

from ..datasets import _arcgis
from ..datasets._provenance import Provenance
from ._facilities import Facilities, _pandas, combine
from ._medicare import EmergencyDepartments, emergency_departments
from ._population import Population

__all__ = ["SERVICES", "EmergencyDepartments", "emergency_departments", "facilities", "population"]

ENDPOINT = "https://carto.nationalmap.gov/arcgis/rest/services/structures/MapServer"
SOURCE = "USGS National Structures Dataset"

#: The service types :func:`facilities` can fetch, and what USGS calls each one.
SERVICES: dict[str, str] = {
    "hospital": "Hospitals/Medical Centers",
    "ambulance": "Ambulance Services",
    "fire_station": "Fire Stations/EMS Stations",
    "police": "Police Stations",
    "school": "Schools",
}
_LAYERS = {"hospital": 14, "ambulance": 15, "fire_station": 16, "police": 18, "school": 23}
_FIELDS = "permanent_identifier,name,source_originator,loaddate,address,city,state,zipcode"

CENSUS_ENDPOINT = "https://www2.census.gov/geo/docs/reference/cenpop2020/blkgrp"
CENSUS_SOURCE = "US Census 2020 centers of population, by block group"
CENSUS_DATE = "2020-04-01"

# West, south, east, north of every 2020 block-group center in each state (by FIPS code), from
# the national file. Used to pick which state files an area needs.
_STATES: dict[str, tuple[float, float, float, float]] = {
    "01": (-88.42, 30.23, -84.97, 34.99), "02": (-175.49, 53.86, -130.03, 71.31),
    "04": (-114.80, 31.33, -109.05, 37.00), "05": (-94.56, 33.04, -89.80, 36.50),
    "06": (-124.27, 32.54, -114.35, 41.96), "08": (-108.93, 37.04, -102.12, 40.99),
    "09": (-73.73, 40.99, -71.80, 42.04), "10": (-75.79, 38.45, -75.05, 39.84),
    "11": (-77.11, 38.81, -76.91, 38.99), "12": (-87.51, 24.54, -80.01, 30.99),
    "13": (-85.58, 30.39, -80.84, 34.99), "15": (-175.87, 19.04, -154.83, 27.79),
    "16": (-117.04, 42.03, -111.06, 48.83), "17": (-91.44, 37.00, -87.40, 42.50),
    "18": (-87.95, 37.85, -84.80, 41.76), "19": (-96.56, 40.39, -90.17, 43.49),
    "20": (-101.91, 37.00, -94.60, 39.96), "21": (-89.21, 36.50, -82.09, 39.13),
    "22": (-94.02, 29.06, -88.97, 33.02), "23": (-71.01, 43.08, -66.99, 47.36),
    "24": (-79.47, 37.96, -75.05, 39.72), "25": (-73.44, 41.25, -69.95, 42.88),
    "26": (-90.18, 41.71, -82.37, 48.01), "27": (-97.04, 43.50, -89.96, 48.99),
    "28": (-91.44, 30.21, -88.15, 35.00), "29": (-95.57, 36.04, -89.23, 40.53),
    "30": (-115.95, 44.66, -104.13, 48.96), "31": (-104.02, 40.02, -95.52, 42.93),
    "32": (-120.00, 35.03, -114.05, 41.98), "33": (-72.53, 42.70, -70.72, 45.09),
    "34": (-75.54, 38.91, -73.92, 41.33), "35": (-109.04, 31.79, -103.04, 36.95),
    "36": (-79.72, 40.49, -71.92, 45.00), "37": (-84.26, 33.86, -75.44, 36.56),
    "38": (-104.02, 45.99, -96.60, 48.97), "39": (-84.82, 38.40, -80.52, 42.11),
    "40": (-102.52, 33.75, -94.43, 37.00), "41": (-124.51, 42.02, -116.94, 46.20),
    "42": (-80.52, 39.72, -74.70, 42.26), "44": (-71.83, 41.14, -71.14, 42.02),
    "45": (-83.26, 32.05, -78.61, 35.19), "46": (-103.91, 42.49, -96.46, 45.94),
    "47": (-90.20, 34.98, -81.73, 36.64), "48": (-106.63, 25.86, -93.61, 36.45),
    "49": (-113.89, 37.00, -109.19, 41.97), "50": (-73.35, 42.75, -71.54, 45.01),
    "51": (-83.53, 36.55, -75.33, 39.37), "53": (-124.63, 45.57, -117.04, 49.00),
    "54": (-82.59, 37.24, -77.75, 40.62), "55": (-92.80, 42.49, -86.81, 47.13),
    "56": (-111.03, 41.06, -104.13, 44.93), "72": (-67.90, 17.90, -65.30, 18.54),
}


def _box(bbox) -> tuple[float, float, float, float]:
    try:
        west, south, east, north = (float(v) for v in bbox)
    except (TypeError, ValueError):
        raise ValueError(f"bbox must be (west, south, east, north), got {bbox!r}") from None
    # Everything in the US is north of 15 S, so a box below that has latitude and longitude swapped.
    if not (-180 <= west < east <= 180 and -15 <= south < north <= 90):
        raise ValueError(
            "bbox must be (west, south, east, north) in degrees and inside the US, "
            f"got {(west, south, east, north)}"
        )
    return west, south, east, north


def _get(url: str, timeout: float) -> bytes:
    request = Request(url, headers={"User-Agent": "gravel-fragility"})
    with _arcgis.urlopen(request, timeout=timeout) as response:
        return response.read()


def facilities(
    bbox,
    services: str | Iterable[str] = ("hospital",),
    *,
    endpoint: str | None = None,
    timeout: float = 60.0,
) -> Facilities:
    """Facilities in an area, from the USGS National Structures Dataset.

    ``bbox`` is ``(west, south, east, north)`` in degrees. Make it larger than the area you are
    studying: the nearest hospital is often in the next county. ``services`` is one or more of
    :data:`SERVICES`.

    Each row's ``date`` is when USGS last edited that record, which is not proof that the place is
    still open or still there. Hospitals are *listed* hospitals: USGS does not say which have an
    emergency department, but :func:`emergency_departments` can.

    Warns if a type has none in the area. Raises if USGS cannot be reached, sends fewer records
    than it says it has, or no longer keeps that type where Gravel looks for it.
    """
    pd = _pandas()
    box = _box(bbox)
    wanted = [services] if isinstance(services, str) else list(dict.fromkeys(services))
    unknown = [s for s in wanted if s not in _LAYERS]
    if unknown or not wanted:
        raise ValueError(
            f"unknown services {unknown}; choose from {', '.join(SERVICES)}"
            if unknown else "name at least one service"
        )
    base = (endpoint or ENDPOINT).rstrip("/")

    lists = []
    for service in wanted:
        layer = _LAYERS[service]
        url = f"{base}/{layer}/query"
        count_query = urlencode({
            "where": "1=1", "returnCountOnly": "true", "f": "json", "inSR": "4326",
            "geometry": ",".join(map(str, box)), "geometryType": "esriGeometryEnvelope",
            "spatialRel": "esriSpatialRelIntersects",
        })
        reply = json.loads(_get(f"{url}?{count_query}", timeout))
        if "count" not in reply:
            raise RuntimeError(f"USGS did not return a count of {service} records: {reply}")
        held = json.loads(_get(f"{base}/{layer}?f=json", timeout)).get("name")
        if held != SERVICES[service]:
            raise RuntimeError(
                f"USGS layer {layer} holds {held!r}, not {SERVICES[service]!r}; its service has "
                "changed, so Gravel needs an update"
            )
        expected = int(reply["count"])
        if not expected:
            warnings.warn(f"USGS lists no {service} in this area", stacklevel=2)
            continue

        frame = _arcgis.query_layer(
            base, layer, bbox=box, out_fields=_FIELDS, timeout=timeout, page_size=1000,
            extra_params={"orderByFields": "objectid"},
        ).rename(columns=str.lower)
        if len(frame) != expected:
            raise RuntimeError(
                f"USGS says it has {expected:,} {service} records here but sent {len(frame):,}; "
                "try again"
            )
        edited = pd.to_datetime(frame["loaddate"], unit="ms", errors="coerce")
        parts = frame[["address", "city", "state", "zipcode"]].astype("string").fillna("")
        address = parts["address"].str.cat([parts["city"], parts["state"]], sep=", ")
        records = pd.DataFrame({
            "id": frame["permanent_identifier"], "service": service, "name": frame["name"],
            "lat": frame.geometry.y, "lon": frame.geometry.x, "source": SOURCE,
            "originator": frame["source_originator"], "date": edited,
            "address": address.str.cat(parts["zipcode"], sep=" ").str.strip(" ,"),
        })
        # A blank originator must not be filled in with the source: USGS always names one.
        nameless = records["originator"].astype("string").str.strip().fillna("") == ""
        records.loc[nameless, "source"] = None
        newest = edited.max()
        stamp = Provenance.stamp(
            "usgs_structures", url,
            f"{SERVICES[service]}, newest record {newest.date()}" if pd.notna(newest) else "undated",
        )
        lists.append(Facilities.from_records(records, provenance=(stamp,)))
    return combine(*lists) if lists else Facilities.from_records([])


def population(bbox, *, endpoint: str | None = None, timeout: float = 60.0) -> Population:
    """People living in an area: 2020 Census counts at the center of population of each block group.

    A center of population is where the block group's residents live on average, not the middle of
    its outline. ``bbox`` is ``(west, south, east, north)`` in degrees; a block group is included
    if its center is inside. Covers the 50 states, DC and Puerto Rico.

    Raises ``ValueError`` if the area is outside them.
    """
    pd = _pandas()
    west, south, east, north = _box(bbox)
    needed = [
        fips for fips, (w, s, e, n) in _STATES.items()
        if w <= east and e >= west and s <= north and n >= south
    ]
    base = (endpoint or CENSUS_ENDPOINT).rstrip("/")
    frames, stamps = [], []
    for fips in needed:
        url = f"{base}/CenPop2020_Mean_BG{fips}.txt"
        text = _get(url, timeout).decode("utf-8-sig")
        frame = pd.read_csv(io.StringIO(text), dtype="string")
        expected = {"STATEFP", "COUNTYFP", "TRACTCE", "BLKGRPCE", "POPULATION", "LATITUDE",
                    "LONGITUDE"}
        if not expected <= set(frame.columns):
            raise RuntimeError(f"unexpected contents at {url}: columns {list(frame.columns)}")
        if not text.endswith("\n") or frame[sorted(expected)].isna().any(axis=None):
            raise RuntimeError(f"incomplete file from {url}; try again")
        lat, lon = frame["LATITUDE"].astype(float), frame["LONGITUDE"].astype(float)
        inside = lat.between(south, north) & lon.between(west, east)
        if inside.any():
            frames.append(pd.DataFrame({
                "id": frame["STATEFP"] + frame["COUNTYFP"] + frame["TRACTCE"] + frame["BLKGRPCE"],
                "lat": lat, "lon": lon, "population": frame["POPULATION"].astype(float),
            })[inside])
            stamps.append(Provenance.stamp("census_cenpop2020", url, "2020 Census"))
    if not frames:
        raise ValueError(f"no US Census block groups in {(west, south, east, north)}")
    return Population.from_records(
        pd.concat(frames, ignore_index=True),
        source=CENSUS_SOURCE, date=CENSUS_DATE, provenance=stamps,
    )
