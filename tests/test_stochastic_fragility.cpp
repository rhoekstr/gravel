#include <catch2/catch_test_macros.hpp>
#include <catch2/matchers/catch_matchers_floating_point.hpp>

#include "gravel/analysis/stochastic_fragility.h"
#include "gravel/ch/contraction.h"
#include "gravel/ch/shortcut_index.h"
#include "gravel/core/dijkstra.h"
#include "gravel/validation/synthetic_graphs.h"

#include <cmath>
#include <random>
#include <stdexcept>
#include <utility>
#include <vector>

#ifdef GRAVEL_HAS_OPENMP
#include <omp.h>
#endif

using namespace gravel;
using Catch::Matchers::WithinAbs;

TEST_CASE("Stochastic fragility: zero probability => no failures => inflation ~1", "[stochastic]") {
    auto graph = make_grid_graph(6, 6);
    auto ch = build_ch(*graph);
    ShortcutIndex idx(ch);

    std::vector<double> p(graph->edge_count(), 0.0);  // nothing fails
    StochasticFragilityConfig cfg;
    cfg.monte_carlo_runs = 10;
    cfg.od_sample_count = 15;

    auto res = stochastic_fragility(*graph, ch, idx, p, cfg);
    REQUIRE(res.probe_pairs > 0);
    REQUIRE(res.runs == 10);
    CHECK_THAT(res.mean, WithinAbs(1.0, 1e-6));  // no failures -> no inflation
    CHECK_THAT(res.mean_disconnected_fraction, WithinAbs(0.0, 1e-12));
}

TEST_CASE("Stochastic fragility: positive probability => inflation >= 1", "[stochastic]") {
    auto graph = make_grid_graph(8, 8);
    auto ch = build_ch(*graph);
    ShortcutIndex idx(ch);

    std::vector<double> p(graph->edge_count(), 0.15);
    StochasticFragilityConfig cfg;
    cfg.monte_carlo_runs = 20;
    cfg.od_sample_count = 20;
    cfg.seed = 7;

    auto res = stochastic_fragility(*graph, ch, idx, p, cfg);
    REQUIRE(res.runs == 20);
    CHECK(res.mean >= 1.0 - 1e-6);           // inflation never below baseline
    CHECK(res.p90 >= res.p50 - 1e-9);        // percentiles ordered
    CHECK(res.exceedance.size() == cfg.exceedance_thresholds.size());
}

TEST_CASE("Stochastic fragility: reproducible for a fixed seed", "[stochastic]") {
    auto graph = make_grid_graph(7, 7);
    auto ch = build_ch(*graph);
    ShortcutIndex idx(ch);

    std::vector<double> p(graph->edge_count(), 0.1);
    StochasticFragilityConfig cfg;
    cfg.monte_carlo_runs = 12;
    cfg.od_sample_count = 12;
    cfg.seed = 99;

    auto a = stochastic_fragility(*graph, ch, idx, p, cfg);
    auto b = stochastic_fragility(*graph, ch, idx, p, cfg);
    REQUIRE(a.run_values.size() == b.run_values.size());
    for (std::size_t i = 0; i < a.run_values.size(); ++i)
        CHECK_THAT(a.run_values[i], WithinAbs(b.run_values[i], 1e-12));
}

TEST_CASE("Stochastic fragility: location-isolation target runs", "[stochastic]") {
    auto graph = make_grid_graph(6, 6);
    auto ch = build_ch(*graph);
    ShortcutIndex idx(ch);

    std::vector<double> p(graph->edge_count(), 0.1);
    StochasticFragilityConfig cfg;
    cfg.target = StochasticTarget::LOCATION_ISOLATION;
    cfg.center = 0;
    cfg.monte_carlo_runs = 8;
    cfg.od_sample_count = 12;

    auto res = stochastic_fragility(*graph, ch, idx, p, cfg);
    CHECK(res.probe_pairs > 0);
    CHECK(res.runs == 8);
}

TEST_CASE("Stochastic fragility: rejects mismatched probability length", "[stochastic]") {
    auto graph = make_grid_graph(4, 4);
    auto ch = build_ch(*graph);
    ShortcutIndex idx(ch);

    std::vector<double> p(3, 0.1);  // wrong length
    CHECK_THROWS_AS(stochastic_fragility(*graph, ch, idx, p), std::invalid_argument);
}

