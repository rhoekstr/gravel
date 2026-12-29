"""Real data for examples 12 to 15: roads, hospitals, people and flood zones in western North Carolina.

The study area is the eight westernmost counties, about 237,000 people. The map reaches into
Georgia, South Carolina, Tennessee and Asheville, because the nearest hospital is often there.

Everything downloads itself except the roads. Those come from OpenStreetMap and need the
``osmium`` command (``brew install osmium-tool`` or ``apt install osmium-tool``)::

    for state in north-carolina south-carolina georgia tennessee; do
      curl -LO https://download.geofabrik.de/north-america/us/$state-latest.osm.pbf
      osmium extract -b -84.4,34.85,-82.45,35.85 $state-latest.osm.pbf -o part-$state.osm.pbf
    done
    osmium merge part-*.osm.pbf -o area.osm.pbf
    osmium tags-filter area.osm.pbf w/highway -o western_nc.osm.pbf

The four downloads are about 1.2 GB; the result is about 25 MB. The examples need about 7 GB of
memory. Install with ``pip install "gravel-fragility[viz]"``.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from gravel import services
from gravel.datasets import nfhl, osm
from gravel.services import us

AREA = (-84.4, 34.85, -82.45, 35.85)  # west, south, east, north
COUNTIES = {
    "37039": "Cherokee", "37043": "Clay", "37075": "Graham", "37087": "Haywood",
    "37099": "Jackson", "37113": "Macon", "37173": "Swain", "37175": "Transylvania",
}


def load_roads(path):
    """The full road map with travel times, and OpenStreetMap's tags for each edge."""
    graph, tags = osm.load_with_metadata(path)
    print(f"roads: {graph.node_count:,} nodes, {graph.edge_count:,} directed edges")
    return graph, tags


def load_people():
    """Everyone in the eight counties, by block group."""
    everyone = us.population(AREA)
    inside = everyone.table["id"].str[:5].isin(COUNTIES)
    return services.Population.from_records(
        everyone.table[inside], source=everyone.source, date=everyone.date,
        provenance=everyone.provenance)


def load_hospitals():
    """Every hospital USGS lists on this map, with two records corrected.

    We looked up each hospital these examples rely on. One had moved and one had closed.
    """
    hospitals = us.facilities(AREA, services="hospital")
    return hospitals.correct(
        "52ee0be4-1d20-4c3b-bccf-cd14c476e8f7", 35.19275, -83.35977,
        address="124 One Center Court, Franklin, NC 28734",
        source="Mission Health, location from OpenStreetMap", date="2026-12-25",
        note="Angel Medical Center moved to a new building in September 2022",
    ).close(
        "fcbdeb8a-8dd2-42ef-bd2c-49fb7e75c1a4",
        source="North Carolina Health News", date="2024-11-30",
        note="Mission Health closed Asheville Specialty Hospital for good",
    )


def emergency_only(hospitals, medicare, released, visits=None):
    """Just the hospitals with an emergency department, by Medicare's records.

    ``us.emergency_departments`` says where to download the two files.
    """
    result = us.emergency_departments(
        hospitals, medicare, released=released, visits=visits,
        # A campus of Greenville Memorial. Its emergency department reopened in March 2023:
        # healthcarefacilitiestoday.com/posts/Prisma-Health-Reopens-Emergency-Department-at-North-Greenville-Hospital--28426
        same_as={"7bceecd4-878c-40a6-a25a-023b043d38ee": "420078",
                 # Park Ridge Health became AdventHealth Hendersonville in 2019, at the same address.
                 "fe0c753d-e877-49c4-b4d0-8cd2bceb1ee4": "340023"},
    )
    print(result.summary())
    return result.facilities


def flood_chances(graph, tags, folder="western_nc_flood"):
    """The chance each road closes if every mapped flood zone floods at once.

    Returns two arrays: bridges stay open, and bridges flood like any other road. The chances are
    ``nfhl.EVENT_CLOSURE``: 90% in most 100-year zones and 25% in 500-year ones. They are
    illustrative, not FEMA figures.
    """
    zones = _flood_zones(Path(folder))
    bridges = np.asarray(osm.elevated_edges(tags), bool)
    return (nfhl.edge_probabilities(graph, zones, elevated=bridges),
            nfhl.edge_probabilities(graph, zones))


def _flood_zones(folder):
    """FEMA's zones, fetched in small tiles because its server drops large requests, and saved."""
    folder.mkdir(exist_ok=True)
    west, south, east, north = AREA
    corners = [(round(x, 2), round(y, 2)) for x in np.arange(west, east - 1e-6, 0.1)
               for y in np.arange(south, north - 1e-6, 0.1)]

    def tile(corner):
        x, y = corner
        saved = folder / f"{x:.2f}_{y:.2f}.parquet"
        for attempt in range(6):
            if saved.exists():
                break
            try:
                found, _ = nfhl.fetch(
                    (x, y, round(x + 0.1, 2), round(y + 0.1, 2)), timeout=90,
                    where="FLD_ZONE <> 'X' OR ZONE_SUBTY LIKE '%0.2 PCT%'")
                found.to_parquet(saved)
            except Exception as error:
                if attempt == 5:
                    raise RuntimeError(f"FEMA did not send {corner}; run this again") from error
                time.sleep(3 * (attempt + 1))
        return gpd.read_parquet(saved)

    with ThreadPoolExecutor(4) as pool:
        tiles = list(pool.map(tile, corners))
    zones = gpd.GeoDataFrame(pd.concat(tiles, ignore_index=True), crs="EPSG:4326")
    zones = zones.drop_duplicates("geometry", ignore_index=True)
    print(f"flood zones: {len(zones):,}")
    return zones


def hospital_key():
    """What a hospital looks like on the map, for a legend."""
    from matplotlib.lines import Line2D

    square = Line2D([], [], ls="", marker="s", ms=9, mfc="#191919", mec="white")
    return square, Line2D([], [], ls="", marker="+", ms=5.5, mec="white", mew=1.6)


def draw_base_map(ax, graph, tags, hospitals):
    """Main roads in gray and hospitals as black squares with a white cross."""
    from matplotlib.collections import LineCollection

    highway = np.asarray(tags.get("highway"))
    main = np.flatnonzero(np.isin(highway, ["motorway", "trunk", "primary"]))
    source, target, _ = (np.asarray(v) for v in graph.to_coo())
    lon_lat = np.asarray(graph.node_coordinates())[:, ::-1]
    lines = np.stack([lon_lat[source[main]], lon_lat[target[main]]], axis=1)
    ax.add_collection(LineCollection(lines, colors="#c9c9c9", linewidths=0.6, zorder=1))
    at = hospitals.table["lon"], hospitals.table["lat"]
    ax.scatter(*at, marker="s", s=75, c="#191919", edgecolors="white", linewidths=1, zorder=4)
    ax.scatter(*at, marker="+", s=30, c="white", linewidths=1.6, zorder=5)
    ax.set(xlim=(-84.4, -82.45), ylim=(34.85, 35.85), xticks=[], yticks=[])
    ax.set_aspect(1 / np.cos(np.radians(35.35)))
    for side in ax.spines.values():
        side.set_visible(False)
