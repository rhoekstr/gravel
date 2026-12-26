"""HazardRule.INTERSECTS: roads that cross a hazard zone without ending inside it."""

import gc
import importlib.util
from pathlib import Path

import gravel
import numpy as np
import pytest
from gravel.datasets import nfhl, nri, shakemap, usdm
from gravel.datasets._hazard import hazard_edge_probabilities

INTERSECTS = gravel.HazardRule.INTERSECTS
BOTH_ENDPOINTS = gravel.HazardRule.BOTH_ENDPOINTS
SWAIN = Path(__file__).resolve().parents[2] / "tests" / "data" / "swain_county.osm.pbf"
requires_geopandas = pytest.mark.skipif(
    importlib.util.find_spec("geopandas") is None, reason="geopandas not installed"
)


def _two_way(n, roads, coords):
    u, v = np.array(roads, dtype=np.uint32).T
    return gravel.Graph.from_coo(
        n, np.r_[u, v], np.r_[v, u], np.ones(2 * len(u)), np.asarray(coords, dtype=np.float64)
    )


def _polygon(vertices):
    p = gravel.Polygon()
    p.vertices = [gravel.Coord(float(a), float(b)) for a, b in vertices]
    return p


def _crossing_case():
    """0 -> 1 crosses a strip at lon 5; the strip contains no node."""
    g = _two_way(2, [(0, 1)], [[0, 0], [0, 10]])
    return g, [(-1, 4.9), (-1, 5.1), (1, 5.1), (1, 4.9)]


def test_default_rule_catches_a_road_that_crosses():
    g, strip = _crossing_case()
    zones = [(_polygon(strip), 0.6)]
    assert hazard_edge_probabilities(g, zones, rule=BOTH_ENDPOINTS).tolist() == [0.0, 0.0]
    assert hazard_edge_probabilities(g, zones).tolist() == [0.6, 0.6]
    assert gravel.edges_in_polygon(g, zones[0][0], BOTH_ENDPOINTS) == []
    assert gravel.edges_in_polygon(g, zones[0][0]) == [(0, 1), (1, 0)]


def test_simplified_graph_uses_the_real_road_shape():
    # A U-shaped road 0-1-2-3 with spurs that keep 0 and 3 as junctions. Simplifying merges the U
    # into one edge whose straight chord runs along lat 0.
    coords = [[0, 0], [2, 0], [2, 4], [0, 4], [-1, 0], [-1, -1], [-1, 4], [-1, 5]]
    roads = [(0, 1), (1, 2), (2, 3), (0, 4), (0, 5), (3, 6), (3, 7)]
    cfg = gravel.SimplificationConfig()
    cfg.estimate_degradation = False
    cfg.preserve_bridges = False  # every road here is a bridge; let the U collapse
    s = gravel.simplify_graph(_two_way(8, roads, coords), config=cfg)
    top = [(_polygon([(1.5, 1.9), (1.5, 2.1), (2.5, 2.1), (2.5, 1.9)]), 1.0)]

    assert hazard_edge_probabilities(s.graph, top, rule=INTERSECTS).sum() == 0
    p = hazard_edge_probabilities(s.graph, top, rule=INTERSECTS, geometry=s.edge_geometry)
    src, tgt, _ = s.graph.to_coo()
    ids = np.asarray(s.new_to_original)
    assert {frozenset(e) for e in zip(ids[src[p > 0]], ids[tgt[p > 0]], strict=True)} == {
        frozenset((0, 3))
    }
    assert p.sum() == 2  # both directions


def test_scenario_config_carries_rule_and_geometry():
    coords = [[r * 0.01, c * 0.01] for r in range(5) for c in range(5)]
    roads = [(r * 5 + c, r * 5 + c + 1) for r in range(5) for c in range(4)]
    roads += [(r * 5 + c, r * 5 + c + 5) for r in range(4) for c in range(5)]
    g = _two_way(25, roads, coords)
    ch = gravel.build_ch(g)
    idx = gravel.ShortcutIndex(ch)
    cfg = gravel.ScenarioConfig()
    cfg.baseline.boundary = _polygon([(-1, -1), (-1, 1), (1, 1), (1, -1)])
    cfg.baseline.od_sample_count = 5
    cfg.hazard_footprint = _polygon([(-1, 0.014), (-1, 0.016), (1, 0.016), (1, 0.014)])
    assert cfg.hazard_rule == INTERSECTS
    assert gravel.scenario_fragility(g, ch, idx, cfg).edges_blocked == 10
    cfg.hazard_rule = BOTH_ENDPOINTS
    assert gravel.scenario_fragility(g, ch, idx, cfg).edges_blocked == 0
    cfg.hazard_rule = INTERSECTS

    # The config copies the geometry, so the source object may go away; a wrong length is rejected.
    other = gravel.simplify_graph(_two_way(3, [(0, 1), (0, 2)], [[0, 0], [0, 1], [1, 0]]))
    cfg.edge_geometry = other.edge_geometry
    del other
    gc.collect()
    with pytest.raises(ValueError, match="one polyline per graph edge"):
        gravel.scenario_fragility(g, ch, idx, cfg)


