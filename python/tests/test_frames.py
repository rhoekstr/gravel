"""to_frame(): result objects as pandas DataFrames."""

import builtins

import gravel
import numpy as np
import pytest

pd = pytest.importorskip("pandas")


@pytest.fixture(scope="module")
def town():
    """A 7×7 street grid with uneven lengths and a dead-end road (48-49-50): two bridges."""
    k = 7
    ids = np.arange(k * k).reshape(k, k)
    u = np.concatenate([ids[:, :-1].ravel(), ids[:-1].ravel(), [48, 49]])
    v = np.concatenate([ids[:, 1:].ravel(), ids[1:].ravel(), [49, 50]])
    w = 1 + np.random.default_rng(5).random(len(u))
    coords = [(35 + 0.01 * r, -83 + 0.01 * c) for r in range(k) for c in range(k)]
    coords += [(35.07, -82.94), (35.08, -82.94)]
    # Shuffled input, so the CSR order differs from the order given.
    order = np.random.default_rng(6).permutation(2 * len(u))
    g = gravel.Graph.from_coo(
        len(coords),
        np.concatenate([u, v]).astype(np.uint32)[order],
        np.concatenate([v, u]).astype(np.uint32)[order],
        np.concatenate([w, w])[order],
        np.array(coords),
    )
    ch = gravel.build_ch(g)
    return g, ch, gravel.ShortcutIndex(ch)


STRATEGIES = [
    gravel.SelectionStrategy.MONTE_CARLO,
    gravel.SelectionStrategy.GREEDY_BETWEENNESS,
    gravel.SelectionStrategy.GREEDY_FRAGILITY,
]


def _location_config(strategy=gravel.SelectionStrategy.MONTE_CARLO):
    cfg = gravel.LocationFragilityConfig()
    cfg.center = gravel.Coord(35.03, -82.97)
    cfg.radius_meters = 20000
    cfg.removal_fraction = 0.2
    cfg.strategy = strategy
    return cfg


def _county_config():
    cfg = gravel.CountyFragilityConfig()
    box = gravel.Polygon()
    box.vertices = [gravel.Coord(a, b) for a, b in
                    [(34.9, -83.1), (34.9, -82.8), (35.2, -82.8), (35.2, -83.1), (34.9, -83.1)]]
    cfg.boundary = box
    return cfg


@pytest.mark.parametrize("strategy", STRATEGIES, ids=lambda s: s.name)
def test_location(town, strategy):
    g, ch, _ = town
    res = gravel.location_fragility(g, ch, _location_config(strategy))
    df = res.to_frame()
    assert df["k"].tolist() == list(range(res.sp_edges_removed + 1))  # whichever way curve runs
    by_k = {level.k: level for level in res.curve}
    assert df["mean_isolation_risk"].tolist() == [by_k[k].mean_isolation_risk for k in df["k"]]
    removed = df[["removed_source", "removed_target"]]
    if strategy == gravel.SelectionStrategy.MONTE_CARLO:
        assert (df["runs"] == 20).all()
        assert df["p90"].tolist() == [by_k[k].p90 for k in df["k"]]
        assert removed.isna().all().all()
    else:
        assert df[["std_isolation_risk", "p50", "p90"]].isna().all().all()  # not a false zero
        assert removed.iloc[0].isna().all()
        assert [tuple(r) for r in removed.iloc[1:].to_numpy()] == res.removal_sequence


@pytest.mark.parametrize("strategy", STRATEGIES, ids=lambda s: s.name)
def test_progressive(town, strategy):
    cfg = gravel.ProgressiveFragilityConfig()
    cfg.base_config = _county_config()
    cfg.selection_strategy = strategy
    cfg.recompute_mode = gravel.RecomputeMode.FAST_APPROXIMATE
    cfg.k_max = 3
    res = gravel.progressive_fragility(*town, cfg)
    df = res.to_frame()
    assert df["k"].tolist() == [0, 1, 2, 3]
    assert df["mean_composite"].tolist() == [level.mean_composite for level in res.curve]
    removed = df[["removed_source", "removed_target"]]
    if strategy == gravel.SelectionStrategy.MONTE_CARLO:
        assert df["std_composite"].tolist() == [level.std_composite for level in res.curve]
        assert removed.isna().all().all()
    else:
        assert df["std_composite"].isna().all()
        assert [tuple(r) for r in removed.iloc[1:].to_numpy()] == res.removal_sequence[:3]


