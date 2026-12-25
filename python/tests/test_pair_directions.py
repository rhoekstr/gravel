"""StochasticFragilityConfig.pair_directions and edge-index blocking."""

import gravel
import numpy as np
import pytest


def _setup(edges, n):
    edges = sorted(edges)  # CSR order
    src, tgt, w = zip(*edges, strict=True)
    offsets = np.concatenate([[0], np.cumsum(np.bincount(src, minlength=n))])
    g = gravel.Graph(offsets.astype(np.uint32), np.array(tgt, dtype=np.uint32), np.array(w))
    ch = gravel.build_ch(g)
    return g, ch, gravel.ShortcutIndex(ch)


def _failures(setup, probs, seed, pair):
    cfg = gravel.StochasticFragilityConfig()
    cfg.monte_carlo_runs = 1  # so edge_failure_frequency is the failed set
    cfg.seed = seed
    cfg.pair_directions = pair
    res = gravel.stochastic_fragility(*setup, probs, cfg)
    return np.asarray(res.edge_failure_frequency)


def test_two_way_road_closes_completely():
    assert gravel.StochasticFragilityConfig().pair_directions is False
    # Two-way 0-1 and 1-2, then one-way 2->0.
    setup = _setup([(0, 1, 1.0), (1, 0, 1.0), (1, 2, 1.0), (2, 1, 1.0), (2, 0, 5.0)], 3)
    src, tgt, _ = (np.asarray(a) for a in setup[0].to_coo())
    fwd, back = (int(np.flatnonzero((src == a) & (tgt == b))[0]) for a, b in ((0, 1), (1, 0)))
    one_way = int(np.flatnonzero((src == 2) & (tgt == 0))[0])
    probs = np.full(5, 0.3)

    on = np.array([_failures(setup, probs, s, True) for s in range(1500)])
    off = np.array([_failures(setup, probs, s, False) for s in range(1500)])
    assert (on[:, fwd] == on[:, back]).all()
    assert on[:, fwd].mean() == pytest.approx(0.30, abs=0.04)
    assert (off[:, fwd] * off[:, back]).mean() == pytest.approx(0.09, abs=0.03)
    assert (on[:, one_way] == off[:, one_way]).all()


def test_blocking_one_parallel_edge_leaves_the_other_open():
    g, ch, idx = _setup([(0, 1, 1.0), (0, 1, 3.0), (1, 2, 1.0)], 3)
    q = gravel.BlockedCHQuery(ch, idx, g)
    fast = int(np.argmin(np.where(np.asarray(g.to_coo()[1]) == 1, g.to_coo()[2], np.inf)))
    assert q.distance_blocking_edges(0, 2, []) == 2.0
    assert q.distance_blocking_edges(0, 2, [fast]) == 4.0
    assert np.isinf(q.distance_blocking(0, 2, [(0, 1)]))
    with pytest.raises(IndexError):
        q.distance_blocking_edges(0, 2, [3])
