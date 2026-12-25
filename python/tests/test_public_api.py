"""The compiled module and the public ``gravel`` namespace must not drift apart."""

import gc

import gravel
import gravel._gravel as native
import numpy as np
import pytest

# Native names that are deliberately not in ``gravel``, and where to find them instead.
NOT_PUBLIC = {
    # Dataset loaders: use gravel.datasets.<name>.
    "load_osm_graph": "gravel.datasets.osm.load",
    "load_osm_graph_with_metadata": "gravel.datasets.osm.load_with_metadata",
    "load_tiger_cbsas": "gravel.datasets.tiger",
    "load_tiger_counties": "gravel.datasets.tiger",
    "load_tiger_places": "gravel.datasets.tiger",
    "load_tiger_states": "gravel.datasets.tiger",
    "load_tiger_urban_areas": "gravel.datasets.tiger",
    "load_gridsfm_network": "gravel.datasets.gridsfm",
    "load_opfdata_graph": "gravel.datasets.opfdata",
    "load_openflights_network": "gravel.datasets.openflights",
    "load_openflights_network_ex": "gravel.datasets.openflights",
    "load_caida_itdk": "gravel.datasets.caida",
    "ItdkConfig": "gravel.datasets.caida",
    "ItdkLinkExpansion": "gravel.datasets.caida",
    "load_gtfs_network": "gravel.datasets.gtfs",
    "GtfsConfig": "gravel.datasets.gtfs",
    "GtfsCapacityModel": "gravel.datasets.gtfs",
    # Plumbing behind gravel.viz and gravel.interop.
    "NetworkDisruption": "gravel.viz.connectivity_curve",
    "network_disruption": "gravel.viz.connectivity_curve",
    "edge_failure_round": "gravel.viz",
    "failure_sequence_from_probabilities": "gravel.viz.failure_sequence_from_probabilities",
    "simplify_edge_geometry": "gravel.viz (geometry_tolerance=)",
    "graph_from_endpoints": "gravel.interop.from_geodataframe",
    # Same as the method.
    "route": "gravel.CHQuery.route",
}
# In ``gravel`` only when the extension was built with OSM support, so not in __all__.
OSM_ONLY = {"CapacityConfig", "EdgeMetadata", "OSMConfig", "SpeedProfile", "estimate_capacity"}


def test_every_native_name_is_public_or_listed():
    names = {n for n in dir(native) if not n.startswith("__")}
    missing = {n for n in names if not hasattr(gravel, n)}
    assert missing - NOT_PUBLIC.keys() == set(), "export these from gravel, or list why not"
    assert {n for n in NOT_PUBLIC if hasattr(gravel, n)} == set(), "now public: drop from the list"
    parquet = {n for n in names if n.endswith("_parquet")}
    assert names - missing - set(gravel.__all__) - OSM_ONLY - parquet == set(), "add to __all__"


def test_all_is_importable_and_has_no_duplicates():
    assert [n for n in gravel.__all__ if not hasattr(gravel, n)] == []
    assert len(gravel.__all__) == len(set(gravel.__all__))


# --- the newly exposed pieces actually work ---


@pytest.fixture(scope="module")
def town():
    """An 8×8 street grid with a dead-end road (64-65) hanging off one corner."""
    k = 8
    coords = [(35 + 0.01 * r, -83 + 0.01 * c) for r in range(k) for c in range(k)]
    coords += [(35.08, -82.93), (35.09, -82.93)]
    pairs = [(r * k + c, r * k + c + 1) for r in range(k) for c in range(k - 1)]
    pairs += [(r * k + c, (r + 1) * k + c) for r in range(k - 1) for c in range(k)]
    pairs += [(63, 64), (64, 65)]
    src = np.array([p[0] for p in pairs] + [p[1] for p in pairs], dtype=np.uint32)
    tgt = np.array([p[1] for p in pairs] + [p[0] for p in pairs], dtype=np.uint32)
    g = gravel.Graph.from_coo(len(coords), src, tgt, np.ones(len(src)), np.array(coords))
    ch = gravel.build_ch(g)
    return g, ch, gravel.ShortcutIndex(ch)


def _box(lat0, lon0, lat1, lon1):
    p = gravel.Polygon()
    p.vertices = [gravel.Coord(a, b) for a, b in
                  [(lat0, lon0), (lat0, lon1), (lat1, lon1), (lat1, lon0), (lat0, lon0)]]
    return p


def _county(**kw):
    cfg = gravel.CountyFragilityConfig()
    cfg.boundary = _box(34.9, -83.1, 35.2, -82.8)
    for name, value in kw.items():
        setattr(cfg, name, value)
    return cfg


