#include <catch2/catch_test_macros.hpp>
#include <catch2/matchers/catch_matchers_floating_point.hpp>
#include "gravel/analysis/county_fragility.h"
#include "gravel/analysis/progressive_fragility.h"
#include "gravel/ch/contraction.h"
#include "gravel/ch/shortcut_index.h"
#include <algorithm>
#include <cmath>
#include <utility>
#include <vector>

using namespace gravel;

// Build a 5x5 grid with coordinates
static ArrayGraph make_coord_grid(uint32_t rows, uint32_t cols) {
    NodeID n = rows * cols;
    auto node_id = [cols](uint32_t r, uint32_t c) -> NodeID { return r * cols + c; };

    std::vector<Edge> edges;
    std::vector<Coord> coords(n);
    for (uint32_t r = 0; r < rows; ++r) {
        for (uint32_t c = 0; c < cols; ++c) {
            NodeID u = node_id(r, c);
            coords[u] = {35.0 + r * 0.01, -83.0 + c * 0.01};
            if (c + 1 < cols) {
                NodeID v = node_id(r, c + 1);
                edges.push_back({u, v, 1.0});
                edges.push_back({v, u, 1.0});
            }
            if (r + 1 < rows) {
                NodeID v = node_id(r + 1, c);
                edges.push_back({u, v, 1.0});
                edges.push_back({v, u, 1.0});
            }
        }
    }

    std::vector<uint32_t> offsets(n + 1, 0);
    for (auto& e : edges) offsets[e.source + 1]++;
    for (NodeID i = 1; i <= n; ++i) offsets[i] += offsets[i - 1];
    std::vector<NodeID> targets(edges.size());
    std::vector<Weight> weights(edges.size());
    auto pos = offsets;
    for (auto& e : edges) {
        uint32_t idx = pos[e.source]++;
        targets[idx] = e.target;
        weights[idx] = e.weight;
    }
    return ArrayGraph(std::move(offsets), std::move(targets),
                      std::move(weights), std::move(coords));
}

TEST_CASE("County fragility index produces populated results", "[county_fragility]") {
    auto grid = make_coord_grid(7, 7);

    CHBuildConfig ch_config;
    auto ch = build_ch(grid, ch_config);
    ShortcutIndex idx(ch);

    // Extract inner 5x5 region
    CountyFragilityConfig config;
    config.boundary.vertices = {
        {35.005, -82.995}, {35.005, -82.955},
        {35.055, -82.955}, {35.055, -82.995},
        {35.005, -82.995}
    };
    config.od_sample_count = 10;
    config.seed = 42;

    auto result = county_fragility_index(grid, ch, idx, config);

    // All sub-metrics should be populated
    REQUIRE(result.subgraph_nodes >= 16);  // at least inner nodes captured
    REQUIRE(result.subgraph_nodes <= 25);  // at most 5x5
    REQUIRE(result.subgraph_edges > 0);
    REQUIRE(result.algebraic_connectivity > 0.0);
    REQUIRE(result.kirchhoff_index_value > 0.0);
    REQUIRE(result.entry_point_count > 0);
    REQUIRE(result.composite_index > 0.0);
    REQUIRE(result.composite_index <= 1.0);
}

TEST_CASE("County fragility - grid has no bridges", "[county_fragility]") {
    auto grid = make_coord_grid(5, 5);

    CHBuildConfig ch_config;
    auto ch = build_ch(grid, ch_config);
    ShortcutIndex idx(ch);

    // Capture all 25 nodes
    CountyFragilityConfig config;
    config.boundary.vertices = {
        {34.99, -83.01}, {34.99, -82.95},
        {35.05, -82.95}, {35.05, -83.01},
        {34.99, -83.01}
    };
    config.od_sample_count = 5;

    auto result = county_fragility_index(grid, ch, idx, config);
    REQUIRE(result.bridges.bridges.empty());
}

// --- betweenness_samples default ---

namespace {

// A 12×12 grid: more than 100 nodes, so sampling matters.
ArrayGraph make_uneven_grid() {
    const NodeID k = 12;
    std::vector<uint32_t> offsets = {0};
    std::vector<NodeID> targets;
    std::vector<Weight> weights;
    std::vector<Coord> coords;
    for (NodeID r = 0; r < k; ++r)
        for (NodeID c = 0; c < k; ++c) {
            const NodeID u = r * k + c;
            coords.push_back({35.0 + 0.001 * r, -83.0 + 0.001 * c});
            const auto road = [&](NodeID v) {
                targets.push_back(v);
                // Irrational lengths: with tied routes, scores are sums of fractions whose rounding
                // (and so the order of near-equal roads) depends on thread timing.
                const double x = std::sqrt(2.0 + std::min(u, v) * 7 + std::max(u, v) * 313);
                weights.push_back(1.0 + x - std::floor(x));
            };
            if (r > 0) road(u - k);
            if (c > 0) road(u - 1);
            if (c + 1 < k) road(u + 1);
            if (r + 1 < k) road(u + k);
            offsets.push_back(static_cast<uint32_t>(targets.size()));
        }
    return ArrayGraph(std::move(offsets), std::move(targets), std::move(weights), std::move(coords));
}

const Polygon GRID_BOX{{{34.9, -83.1}, {35.1, -83.1}, {35.1, -82.9}, {34.9, -82.9}, {34.9, -83.1}}};

}  // namespace

TEST_CASE("County fragility: sampled betweenness is the default and leaves the composite alone",
          "[county]") {
    const auto g = make_uneven_grid();
    const auto ch = build_ch(g);
    const ShortcutIndex idx(ch);
    CountyFragilityConfig cfg;
    cfg.boundary = GRID_BOX;
    CHECK(cfg.betweenness_samples == 100u);
    CHECK_FALSE(cfg.betweenness_samples.is_set());
    const auto sampled = county_fragility_index(g, ch, idx, cfg);
    CHECK(sampled.betweenness.sources_used == 100);

    cfg.betweenness_samples = 0;
    CHECK(cfg.betweenness_samples.is_set());
    const auto exact = county_fragility_index(g, ch, idx, cfg);
    CHECK(exact.betweenness.sources_used == g.node_count());
    CHECK(exact.composite_index == sampled.composite_index);
    CHECK(exact.betweenness.edge_scores != sampled.betweenness.edge_scores);
}

TEST_CASE("County fragility: greedy betweenness elimination stays exact unless told otherwise",
          "[county]") {
    const auto g = make_uneven_grid();
    const auto ch = build_ch(g);
    const ShortcutIndex idx(ch);
    ProgressiveFragilityConfig cfg;
    cfg.base_config.boundary = GRID_BOX;
    cfg.selection_strategy = SelectionStrategy::GREEDY_BETWEENNESS;
    cfg.k_max = 25;
    const auto by_default = progressive_fragility(g, ch, idx, cfg).removal_sequence;
    cfg.base_config.betweenness_samples = 0;
    CHECK(progressive_fragility(g, ch, idx, cfg).removal_sequence == by_default);
    // Assigning the same number the default reads as is a choice, and is respected.
    cfg.base_config.betweenness_samples = 100;
    CHECK(progressive_fragility(g, ch, idx, cfg).removal_sequence != by_default);
}