TEST_CASE("Stochastic fragility: per-edge failure frequency bounds & determinism", "[stochastic]") {
    auto graph = make_grid_graph(6, 6);
    auto ch = build_ch(*graph);
    ShortcutIndex idx(ch);
    const auto m = graph->edge_count();

    // Edge 0 always fails, edge 1 never fails; the rest are coin flips.
    std::vector<double> p(m, 0.5);
    p[0] = 1.0;
    p[1] = 0.0;
    StochasticFragilityConfig cfg;
    cfg.monte_carlo_runs = 32;
    cfg.od_sample_count = 8;
    cfg.seed = 5;
    cfg.pair_directions = false;  // so each edge keeps its own probability

    auto a = stochastic_fragility(*graph, ch, idx, p, cfg);
    REQUIRE(a.edge_failure_frequency.size() == m);
    CHECK(a.edge_failure_frequency[0] == 1.0);   // certain-failure edge
    CHECK(a.edge_failure_frequency[1] == 0.0);   // never-failure edge
    for (double f : a.edge_failure_frequency) {
        CHECK(f >= 0.0);
        CHECK(f <= 1.0);
    }

    // Same seed => identical per-edge frequencies (integer counts, fixed per-run seeds).
    auto b = stochastic_fragility(*graph, ch, idx, p, cfg);
    for (std::size_t e = 0; e < m; ++e)
        CHECK(a.edge_failure_frequency[e] == b.edge_failure_frequency[e]);
}

TEST_CASE("Stochastic fragility: certain severing is infinite, not zero", "[stochastic]") {
    auto graph = make_grid_graph(3, 3);
    auto ch = build_ch(*graph);
    ShortcutIndex idx(ch);

    std::vector<double> p(graph->edge_count(), 1.0);  // everything fails
    StochasticFragilityConfig cfg;
    cfg.monte_carlo_runs = 5;
    cfg.od_sample_count = 5;

    auto res = stochastic_fragility(*graph, ch, idx, p, cfg);
    REQUIRE(res.probe_pairs > 0);
    CHECK(res.severed_run_fraction == 1.0);
    CHECK(res.mean_disconnected_fraction == 1.0);
    CHECK(std::isinf(res.mean));
    CHECK(res.std_dev == 0.0);
    CHECK(std::isinf(res.p50));
    for (double v : res.run_values) CHECK(std::isinf(v));
    for (double x : res.exceedance) CHECK(x == 1.0);
}

TEST_CASE("Stochastic fragility: severity does not fall as failures grow", "[stochastic]") {
    auto graph = make_grid_graph(3, 3);
    auto ch = build_ch(*graph);
    ShortcutIndex idx(ch);

    StochasticFragilityConfig cfg;
    cfg.target = StochasticTarget::INTER_REGION;
    cfg.od_pairs = {{0, 8}};  // one probe pair, so a cut severs the whole run
    cfg.monte_carlo_runs = 400;
    cfg.exceedance_thresholds = {1.0};

    // Runs share seeds across p, so each run's failed set only grows with p.
    double last_exceed = 0.0, last_p90 = 0.0, last_severed = 0.0;
    bool saw_mixed = false;
    for (double prob : {0.0, 0.1, 0.3, 0.5, 0.7, 0.9}) {
        std::vector<double> p(graph->edge_count(), prob);
        auto res = stochastic_fragility(*graph, ch, idx, p, cfg);
        CHECK(res.exceedance[0] >= last_exceed);
        CHECK(res.p90 >= last_p90);
        CHECK(res.severed_run_fraction >= last_severed);
        // With one probe pair, a run is severed exactly when that pair is disconnected.
        CHECK_THAT(res.severed_run_fraction, WithinAbs(res.mean_disconnected_fraction, 1e-12));
        if (res.severed_run_fraction > 0.0 && res.severed_run_fraction < 1.0) {
            saw_mixed = true;
            CHECK(std::isfinite(res.mean));
            CHECK(std::isfinite(res.std_dev));
            CHECK(res.mean >= 1.0 - 1e-9);
        }
        last_exceed = res.exceedance[0];
        last_p90 = res.p90;
        last_severed = res.severed_run_fraction;
    }
    CHECK(saw_mixed);
}

// --- pair_directions ---

namespace {

// Which directed edges failed in run 0 for this seed (one run => frequency is 0 or 1).
std::vector<double> failures(const ArrayGraph& g, const std::vector<double>& p, uint64_t seed,
                             bool pair, StochasticFragilityResult* out = nullptr,
                             std::vector<std::pair<NodeID, NodeID>> od = {}) {
    const auto ch = build_ch(g);
    const ShortcutIndex idx(ch);
    StochasticFragilityConfig cfg;
    cfg.monte_carlo_runs = 1;
    cfg.seed = seed;
    cfg.pair_directions = pair;
    if (!od.empty()) {
        cfg.target = StochasticTarget::INTER_REGION;
        cfg.od_pairs = std::move(od);
    }
    auto res = stochastic_fragility(g, ch, idx, p, cfg);
    REQUIRE(res.probe_pairs > 0);
    if (out) *out = res;
    return res.edge_failure_frequency;
}

}  // namespace