def test_skip_spectral(town):
    full = gravel.county_fragility_index(*town, _county())
    fast = gravel.county_fragility_index(*town, _county(skip_spectral=True))
    assert gravel.CountyFragilityConfig().skip_spectral is False
    assert full.algebraic_connectivity > 0 and full.kirchhoff_index_value > 0
    assert fast.algebraic_connectivity == 0 and fast.kirchhoff_index_value == 0
    # Skipping scores connectivity as worst case; everything else is the same.
    worst, actual = 1.0, 1 / (1 + full.algebraic_connectivity)
    weight = gravel.CountyFragilityWeights().connectivity_weight
    assert fast.composite_index - full.composite_index == pytest.approx(weight * (worst - actual))


def test_snapper(town):
    snapper = gravel.Snapper(town[0])
    # A quarter of the way along the bottom street's first block, 11 m north of it.
    hit = snapper.snap(gravel.Coord(35.0001, -82.9975))
    assert hit.valid()
    assert {hit.edge_source, hit.edge_target} == {0, 1}
    from_node_0 = hit.t if hit.edge_source == 0 else 1 - hit.t
    assert from_node_0 == pytest.approx(0.25, abs=1e-3)
    assert hit.snap_distance_m == pytest.approx(11.1, abs=0.2)
    assert hit.dist_to_source + hit.dist_to_target == pytest.approx(hit.edge_weight)
    assert not snapper.snap(gravel.Coord(36.0, -83.0)).valid()

    batch = snapper.snap_batch([gravel.Coord(35.0001, -82.9975), gravel.Coord(36.0, -83.0)])
    report = gravel.snap_quality(batch)
    assert (report.total, report.succeeded, report.failed) == (2, 1, 1)


def test_snapper_keeps_its_graph_alive():
    coords = np.array([[35.0, -83.0], [35.0, -82.99]])
    g = gravel.Graph.from_coo(
        2, np.array([0], dtype=np.uint32), np.array([1], dtype=np.uint32), np.ones(1), coords
    )
    snapper = gravel.Snapper(g)
    del g
    gc.collect()
    junk = [np.full(64, 7.0) for _ in range(1000)]  # reuse any memory that was freed
    assert snapper.snap(gravel.Coord(35.0, -82.995)).edge_target == 1
    del junk
    with pytest.raises(RuntimeError, match="coordinates"):
        gravel.Snapper(gravel.make_grid_graph(3, 3))


def test_classify_bridges_with_filters(town):
    g = town[0]
    # Everything kept: the dead-end road is the only bridge pair, and it is structural.
    kept = gravel.classify_bridges(g, lambda edge: True)
    assert sorted(kept.bridges) == [(63, 64), (64, 65)]
    assert set(kept.types) == {gravel.BridgeType.STRUCTURAL}

    # Close all north-south streets but the westernmost: the rest becomes a comb of bridges.
    src, tgt, _ = g.to_coo()
    labels = gravel.EdgeCategoryLabels()
    labels.categories = [
        6 if abs(int(s) - int(t)) == 8 and s % 8 else 0 for s, t in zip(src, tgt, strict=True)
    ]
    comb = gravel.classify_bridges(g, gravel.make_category_filter(labels, 5))
    assert comb.structural_count == 2
    assert comb.filter_induced_count == 8 * 7 + 7


def test_ensemble_and_weight_sensitivity(town):
    cfg = gravel.EnsembleConfig()
    cfg.base_config = _county()
    cfg.num_runs = 3
    res = gravel.ensemble_fragility(*town, cfg)
    assert len(res.ensemble) == 3
    assert res.min_composite <= res.mean_composite <= res.max_composite
    cfg.num_runs = 0
    with pytest.raises(ValueError, match="num_runs"):
        gravel.ensemble_fragility(*town, cfg)

    ws = gravel.WeightSensitivityConfig()
    ws.base_config = _county()
    ws.grid_points = 3
    out = gravel.weight_sensitivity(*town, ws)
    assert len(out.composite_values) == len(out.weight_grid) == 4 * 3
    base = gravel.county_fragility_index(*town, _county()).composite_index
    assert out.composite_values[1] == pytest.approx(base)  # the unperturbed middle point
    ws.grid_points = 1
    with pytest.raises(ValueError, match="grid_points"):
        gravel.weight_sensitivity(*town, ws)


