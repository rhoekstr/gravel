"""gravel.FailureSampler: the same road failures stochastic_fragility draws."""

import gravel
import numpy as np
import pytest


@pytest.mark.parametrize("pair", [True, False])
def test_matches_stochastic_fragility(pair):
    g = gravel.make_grid_graph(8, 8)
    ch = gravel.build_ch(g)
    probs = np.random.default_rng(0).uniform(-0.1, 0.5, g.edge_count)
    cfg = gravel.StochasticFragilityConfig()
    cfg.monte_carlo_runs, cfg.seed, cfg.pair_directions = 20, 7, pair
    want = gravel.stochastic_fragility(g, ch, gravel.ShortcutIndex(ch), probs, cfg)

    sampler = gravel.FailureSampler(g, probs, pair_directions=pair)
    drawn = np.mean([sampler.draw(cfg.seed + r + 1) for r in range(20)], axis=0)
    assert np.array_equal(drawn, np.asarray(want.edge_failure_frequency))


def test_draw_and_twins():
    # Two-way 0-1, then one-way 1->2 and 2->0. CSR order: 0->1, 1->0, 1->2, 2->0.
    g = gravel.Graph.from_coo(3, np.array([0, 1, 1, 2], np.uint32), np.array([1, 0, 2, 0], np.uint32),
                              np.ones(4))
    sampler = gravel.FailureSampler(g, [1.0, 0.0, 0.0, np.nan])
    assert sampler.twins.tolist() == [1, 0, -1, -1]
    assert sampler.edge_count == 4
    closed = sampler.draw(seed=1)
    assert closed.dtype == bool
    assert closed.tolist() == [True, True, False, False]
    assert gravel.FailureSampler(g, np.ones(4), pair_directions=False).twins.size == 0


@pytest.mark.parametrize("probs", [[0.1], np.ones((2, 2))])
def test_rejects_wrong_shape(probs):
    g = gravel.make_grid_graph(3, 3)
    with pytest.raises(ValueError, match="edge_probabilities"):
        gravel.FailureSampler(g, probs)