TEST_CASE("pair_directions: both directions fail together at the road's rate", "[stochastic]") {
    auto graph = make_grid_graph(6, 6);
    auto ch = build_ch(*graph);
    ShortcutIndex idx(ch);
    const std::vector<double> p(graph->edge_count(), 0.3);

    // In a single run, how many of the 60 two-way roads are closed in both / exactly one direction?
    const auto closed = [&](bool pair) {
        int both = 0, one = 0, roads = 0;
        for (uint64_t seed = 0; seed < 200; ++seed) {
            StochasticFragilityConfig cfg;
            cfg.monte_carlo_runs = 1;
            cfg.od_sample_count = 1;
            cfg.seed = seed;
            cfg.pair_directions = pair;
            const auto f = stochastic_fragility(*graph, ch, idx, p, cfg).edge_failure_frequency;
            const auto& off = graph->raw_offsets();
            const auto& tgt = graph->raw_targets();
            for (NodeID u = 0; u < graph->node_count(); ++u)
                for (uint32_t e = off[u]; e < off[u + 1]; ++e)
                    for (uint32_t r = off[tgt[e]]; r < off[tgt[e] + 1]; ++r) {
                        if (tgt[r] != u || u > tgt[e]) continue;
                        ++roads;
                        both += f[e] == 1.0 && f[r] == 1.0;
                        one += f[e] != f[r];
                    }
        }
        return std::pair(static_cast<double>(both) / roads, static_cast<double>(one) / roads);
    };
    // 12,000 road-draws: standard error is about 0.004.
    const auto [both_off, one_off] = closed(false);
    CHECK_THAT(both_off, WithinAbs(0.09, 0.02));
    CHECK_THAT(one_off, WithinAbs(0.42, 0.03));
    const auto [both_on, one_on] = closed(true);
    CHECK_THAT(both_on, WithinAbs(0.30, 0.02));
    CHECK(one_on == 0.0);
}

TEST_CASE("pair_directions: twins with different probabilities use the larger", "[stochastic]") {
    // CSR: 0->1, 1->0, 1->2, 2->1.
    const ArrayGraph g(3, {{0, 1, 1.0}, {1, 0, 1.0}, {1, 2, 1.0}, {2, 1, 1.0}});
    const std::vector<double> p = {0.0, 1.0, 0.6, 0.1};
    int second_road = 0;
    for (uint64_t seed = 0; seed < 2000; ++seed) {
        const auto f = failures(g, p, seed, true);
        REQUIRE(f[0] == 1.0);  // zero on this side, certain on the other
        REQUIRE(f[1] == 1.0);
        REQUIRE(f[2] == f[3]);
        second_road += f[2] == 1.0;
    }
    CHECK_THAT(second_road / 2000.0, WithinAbs(0.6, 0.04));
}

TEST_CASE("pair_directions: parallel roads stay independent of each other", "[stochastic]") {
    // Two parallel two-way roads between 0 and 1: A (weight 1) and B (weight 5). The reverse edges
    // are listed in the opposite order, so pairing by position would cross them.
    const ArrayGraph g(2, {{0, 1, 1.0}, {0, 1, 5.0}, {1, 0, 5.0}, {1, 0, 1.0}});
    int a = 0, b = 0, both = 0;
    for (uint64_t seed = 0; seed < 3000; ++seed) {
        StochasticFragilityResult res;
        const auto f = failures(g, {0.3, 0.3, 0.3, 0.3}, seed, true, &res, {{0, 1}});
        REQUIRE(f[0] == f[3]);  // A's two directions
        REQUIRE(f[1] == f[2]);  // B's two directions
        const bool a_out = f[0] == 1.0, b_out = f[1] == 1.0;
        a += a_out;
        b += b_out;
        both += a_out && b_out;
        // Traffic really can use the surviving parallel road.
        if (a_out && b_out) CHECK(std::isinf(res.run_values[0]));
        else CHECK(res.run_values[0] == (a_out ? 5.0 : 1.0));
    }
    CHECK_THAT(a / 3000.0, WithinAbs(0.30, 0.03));
    CHECK_THAT(b / 3000.0, WithinAbs(0.30, 0.03));
    CHECK_THAT(both / 3000.0, WithinAbs(0.09, 0.02));
}

TEST_CASE("pair_directions: equal-weight parallels pair by probability", "[stochastic]") {
    // One of two identical-length parallel roads is flooded; edges are listed in opposite orders.
    const ArrayGraph g(2, {{0, 1, 1.0}, {0, 1, 1.0}, {1, 0, 1.0}, {1, 0, 1.0}});
    for (uint64_t seed = 0; seed < 50; ++seed) {
        CHECK(failures(g, {1.0, 0.0, 0.0, 1.0}, seed, true, nullptr, {{0, 1}}) ==
              std::vector<double>{1.0, 0.0, 0.0, 1.0});
    }
}