def test_analysis_context_gives_the_same_bridges(town):
    cfg = gravel.AnalysisContextConfig()
    cfg.boundary = _county().boundary
    cfg.simplify = False
    ctx = gravel.build_analysis_context(*town, cfg)
    assert ctx.valid() and not ctx.simplified
    cached = gravel.county_fragility_with_context(*town, _county(), ctx)
    fresh = gravel.county_fragility_index(*town, _county())
    assert cached.bridges.bridges == fresh.bridges.bridges
    assert cached.algebraic_connectivity == fresh.algebraic_connectivity


def test_tiled_analysis(town):
    g, ch, _ = town
    cfg = gravel.TileConfig()
    cfg.min_lat, cfg.max_lat, cfg.min_lon, cfg.max_lon = 35.0, 35.07, -83.0, -82.93
    cfg.tile_size_meters = 4000
    cfg.location_config.radius_meters = 5000
    res = gravel.tiled_fragility_analysis(g, ch, cfg)
    assert len(res.tiles) == res.rows * res.cols
    # Each tile is a plain location run at the tile's center.
    one = cfg.location_config
    one.center = res.tiles[0].center
    assert res.tiles[0].fragility.isolation_risk == pytest.approx(
        gravel.location_fragility(g, ch, one).isolation_risk
    )


def test_edge_confidence():
    conf = gravel.confidence_from_array([1.0, 0.5, 0.0])
    assert [conf.weight_multiplier(e) for e in range(3)] == [1.0, 1.5, 2.0]


def test_custom_hazard_polygons_are_public(town):
    from gravel.datasets import _hazard

    assert gravel.hazard_edge_probabilities is _hazard.hazard_edge_probabilities
    g = town[0]
    zone = _box(34.99, -83.01, 35.005, -82.985)  # nodes 0 and 1
    probs = gravel.hazard_edge_probabilities(g, [(zone, 0.7)], baseline=0.01)
    src, tgt, _ = g.to_coo()
    inside = np.isin(src, [0, 1]) | np.isin(tgt, [0, 1])  # any edge touching the zone
    np.testing.assert_allclose(probs, np.where(inside, 0.7, 0.01))


def test_county_betweenness_default():
    cfg = gravel.CountyFragilityConfig()
    assert cfg.betweenness_samples == 100
    cfg.betweenness_samples = 0
    assert cfg.betweenness_samples == 0

    # 144 nodes, so 100 sources are a sample. Lengths are random: no tied routes.
    k = 12
    ids = np.arange(k * k).reshape(k, k)
    u = np.concatenate([ids[:, :-1].ravel(), ids[:-1].ravel()])
    v = np.concatenate([ids[:, 1:].ravel(), ids[1:].ravel()])
    w = 1 + np.random.default_rng(1).random(len(u))
    coords = np.array([(35 + 0.001 * r, -83 + 0.001 * c) for r in range(k) for c in range(k)])
    g = gravel.Graph.from_coo(
        k * k, np.concatenate([u, v]).astype(np.uint32), np.concatenate([v, u]).astype(np.uint32),
        np.concatenate([w, w]), coords,
    )
    ch = gravel.build_ch(g)

    def removals(**kw):
        p = gravel.ProgressiveFragilityConfig()
        p.base_config = _county(**kw)
        p.selection_strategy = gravel.SelectionStrategy.GREEDY_BETWEENNESS
        p.k_max = 25
        return gravel.progressive_fragility(g, ch, gravel.ShortcutIndex(ch), p).removal_sequence

    # The greedy strategy stays exact unless a value is assigned, even if it is the default's.
    assert removals() == removals(betweenness_samples=0)
    assert removals() != removals(betweenness_samples=100)


def test_isolation_weights(town):
    g, ch, _ = town

    def risk(weights=None):
        cfg = gravel.LocationFragilityConfig()
        cfg.center = gravel.Coord(35.035, -82.965)
        cfg.radius_meters = 20000
        cfg.removal_fraction = 0.5
        if weights is not None:
            cfg.isolation_weights = weights
        return gravel.location_fragility(g, ch, cfg).isolation_risk

    parts = [risk(gravel.IsolationWeights(*w)) for w in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]
    assert risk() == pytest.approx(np.dot([0.5, 0.3, 0.2], parts))
    assert risk(gravel.IsolationWeights()) == risk()
    assert risk(gravel.IsolationWeights(disconnection=5, distance_inflation=3, coverage_gap=2)) == risk()
    for bad in ((-1, 1, 1), (0, 0, 0)):
        with pytest.raises(ValueError, match="isolation_weights"):
            risk(gravel.IsolationWeights(*bad))
