#include <catch2/catch_test_macros.hpp>
#include <catch2/matchers/catch_matchers_floating_point.hpp>
#include "gravel/analysis/location_fragility.h"
#include "gravel/analysis/tiled_fragility.h"
#include "gravel/ch/contraction.h"
#include <algorithm>
#include <limits>
#include <stdexcept>
#include <utility>
#include <vector>

using namespace gravel;
using Catch::Matchers::WithinAbs;

// Build a grid with coordinates centered around a point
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

// Build a line graph (chain) with coordinates
static ArrayGraph make_coord_chain(uint32_t n) {
    std::vector<Edge> edges;
    std::vector<Coord> coords(n);
    for (uint32_t i = 0; i < n; ++i) {
        coords[i] = {35.0, -83.0 + i * 0.005};
        if (i + 1 < n) {
            edges.push_back({i, i + 1, 1.0});
            edges.push_back({i + 1, i, 1.0});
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

TEST_CASE("Location fragility - grid has low isolation risk", "[location_fragility]") {
    auto grid = make_coord_grid(7, 7);
    auto ch = build_ch(grid);

    LocationFragilityConfig config;
    config.center = {35.03, -83.03};
    config.radius_meters = 5000;
    config.seed = 42;

    auto result = location_fragility(grid, ch, config);

    REQUIRE(result.reachable_nodes > 0);
    REQUIRE(result.isolation_risk >= 0.0);
    REQUIRE(result.isolation_risk <= 1.0);
    REQUIRE(!result.curve.empty());
}

TEST_CASE("Location fragility - a fragment beside a merged-away center does not score 0",
          "[location_fragility]") {
    // A grid with one bent road through its middle. The bend is the nearest node to the center and
    // is contracted away; a two-node fragment that joins nothing lies closer than either of its ends.
    auto build = [](bool with_fragment, bool one_way) {
        constexpr NodeID side = 25;
        constexpr NodeID grid_nodes = side * side;
        const auto grid = make_coord_grid(side, side);
        std::vector<Coord> coords;
        std::vector<Edge> edges;
        for (NodeID u = 0; u < grid_nodes; ++u) {
            coords.push_back(*grid.node_coordinate(u));
            for (NodeID v : grid.outgoing_targets(u)) edges.push_back({u, v, 1.0});
        }
        const NodeID a = 12 * side + 12, b = a + 1, bend = grid_nodes;
        coords.push_back({35.125, -82.875});
        edges.push_back({a, bend, 1.0});
        edges.push_back({bend, b, 1.0});
        if (!one_way) {
            edges.push_back({bend, a, 1.0});
            edges.push_back({b, bend, 1.0});
        }
        if (with_fragment) {
            coords.push_back({35.1252, -82.875});
            coords.push_back({35.1254, -82.875});
            edges.push_back({bend + 1, bend + 2, 1.0});
            edges.push_back({bend + 2, bend + 1, 1.0});
        }
        std::stable_sort(edges.begin(), edges.end(),
                         [](const Edge& x, const Edge& y) { return x.source < y.source; });
        std::vector<uint32_t> offsets(coords.size() + 1, 0);
        std::vector<NodeID> targets;
        std::vector<Weight> weights;
        for (const auto& e : edges) {
            offsets[e.source + 1]++;
            targets.push_back(e.target);
            weights.push_back(e.weight);
        }
        for (size_t i = 1; i < offsets.size(); ++i) offsets[i] += offsets[i - 1];
        return ArrayGraph(std::move(offsets), std::move(targets), std::move(weights),
                          std::move(coords));
    };

    LocationFragilityConfig config;
    config.center = {35.125, -82.875};
    config.radius_meters = 30000;
    config.removal_fraction = 0.3;
    for (const bool one_way : {false, true}) {
        const auto clean = build(false, one_way);
        const auto beside = build(true, one_way);
        const auto expected = location_fragility(clean, build_ch(clean), config);
        const auto actual = location_fragility(beside, build_ch(beside), config);
        REQUIRE(expected.isolation_risk > 0.001);
        REQUIRE(actual.reachable_nodes == expected.reachable_nodes);
        REQUIRE_THAT(actual.isolation_risk, WithinAbs(expected.isolation_risk, 1e-12));
        REQUIRE_THAT(actual.auc_normalized, WithinAbs(expected.auc_normalized, 1e-12));
    }
}

TEST_CASE("Location fragility - chain has high isolation risk", "[location_fragility]") {
    auto chain = make_coord_chain(20);
    auto ch = build_ch(chain);

    LocationFragilityConfig config;
    config.center = {35.0, -83.0 + 10 * 0.005};
    config.radius_meters = 5000;
    config.seed = 42;

    auto result = location_fragility(chain, ch, config);

    REQUIRE(result.reachable_nodes > 0);
    // Chain is maximally fragile - every edge is on a shortest path
    REQUIRE(result.isolation_risk > 0.1);
}

TEST_CASE("Location fragility - isolation_risk in [0, 1]", "[location_fragility]") {
    auto grid = make_coord_grid(5, 5);
    auto ch = build_ch(grid);

    LocationFragilityConfig config;
    config.center = {35.02, -83.02};
    config.radius_meters = 3000;

    auto result = location_fragility(grid, ch, config);

    REQUIRE(result.isolation_risk >= 0.0);
    REQUIRE(result.isolation_risk <= 1.0);
    REQUIRE(result.directional_coverage >= 0.0);
    REQUIRE(result.directional_coverage <= 1.0);
}

TEST_CASE("Location fragility - chain vs grid comparison", "[location_fragility]") {
    auto grid = make_coord_grid(7, 7);
    auto chain = make_coord_chain(20);

    auto grid_ch = build_ch(grid);
    auto chain_ch = build_ch(chain);

    LocationFragilityConfig config;
    config.radius_meters = 5000;
    config.seed = 42;

    config.center = {35.03, -83.03};
    auto grid_result = location_fragility(grid, grid_ch, config);

    config.center = {35.0, -83.0 + 10 * 0.005};
    auto chain_result = location_fragility(chain, chain_ch, config);

    // Chain should have higher isolation risk than grid
    REQUIRE(chain_result.isolation_risk > grid_result.isolation_risk);
}

TEST_CASE("Location fragility - greedy betweenness produces removal sequence", "[location_fragility]") {
    auto grid = make_coord_grid(5, 5);
    auto ch = build_ch(grid);

    LocationFragilityConfig config;
    config.center = {35.02, -83.02};
    config.radius_meters = 5000;
    config.strategy = SelectionStrategy::GREEDY_BETWEENNESS;
    config.seed = 42;

    auto result = location_fragility(grid, ch, config);

    if (result.sp_edges_removed > 0) {
        REQUIRE(!result.removal_sequence.empty());
        REQUIRE(!result.curve.empty());
    }
}

TEST_CASE("Location fragility - curve length matches k_edges", "[location_fragility]") {
    auto grid = make_coord_grid(5, 5);
    auto ch = build_ch(grid);

    LocationFragilityConfig config;
    config.center = {35.02, -83.02};
    config.radius_meters = 5000;
    config.removal_fraction = 0.20f;
    config.monte_carlo_runs = 5;
    config.seed = 42;

    auto result = location_fragility(grid, ch, config);

    if (result.sp_edges_removed > 0) {
        REQUIRE(result.curve.size() == result.sp_edges_removed + 1);
    }
}

// --- isolation_weights ---

TEST_CASE("Isolation weights: each part on its own, by hand", "[isolation_weights]") {
    // Center 0 with roads to 1..4 in four sectors; 0-1 also has a detour (0-5-1, 13 long against 5).
    std::vector<Coord> coords = {{35.0, -83.0},   {35.01, -82.99}, {34.99, -82.99},
                                 {34.99, -83.01}, {35.01, -83.01}, {35.012, -82.995}};
    std::vector<Edge> edges;
    const auto road = [&](NodeID u, NodeID v, Weight w) {
        edges.push_back({u, v, w});
        edges.push_back({v, u, w});
    };
    for (NodeID v = 1; v <= 4; ++v) road(0, v, 5.0);
    road(0, 5, 6.0);
    road(5, 1, 7.0);
    std::vector<uint32_t> offsets(coords.size() + 1, 0);
    for (const auto& e : edges) ++offsets[e.source + 1];
    for (std::size_t i = 1; i < offsets.size(); ++i) offsets[i] += offsets[i - 1];
    std::vector<NodeID> targets(edges.size());
    std::vector<Weight> lengths(edges.size());
    auto pos = offsets;
    for (const auto& e : edges) {
        targets[pos[e.source]] = e.target;
        lengths[pos[e.source]++] = e.weight;
    }
    const ArrayGraph g(std::move(offsets), std::move(targets), std::move(lengths), coords);
    const auto ch = build_ch(g);

    LocationFragilityConfig cfg;
    cfg.center = {35.0, -83.0};
    cfg.radius_meters = 5000;
    cfg.angular_bins = 4;
    cfg.strategy = SelectionStrategy::GREEDY_FRAGILITY;
    cfg.removal_fraction = 0.2f;  // one of the five roads on shortest paths
    const auto risk = [&](double a, double b, double c) {
        cfg.isolation_weights = {a, b, c};
        return location_fragility(g, ch, cfg).isolation_risk;
    };
    // The greedy strategy removes the road that scores worst under the weights in use.
    CHECK_THAT(risk(1, 0, 0), WithinAbs(1.0 / 5, 1e-12));      // cut off one of five places
    // Losing 0-1 makes that trip 13/5; losing 0-5 makes that one 12/6. Mean ratio over five places.
    CHECK_THAT(risk(0, 1, 0), WithinAbs(((13.0 / 5 + 4) / 5 - 1) / 5, 1e-12));
    CHECK_THAT(risk(0, 0, 1), WithinAbs(1.0 / 4, 1e-12));      // one sector of four
    CHECK_THAT(risk(1, 0, 3), WithinAbs(0.25 / 5 + 0.75 / 4, 1e-12));
    // Only proportions matter, and the defaults are 0.5 / 0.3 / 0.2.
    const double by_default = [&] {
        cfg.isolation_weights = {};
        return location_fragility(g, ch, cfg).isolation_risk;
    }();
    CHECK_THAT(by_default, WithinAbs(0.5 / 5 + 0.2 / 4, 1e-12));
    CHECK(risk(0.5, 0.3, 0.2) == by_default);
    CHECK(risk(5, 3, 2) == by_default);
}

TEST_CASE("Isolation weights: invalid weights are rejected", "[isolation_weights]") {
    const auto g = make_coord_grid(5, 5);
    const auto ch = build_ch(g);
    const double nan = std::numeric_limits<double>::quiet_NaN();
    const double inf = std::numeric_limits<double>::infinity();
    for (const IsolationWeights& w :
         {IsolationWeights{-0.1, 0.5, 0.6}, IsolationWeights{0, 0, 0}, IsolationWeights{nan, 1, 1},
          IsolationWeights{1, inf, 1}}) {
        LocationFragilityConfig cfg;
        cfg.center = {35.02, -82.98};
        cfg.isolation_weights = w;
        CHECK_THROWS_AS(location_fragility(g, ch, cfg), std::invalid_argument);
        TileConfig tiles;
        tiles.min_lat = 35.0; tiles.max_lat = 35.04;
        tiles.min_lon = -83.0; tiles.max_lon = -82.96;
        tiles.tile_size_meters = 1000;
        tiles.location_config = cfg;
        CHECK_THROWS_AS(tiled_fragility_analysis(g, ch, tiles), std::invalid_argument);
    }
}

TEST_CASE("Location fragility - every strategy runs its curve from worst to intact",
          "[location_fragility]") {
    const auto g = make_coord_chain(20);
    const auto ch = build_ch(g);
    LocationFragilityConfig cfg;
    cfg.center = {35.0, -83.0 + 10 * 0.005};
    cfg.radius_meters = 10000.0;
    cfg.removal_fraction = 0.2;
    cfg.sample_count = 20;

    // Sectors with no road read as uncovered even with nothing removed.
    double intact = -1.0;
    for (auto strategy : {SelectionStrategy::MONTE_CARLO, SelectionStrategy::GREEDY_BETWEENNESS,
                          SelectionStrategy::GREEDY_FRAGILITY}) {
        INFO("strategy " << static_cast<int>(strategy));
        cfg.strategy = strategy;
        const auto r = location_fragility(g, ch, cfg);
        REQUIRE(r.curve.size() == r.sp_edges_removed + 1);
        for (uint32_t i = 0; i < r.curve.size(); ++i) {
            CHECK(r.curve[i].k == r.sp_edges_removed - i);
            CHECK_FALSE(r.curve[i].run_values.empty());
        }
        CHECK(r.isolation_risk == r.curve.front().mean_isolation_risk);
        CHECK(r.baseline_isolation_risk == r.curve.back().mean_isolation_risk);
        CHECK(r.isolation_risk > r.baseline_isolation_risk);
        // The intact network does not depend on how roads are chosen for removal.
        if (intact < 0.0) intact = r.baseline_isolation_risk;
        CHECK_THAT(r.baseline_isolation_risk, WithinAbs(intact, 1e-12));
    }
    CHECK(intact > 0.0);
}

TEST_CASE("Location fragility - greedy fragility is at least as damaging as greedy betweenness",
          "[location_fragility]") {
    const auto g = make_coord_chain(20);
    const auto ch = build_ch(g);
    LocationFragilityConfig cfg;
    cfg.center = {35.0, -83.0 + 10 * 0.005};
    cfg.radius_meters = 10000.0;
    cfg.removal_fraction = 0.01;  // a single road, where picking the worst one is optimal
    cfg.sample_count = 20;
    cfg.strategy = SelectionStrategy::GREEDY_BETWEENNESS;
    const auto by_traffic = location_fragility(g, ch, cfg);
    cfg.strategy = SelectionStrategy::GREEDY_FRAGILITY;
    const auto by_damage = location_fragility(g, ch, cfg);
    REQUIRE(by_damage.sp_edges_removed == 1);
    CHECK(by_damage.isolation_risk >= by_traffic.isolation_risk);
}