@requires_geopandas
def test_every_dataset_accepts_the_rule():
    import geopandas as gpd
    from shapely.geometry import Polygon

    g, strip = _crossing_case()
    shape = Polygon([(lon, lat) for lat, lon in strip])
    cases = [
        (nfhl, "FLD_ZONE", "AE"), (shakemap, "mmi", 8.2), (usdm, "DM", 4),
        (nri, "RISK_RATNG", "Very High"),
    ]
    for module, field, value in cases:
        frame = gpd.GeoDataFrame({field: [value]}, geometry=[shape], crs="EPSG:4326")
        assert module.edge_probabilities(g, frame).min() > 0, module.__name__
        p = module.edge_probabilities(g, frame, rule=BOTH_ENDPOINTS, geometry=None)
        assert p.max() == 0, module.__name__


def _check_against_shapely(g, geometry, polygons):
    import shapely

    if geometry is None:
        src, tgt, _ = g.to_coo()
        xy = g.node_coordinates()[:, ::-1]
        lines = shapely.linestrings(np.stack([xy[src], xy[tgt]], axis=1))
    else:
        owner = np.repeat(np.arange(geometry.edge_count), np.diff(geometry.offsets.astype(np.int64)))
        lines = shapely.linestrings(geometry.points[:, ::-1], indices=owner)
    flagged = 0
    for vertices in polygons:
        shape = shapely.Polygon([(lon, lat) for lat, lon in vertices])
        assert shape.is_valid
        shapely.prepare(shape)
        expected = shapely.intersects(shape, lines)
        got = hazard_edge_probabilities(
            g, [(_polygon(vertices), 1.0)], rule=INTERSECTS, geometry=geometry
        )
        np.testing.assert_array_equal(got == 1.0, expected)
        flagged += int(expected.sum())
    assert flagged > 0


def _star(center, radius, sides, rng):
    angle = np.linspace(0, 2 * np.pi, sides, endpoint=False)
    r = radius * rng.uniform(0.3, 1.0, sides)
    return list(zip(center[0] + r * np.sin(angle), center[1] + r * np.cos(angle), strict=True))


@requires_geopandas
def test_matches_shapely_on_a_random_graph():
    rng = np.random.default_rng(5)
    roads = rng.integers(0, 200, size=(600, 2))
    g = _two_way(200, roads[roads[:, 0] != roads[:, 1]], rng.random((200, 2)))
    _check_against_shapely(
        g, None, [_star(rng.random(2), 0.2, int(rng.integers(3, 300)), rng) for _ in range(50)]
    )


@requires_geopandas
@pytest.mark.skipif(not (gravel.HAS_OSM and SWAIN.exists()), reason="needs OSM + Swain extract")
def test_matches_shapely_on_swain_county():
    rng = np.random.default_rng(6)
    g = gravel.datasets.osm.load(str(SWAIN))
    cfg = gravel.SimplificationConfig()
    cfg.estimate_degradation = False
    s = gravel.simplify_graph(g, config=cfg)
    nodes = g.node_coordinates()

    def strip():  # 3 km x 20 m, randomly oriented through a random node
        lat, lon = nodes[rng.integers(len(nodes))]
        t = rng.uniform(0, np.pi)
        along, across = np.array([np.cos(t), np.sin(t)]) * 1500, np.array([-np.sin(t), np.cos(t)]) * 10
        corners = (along + across, along - across, -along - across, -along + across)
        scale = 111320 * np.cos(np.radians(lat))
        return [(lat + y / 111320, lon + x / scale) for x, y in corners]

    for graph, geometry in ((g, None), (s.graph, s.edge_geometry)):
        zones = [strip() for _ in range(15)]
        zones += [_star(nodes[rng.integers(len(nodes))], 0.02, 500, rng) for _ in range(5)]
        _check_against_shapely(graph, geometry, zones)


# --- Elevated roads (road bridges) -------------------------------------------------------------


def test_elevated_edges_stay_at_baseline():
    g, strip = _crossing_case()
    zones = [(_polygon(strip), 0.6)]
    assert hazard_edge_probabilities(g, zones, elevated=[True, False]).tolist() == [0.0, 0.6]
    assert hazard_edge_probabilities(g, zones, baseline=0.1, elevated=np.ones(2)).tolist() == [0.1, 0.1]
    assert gravel.edges_in_polygon(g, zones[0][0], elevated=[True, False]) == [(1, 0)]
    with pytest.raises(ValueError, match="one flag per graph edge"):
        hazard_edge_probabilities(g, zones, elevated=[True] * 3)
    # Geometry built without elevated_edges has no flags; that must not pass as "no bridges".
    plain = gravel.simplify_graph(g).edge_geometry
    assert plain.elevated.size == 0
    with pytest.raises(ValueError, match="elevated flags are empty"):
        hazard_edge_probabilities(g, zones, elevated=plain.elevated)