TEST_CASE("pair_directions: one-way roads fail exactly as with the flag off", "[stochastic]") {
    // A two-way ring road, one-way diagonals, a one-way parallel to a two-way road, a self-loop.
    std::vector<Edge> edges;
    for (NodeID u = 0; u < 12; ++u) {
        edges.push_back({u, (u + 1) % 12, 2.0});
        edges.push_back({(u + 1) % 12, u, 2.0});
        edges.push_back({u, (u + 5) % 12, 7.0});  // one-way: no reverse edge exists
    }
    edges.push_back({0, 1, 9.0});  // one-way parallel to the two-way road 0-1
    edges.push_back({3, 3, 4.0});
    const ArrayGraph g(12, edges);
    const auto& off = g.raw_offsets();
    const auto& w = g.raw_weights();
    const std::vector<double> p(g.edge_count(), 0.4);
    int two_way_differs = 0;
    for (uint64_t seed = 0; seed < 300; ++seed) {
        const auto on = failures(g, p, seed, true), was = failures(g, p, seed, false);
        for (NodeID u = 0; u < 12; ++u)
            for (uint32_t e = off[u]; e < off[u + 1]; ++e) {
                if (w[e] != 2.0) REQUIRE(on[e] == was[e]);
                else two_way_differs += on[e] != was[e];
            }
    }
    CHECK(two_way_differs > 0);
}

TEST_CASE("pair_directions: run values match Dijkstra on the surviving network", "[stochastic]") {
    std::mt19937_64 rng(23);
    std::vector<Edge> edges;
    const NodeID n = 20;
    for (int i = 0; i < 60; ++i) {
        const auto u = static_cast<NodeID>(rng() % n);
        const auto v = static_cast<NodeID>((u + 1 + rng() % 3) % n);
        const auto w = static_cast<Weight>(1 + rng() % 5);
        edges.push_back({u, v, w});
        if (rng() % 4) edges.push_back({v, u, w});
    }
    const ArrayGraph g(n, edges);
    std::vector<double> p(g.edge_count());
    for (auto& x : p) x = 0.1 * static_cast<double>(rng() % 6);
    const std::vector<std::pair<NodeID, NodeID>> od = {{0, 9}, {3, 15}, {7, 2}, {12, 5}};

    for (uint64_t seed = 0; seed < 100; ++seed) {
        StochasticFragilityResult res;
        const auto f = failures(g, p, seed, true, &res, od);
        std::vector<Edge> open;
        EdgeID e = 0;
        for (NodeID u = 0; u < n; ++u)
            for (std::size_t i = 0; i < g.outgoing_targets(u).size(); ++i, ++e)
                if (f[e] == 0.0) open.push_back({u, g.raw_targets()[e], g.raw_weights()[e]});
        const ArrayGraph survivors(n, std::move(open));
        double sum = 0.0;
        int connected = 0, probes = 0;
        for (auto [s, t] : od) {
            const Weight before = dijkstra_pair(g, s, t);
            if (before >= INF_WEIGHT) continue;
            ++probes;
            const Weight after = dijkstra_pair(survivors, s, t);
            if (after >= INF_WEIGHT) continue;
            sum += after / before;
            ++connected;
        }
        REQUIRE(static_cast<int>(res.probe_pairs) == probes);
        CHECK_THAT(res.run_disconnected[0], WithinAbs(1.0 - double(connected) / probes, 1e-12));
        if (connected == 0) CHECK(std::isinf(res.run_values[0]));
        else CHECK_THAT(res.run_values[0], WithinAbs(sum / connected, 1e-9));
    }
}

#ifdef GRAVEL_HAS_OPENMP
TEST_CASE("pair_directions: results do not depend on the thread count", "[stochastic]") {
    auto graph = make_grid_graph(8, 8);
    auto ch = build_ch(*graph);
    ShortcutIndex idx(ch);
    const std::vector<double> p(graph->edge_count(), 0.2);
    StochasticFragilityConfig cfg;
    cfg.pair_directions = true;
    const int before = omp_get_max_threads();
    omp_set_num_threads(1);
    const auto one = stochastic_fragility(*graph, ch, idx, p, cfg);
    omp_set_num_threads(4);
    const auto four = stochastic_fragility(*graph, ch, idx, p, cfg);
    omp_set_num_threads(before);
    CHECK(one.run_values == four.run_values);
    CHECK(one.run_disconnected == four.run_disconnected);
    CHECK(one.edge_failure_frequency == four.edge_failure_frequency);
    CHECK(one.mean == four.mean);
    CHECK(one.std_dev == four.std_dev);
}
#endif