def test_county_rows_stack(town):
    res = gravel.county_fragility_index(*town, _county_config())
    df = pd.concat([res.to_frame().assign(county=c) for c in "ab"], ignore_index=True)
    assert len(df) == 2
    assert df.loc[0, "composite_index"] == res.composite_index
    assert df.loc[0, "bridge_count"] == len(res.bridges.bridges) == 2
    assert df.loc[1, "subgraph_nodes"] == 51


def test_edge_fragility_keeps_order_and_infinity(town):
    g, ch, idx = town
    res = gravel.edge_fragility(ch, idx, g)
    df = res.to_frame(g)
    source, target, weight = g.to_coo()
    np.testing.assert_array_equal(df["source"], source)
    np.testing.assert_array_equal(df["target"], target)
    np.testing.assert_array_equal(df["weight"], weight)
    np.testing.assert_array_equal(df["fragility_ratio"], res.fragility_ratio)
    bridges = df[df["is_bridge"]]
    pairs = zip(bridges["source"], bridges["target"], strict=True)
    assert {frozenset(p) for p in pairs} == {frozenset({48, 49}), frozenset({49, 50})}
    assert np.isinf(bridges["fragility_ratio"]).all()
    assert np.isfinite(df.loc[~df["is_bridge"], "fragility_ratio"]).all()

    with pytest.raises(ValueError, match="edges"):
        res.to_frame(gravel.make_grid_graph(3, 3))


def test_stochastic(town):
    g, ch, idx = town
    cfg = gravel.StochasticFragilityConfig()
    cfg.monte_carlo_runs = 40
    res = gravel.stochastic_fragility(g, ch, idx, np.full(g.edge_count, 0.9), cfg)
    runs = res.to_frame()
    assert runs["run"].tolist() == list(range(40))
    assert runs["mean_inflation"].tolist() == res.run_values
    severed = runs["disconnected_fraction"] == 1.0
    assert severed.any() and np.isinf(runs.loc[severed, "mean_inflation"]).all()

    edges = res.edge_frame(g)
    np.testing.assert_array_equal(edges["source"], g.to_coo()[0])
    np.testing.assert_array_equal(edges["target"], g.to_coo()[1])
    np.testing.assert_array_equal(edges["failure_frequency"], res.edge_failure_frequency)


def test_tiled(town):
    g, ch, _ = town
    cfg = gravel.TileConfig()
    cfg.min_lat, cfg.max_lat, cfg.min_lon, cfg.max_lon = 35.0, 35.06, -83.0, -82.96
    cfg.tile_size_meters = 1500
    cfg.location_config = _location_config()
    res = gravel.tiled_fragility_analysis(g, ch, cfg)
    df = res.to_frame()
    assert res.rows != res.cols
    assert len(df) == res.rows * res.cols
    assert df["isolation_risk"].tolist() == [t.fragility.isolation_risk for t in res.tiles]
    # Rows run south to north, columns west to east, whatever the tile order.
    assert df.groupby("row")["lat"].nunique().eq(1).all()
    assert df.groupby("row")["lat"].first().is_monotonic_increasing
    assert df.groupby("col")["lon"].first().is_monotonic_increasing
    assert df["row"].max() == res.rows - 1 and df["col"].max() == res.cols - 1


def test_empty_result_gives_an_empty_frame(town):
    g, ch, _ = town
    cfg = _location_config()
    cfg.radius_meters = 1  # nothing in range
    df = gravel.location_fragility(g, ch, cfg).to_frame()
    assert len(df) == 0 and "mean_isolation_risk" in df.columns


def test_missing_pandas_says_how_to_install(town, monkeypatch):
    res = gravel.county_fragility_index(*town, _county_config())
    real_import = builtins.__import__

    def no_pandas(name, *args, **kwargs):
        if name == "pandas":
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_pandas)
    with pytest.raises(ImportError, match=r"gravel-fragility\[interop\]"):
        res.to_frame()