def test_hazard_inputs_that_cannot_work_are_refused():
    g, strip = _crossing_case()
    zone = _polygon(strip)
    for kw in ({}, {"baseline": -0.1}):
        with pytest.raises(ValueError, match="between 0 and 1"):
            hazard_edge_probabilities(g, [(zone, 0.5 if kw else 30.0)], **kw)
    with pytest.raises(ValueError, match="between 0 and 1"):
        hazard_edge_probabilities(g, [(zone, float("nan"))])
    with pytest.raises(ValueError, match="True/False"):  # how a CSV spells it
        hazard_edge_probabilities(g, [(zone, 0.5)], elevated=np.array(["False", "False"]))
    source, target, weight = g.to_coo()
    bare = gravel.Graph.from_coo(g.node_count, source, target, weight)
    with pytest.raises(ValueError, match="no node coordinates"):
        hazard_edge_probabilities(bare, [(zone, 0.5)])


def test_configs_take_elevated_flags():
    for cfg, name in ((gravel.SimplificationConfig(), "elevated_edges"),
                      (gravel.ScenarioConfig(), "elevated")):
        assert getattr(cfg, name).size == 0
        setattr(cfg, name, np.array([True, False]))
        assert getattr(cfg, name).tolist() == [True, False]
        setattr(cfg, name, None)
        assert getattr(cfg, name).size == 0


def test_osm_bridge_tags():
    class Tags(dict):
        def get(self, key):
            return super().get(key, [])

    bridge = ["", "yes", "no", "viaduct", "low_water_crossing"]
    flags = gravel.datasets.osm.elevated_edges(Tags(highway=["primary"] * 5, bridge=bridge))
    assert flags.tolist() == [False, True, False, True, False]
    assert gravel.datasets.osm.elevated_edges(Tags(highway=["primary"] * 3)).tolist() == [False] * 3


@requires_geopandas
def test_flood_zones_accept_elevated():
    import geopandas as gpd
    from shapely.geometry import Polygon

    g, strip = _crossing_case()
    shape = Polygon([(lon, lat) for lat, lon in strip])
    flood = gpd.GeoDataFrame({"FLD_ZONE": ["AE"]}, geometry=[shape], crs="EPSG:4326")
    p = nfhl.edge_probabilities(g, flood, elevated=[False, True])
    assert p[0] > 0 and p[1] == 0


@pytest.mark.skipif(not (gravel.HAS_OSM and SWAIN.exists()), reason="needs OSM + Swain extract")
def test_simplified_bridges_match_the_full_graph_on_swain_county():
    """A merged edge closes exactly when one of its pieces closes on the full graph."""
    g, md = gravel.datasets.osm.load_with_metadata(str(SWAIN))
    bridge = gravel.datasets.osm.elevated_edges(md)
    assert 0 < bridge.sum() < len(bridge)
    cfg = gravel.SimplificationConfig()
    cfg.estimate_degradation = False
    cfg.elevated_edges = bridge
    s = gravel.simplify_graph(g, config=cfg)
    geom = s.edge_geometry

    # Boxes about 60 m wide around the middle of 150 bridges, plus 50 larger ones.
    src, tgt, _ = g.to_coo()
    xy = g.node_coordinates()
    middle = (xy[src] + xy[tgt]) / 2
    rng = np.random.default_rng(7)
    centers = np.r_[rng.choice(middle[bridge], 150), rng.choice(middle, 50)]
    sizes = np.r_[np.full(150, 0.0003), np.full(50, 0.005)]
    zones = [
        (_polygon([(a - r, b - r), (a - r, b + r), (a + r, b + r), (a + r, b - r)]), 1.0)
        for (a, b), r in zip(centers, sizes, strict=True)
    ]
    full = hazard_edge_probabilities(g, zones, elevated=bridge)
    piece = {}
    for a, b, p in zip(xy[src].tolist(), xy[tgt].tolist(), full.tolist(), strict=True):
        piece.setdefault((*a, *b), set()).add(p)
    assert all(len(v) == 1 for v in piece.values())  # no two parallel roads disagree here

    offsets, points = geom.offsets.astype(int), geom.points.tolist()
    expected = [
        max(next(iter(piece[(*points[i], *points[i + 1])])) for i in range(lo, hi - 1))
        for lo, hi in zip(offsets[:-1], offsets[1:], strict=True)
    ]
    got = hazard_edge_probabilities(s.graph, zones, geometry=geom, elevated=geom.elevated)
    np.testing.assert_array_equal(got, expected)
    closed = hazard_edge_probabilities(s.graph, zones, geometry=geom).sum()
    assert 0 < got.sum() < closed  # the flags matter in this case
