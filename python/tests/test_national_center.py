"""The national script must start each county from its main road network."""
import sys
from pathlib import Path

import gravel
import numpy as np
import pytest

pytest.importorskip("geopandas")
pytest.importorskip("scipy")
shapely = pytest.importorskip("shapely")
pytest.importorskip("pyproj")

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from national_fragility import center_on_main_roads  # noqa: E402

COUNTY = shapely.box(-83.1, 34.9, -82.9, 35.1)


def network(roads, coords):
    """Graph from (u, v) one-way roads and (lat, lon) points."""
    src, dst = (np.array(x) for x in zip(*roads, strict=True))
    return gravel.Graph.from_coo(len(coords), src, dst, np.ones(len(src)), np.array(coords, dtype=float))


def both_ways(*roads):
    return [*roads, *((v, u) for u, v in roads)]


# Points 0-3 are the county's main road; 4-5 are a driveway beside the centroid (35.0, -83.0).
MAIN = [(35.01, -83.03), (35.01, -83.01), (35.01, -82.99), (35.01, -82.97)]
DRIVEWAY = [(35.0, -83.0), (35.0001, -83.0)]
MAIN_ROADS = both_ways((0, 1), (1, 2), (2, 3))


def test_center_leaves_a_fragment_for_the_main_roads():
    graph = network(MAIN_ROADS + both_ways((4, 5)), MAIN + DRIVEWAY)
    lat, lon, moved = center_on_main_roads(graph, COUNTY, 35.0, -83.0, 30000)
    assert (lat, lon) in MAIN[1:3]
    assert moved == pytest.approx(1436, abs=10)


def test_center_stays_when_its_road_leads_to_the_main_roads():
    """A one-way street out to the main road is a fine place to start; nothing should move."""
    graph = network(MAIN_ROADS + both_ways((4, 5)) + [(4, 1)], MAIN + DRIVEWAY)
    assert center_on_main_roads(graph, COUNTY, 35.0, -83.0, 30000) == (35.0, -83.0, 0.0)


def test_center_moves_off_a_road_that_cannot_reach_the_main_roads():
    graph = network(MAIN_ROADS + both_ways((4, 5)) + [(1, 4)], MAIN + DRIVEWAY)
    assert center_on_main_roads(graph, COUNTY, 35.0, -83.0, 30000)[2] > 0


def test_center_moves_when_no_road_is_within_the_radius():
    graph = network(MAIN_ROADS, MAIN)
    assert center_on_main_roads(graph, COUNTY, 35.0, -83.0, 100)[2] > 100


def test_larger_network_outside_the_county_does_not_attract_the_center():
    outside = [(36.0, -83.0 + i / 100) for i in range(8)]
    roads = MAIN_ROADS + both_ways((4, 5), *((i, i + 1) for i in range(6, 13)))
    lat, _, _ = center_on_main_roads(network(roads, MAIN + DRIVEWAY + outside), COUNTY, 35.0, -83.0, 30000)
    assert lat < 35.1
