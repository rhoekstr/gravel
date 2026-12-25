"""node_weights: isolation and O-D sampling by people rather than intersections."""

import gravel
import numpy as np
import pytest

CENTER = (35.0, -83.0)


def _town(k=15):
    """A k×k street grid centred on CENTER."""
    rng = np.random.default_rng(3)
    ids = np.arange(k * k).reshape(k, k)
    coords = [
        (CENTER[0] + (r - (k - 1) / 2) * 0.002, CENTER[1] + (c - (k - 1) / 2) * 0.002)
        for r in range(k)
        for c in range(k)
    ]
    u = np.concatenate([ids[:, :-1].ravel(), ids[:-1].ravel()])
    v = np.concatenate([ids[:, 1:].ravel(), ids[1:].ravel()])
    w = rng.integers(2, 9, len(u)).astype(float)
    return gravel.Graph.from_coo(
        k * k,
        np.concatenate([u, v]).astype(np.uint32),
        np.concatenate([v, u]).astype(np.uint32),
        np.concatenate([w, w]),
        coords=np.array(coords),
    )


def _config(**kw):
    cfg = gravel.LocationFragilityConfig()
    cfg.center = gravel.Coord(*CENTER)
    cfg.radius_meters = 20000
    cfg.sample_count = 1000
    cfg.strategy = gravel.SelectionStrategy.GREEDY_BETWEENNESS
    cfg.removal_fraction = 0.6
    for name, value in kw.items():
        setattr(cfg, name, value)
    return cfg


def test_location_weights_change_the_answer_and_equal_weights_do_not():
    g = _town()
    ch = gravel.build_ch(g)
    plain = gravel.location_fragility(g, ch, _config())
    equal = gravel.location_fragility(g, ch, _config(node_weights=np.ones(g.node_count)))
    assert equal.isolation_risk == pytest.approx(plain.isolation_risk, abs=1e-12)

    # Put everyone in the north: only their connections count.
    lat = np.array(g.node_coordinates())[:, 0]
    north = np.where(lat > CENTER[0] + 0.004, 100.0, 0.0)
    r = gravel.location_fragility(g, ch, _config(node_weights=north))
    assert abs(r.isolation_risk - plain.isolation_risk) > 0.02


@pytest.mark.parametrize("bad", [[1.0], "negative", "zeros"])
def test_bad_weights_raise(bad):
    g = _town(6)
    ch = gravel.build_ch(g)
    w = np.ones(g.node_count)
    if bad == "negative":
        w[3] = -1
    elif bad == "zeros":
        w[:] = 0
    else:
        w = bad
    with pytest.raises(ValueError, match="node_weights"):
        gravel.location_fragility(g, ch, _config(node_weights=w))
    sampling = gravel.SamplingConfig()
    sampling.node_weights = w
    with pytest.raises(ValueError, match="node_weights"):
        gravel.stratified_sample(g, ch, sampling)
    county = gravel.CountyFragilityConfig()
    county.node_weights = w
    with pytest.raises(ValueError, match="node_weights"):
        gravel.county_fragility_index(g, ch, gravel.ShortcutIndex(ch), county)


def test_sampling_only_visits_populated_nodes():
    g = _town(8)
    ch = gravel.build_ch(g)
    w = np.zeros(g.node_count)
    w[[5, 30, 60]] = [1, 2, 5]
    cfg = gravel.SamplingConfig()
    cfg.node_weights = w
    assert {n for pair in gravel.stratified_sample(g, ch, cfg) for n in pair} == {5, 30, 60}

    county = gravel.CountyFragilityConfig()
    box = gravel.Polygon()
    box.vertices = [gravel.Coord(a, b) for a, b in
                    [(34, -84), (36, -84), (36, -82), (34, -82), (34, -84)]]
    county.boundary = box
    county.node_weights = w
    res = gravel.county_fragility_index(g, ch, gravel.ShortcutIndex(ch), county)
    assert {n for f in res.sampled_fragilities for n in f.primary_path} == {5, 30, 60}


def test_carry_node_weights_keeps_the_total():
    # 0-1-2-3-4 with a fork at 4: nodes 1..3 are contracted.
    pairs = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (4, 6)]
    src = np.array([p[0] for p in pairs] + [p[1] for p in pairs], dtype=np.uint32)
    tgt = np.array([p[1] for p in pairs] + [p[0] for p in pairs], dtype=np.uint32)
    g = gravel.Graph.from_coo(7, src, tgt, np.ones(len(src)))
    cfg = gravel.SimplificationConfig()
    cfg.preserve_bridges = False
    s = gravel.simplify_graph(g, None, None, cfg)
    carried = gravel.carry_node_weights(g, s.new_to_original, [1, 10, 100, 1000, 1, 1, 1])
    by_node = dict(zip(s.new_to_original, carried, strict=True))
    # Node 2 is two steps from both 0 and 4; the tie goes to the lower ID.
    assert by_node == {0: 111, 4: 1001, 5: 1, 6: 1}
