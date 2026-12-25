#include <catch2/catch_test_macros.hpp>
#include <catch2/matchers/catch_matchers_floating_point.hpp>
#include "gravel/analysis/county_fragility.h"
#include "gravel/analysis/progressive_fragility.h"
#include "gravel/ch/contraction.h"
#include "gravel/ch/shortcut_index.h"
#include "gravel/core/dijkstra.h"
#include "gravel/analysis/analysis_context.h"
#include "gravel/analysis/scenario_fragility.h"
#include "gravel/analysis/uncertainty.h"
#include <algorithm>
#include <cmath>
#include <limits>
#include <random>
#include <set>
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

// --- sampled route fragility: the worst detour if any one road closes ---

namespace {

constexpr double kInf = std::numeric_limits<double>::infinity();

ArrayGraph graph_from_edges(const std::vector<Coord>& coords, std::vector<Edge> edges) {
    std::stable_sort(edges.begin(), edges.end(),
                     [](const Edge& a, const Edge& b) { return a.source < b.source; });
    std::vector<uint32_t> offsets(coords.size() + 1, 0);
    std::vector<NodeID> targets;
    std::vector<Weight> weights;
    for (const auto& e : edges) {
        ++offsets[e.source + 1];
        targets.push_back(e.target);
        weights.push_back(e.weight);
    }
    for (std::size_t i = 1; i < offsets.size(); ++i) offsets[i] += offsets[i - 1];
    return ArrayGraph(std::move(offsets), std::move(targets), std::move(weights),
                      std::vector<Coord>(coords));
}

std::vector<Edge> edges_of(const ArrayGraph& g) {
    std::vector<Edge> out;
    for (NodeID u = 0; u < g.node_count(); ++u) {
        const auto t = g.outgoing_targets(u);
        const auto w = g.outgoing_weights(u);
        for (std::size_t i = 0; i < t.size(); ++i) out.push_back({u, t[i], w[i]});
    }
    return out;
}

Polygon around_everything() {
    Polygon p;
    p.vertices = {{34.0, -84.0}, {34.0, -82.0}, {36.0, -82.0}, {36.0, -84.0}, {34.0, -84.0}};
    return p;
}

CountyFragilityConfig routes_only(uint32_t samples) {
    CountyFragilityConfig cc;
    cc.boundary = around_everything();
    cc.od_sample_count = samples;
    cc.betweenness_samples = 2;
    cc.skip_spectral = true;
    return cc;
}

// Sparse random roads: two-way streets, one-way streets, parallel roads and dead ends.
ArrayGraph random_roads(uint64_t seed, NodeID n) {
    std::mt19937_64 rng(seed);
    std::uniform_int_distribution<NodeID> node(0, n - 1);
    std::uniform_real_distribution<double> length(1.0, 9.0), chance(0.0, 1.0);
    std::vector<Coord> coords;
    for (NodeID v = 0; v < n; ++v) coords.push_back({35.0 + 0.001 * v, -83.0 + 0.001 * (v % 7)});
    std::vector<Edge> edges;
    const auto road = [&](NodeID u, NodeID v) {
        const double w = length(rng);
        edges.push_back({u, v, w});
        if (chance(rng) < 0.8) edges.push_back({v, u, w});
    };
    for (NodeID v = 1; v < n; ++v) road(std::uniform_int_distribution<NodeID>(0, v - 1)(rng), v);
    for (NodeID i = 0; i < n; ++i) {
        const NodeID u = node(rng), v = node(rng);
        if (u == v) continue;
        road(u, v);
        if (chance(rng) < 0.2) road(u, v);
    }
    return graph_from_edges(coords, edges);
}

// Brute force: close every directed edge in turn and rerun Dijkstra, leaving out the dead-end stretches
// at both ends. Closing a road the route does not use cannot lengthen it, so the maximum over all other
// edges is the maximum over the route.
struct Expected {
    double ratio;
    bool dead_end;
};
Expected worst_ratio(const std::vector<Coord>& coords, const std::vector<Edge>& all,
                     const std::vector<std::pair<NodeID, NodeID>>& blocked, NodeID s, NodeID t) {
    const auto dist = [&](std::vector<Edge> edges, std::ptrdiff_t without = -1) {
        if (without >= 0) edges.erase(edges.begin() + without);
        return dijkstra(graph_from_edges(coords, edges), s).distances[t];
    };
    // Roads every s-t route must use, in the intact network.
    std::set<std::size_t> cuts;
    for (std::size_t i = 0; i < all.size(); ++i)
        if (dist(all, static_cast<std::ptrdiff_t>(i)) >= INF_WEIGHT) cuts.insert(i);
    std::set<std::size_t> access;
    const auto follow = [&](NodeID at, bool forward) {
        for (bool moved = true; moved;) {
            moved = false;
            for (std::size_t i : cuts) {
                if ((forward ? all[i].source : all[i].target) != at || access.count(i)) continue;
                access.insert(i);
                at = forward ? all[i].target : all[i].source;
                moved = true;
                break;
            }
        }
        return at;
    };
    const bool all_access = follow(s, true) == t;
    if (!all_access) follow(t, false);

    std::vector<Edge> open;
    std::vector<char> closable;
    for (std::size_t i = 0; i < all.size(); ++i) {
        const auto& e = all[i];
        const bool shut = std::any_of(blocked.begin(), blocked.end(), [&](const auto& b) {
            return (b.first == e.source && b.second == e.target) ||
                   (b.first == e.target && b.second == e.source);
        });
        if (shut) continue;
        open.push_back(e);
        closable.push_back(!access.count(i));
    }
    double worst = all_access ? kInf : dist(open);
    for (std::size_t i = 0; i < open.size(); ++i)
        if (closable[i]) worst = std::max(worst, dist(open, static_cast<std::ptrdiff_t>(i)));
    return {worst >= INF_WEIGHT ? kInf : worst / dist(all), !access.empty()};
}

}  // namespace

TEST_CASE("County routes: bottleneck matches brute force", "[county_fragility]") {
    std::size_t finite = 0, infinite = 0, stretched = 0, spared = 0;
    for (uint64_t seed = 1; seed <= 12; ++seed) {
        const auto g = random_roads(seed, 24);
        const auto all = edges_of(g);
        const auto ch = build_ch(g);
        const ShortcutIndex idx(ch);
        for (const bool with_blocked : {false, true}) {
            auto cc = routes_only(25);
            cc.seed = seed;
            if (with_blocked) {
                cc.blocked_edges = {{all[3].source, all[3].target},
                                    {all[20].source, all[20].target}};
            }
            const auto r = county_fragility_index(g, ch, idx, cc);
            double routes = 0, no_detour = 0, dead_ends = 0;
            for (const auto& f : r.sampled_fragilities) {
                if (!f.valid()) continue;
                const NodeID s = f.primary_path.front(), t = f.primary_path.back();
                const auto [want, dead_end] =
                    worst_ratio(g.raw_coords(), all, cc.blocked_edges, s, t);
                ++routes;
                no_detour += std::isinf(want);
                dead_ends += dead_end;
                const double got = f.bottleneck().fragility_ratio;
                INFO("seed " << seed << " blocked " << with_blocked << " route " << s << "->" << t);
                if (std::isinf(want)) {
                    CHECK(std::isinf(got));
                    ++infinite;
                } else {
                    CHECK_THAT(got, Catch::Matchers::WithinRel(want, 1e-9));
                    ++finite;
                    if (want > 1.0 + 1e-9) ++stretched;
                    if (dead_end) ++spared;
                }
            }
            REQUIRE(routes > 0);
            CHECK_THAT(r.no_detour_fraction, Catch::Matchers::WithinAbs(no_detour / routes, 1e-12));
            CHECK_THAT(r.dead_end_fraction, Catch::Matchers::WithinAbs(dead_ends / routes, 1e-12));
        }
    }
    // The comparison is only worth something if it saw every kind of route.
    CHECK(stretched > 50);
    CHECK(infinite > 25);
    CHECK(spared > 50);  // finite only because a dead-end stretch was set aside
    CHECK(finite >= stretched);
}

TEST_CASE("County routes: names the road whose closure hurts most", "[county_fragility]") {
    // A ring 0-1-2-3 with short sides, except that 3-0 is long.
    std::vector<Coord> coords = {{35.0, -83.0}, {35.0, -82.99}, {35.01, -82.99}, {35.01, -83.0}};
    std::vector<Edge> edges;
    const auto two_way = [&](NodeID u, NodeID v, double w) {
        edges.push_back({u, v, w});
        edges.push_back({v, u, w});
    };
    two_way(0, 1, 1.0);
    two_way(1, 2, 1.0);
    two_way(2, 3, 1.0);
    two_way(3, 0, 10.0);
    const auto g = graph_from_edges(coords, edges);
    const auto ch = build_ch(g);
    const ShortcutIndex idx(ch);
    auto cc = routes_only(200);
    cc.node_weights = {1, 1, 0, 0};
    const auto r = county_fragility_index(g, ch, idx, cc);
    REQUIRE_FALSE(r.sampled_fragilities.empty());
    for (const auto& f : r.sampled_fragilities) {  // 0 to 1: length 1, detour 1 + 1 + 10
        const auto& b = f.bottleneck();
        CHECK_THAT(b.fragility_ratio, Catch::Matchers::WithinAbs(12.0, 1e-12));
        CHECK_THAT(b.replacement_distance, Catch::Matchers::WithinAbs(12.0, 1e-12));
        CHECK(std::set<NodeID>{b.source, b.target} == std::set<NodeID>{0, 1});
    }
    CHECK_THAT(r.fragility_p50, Catch::Matchers::WithinAbs(12.0, 1e-12));

    // A second road alongside 0-1 takes over when the first closes.
    two_way(0, 1, 1.5);
    const auto doubled = graph_from_edges(coords, edges);
    const auto ch2 = build_ch(doubled);
    CHECK_THAT(county_fragility_index(doubled, ch2, ShortcutIndex(ch2), cc).fragility_p50,
               Catch::Matchers::WithinAbs(1.5, 1e-12));
}

TEST_CASE("County routes: a route with no way around counts, and closures never help",
          "[county_fragility]") {
    const auto grid = make_coord_grid(6, 6);
    std::vector<Edge> chain;
    for (NodeID v = 0; v + 1 < 36; ++v) {
        chain.push_back({v, v + 1, 1.0});
        chain.push_back({v + 1, v, 1.0});
    }
    const auto line = graph_from_edges(grid.raw_coords(), chain);
    // Only the route part of the composite, so the bridge count cannot account for the difference.
    auto cc = routes_only(40);
    cc.weights = {0.0, 0.0, 0.0, 1.0};
    const auto ch_g = build_ch(grid), ch_l = build_ch(line);
    const ShortcutIndex idx_g(ch_g), idx_l(ch_l);
    const auto g = county_fragility_index(grid, ch_g, idx_g, cc);
    const auto l = county_fragility_index(line, ch_l, idx_l, cc);
    CHECK(std::isinf(l.fragility_p50));
    CHECK_THAT(l.composite_index, Catch::Matchers::WithinAbs(1.0, 1e-12));
    CHECK(std::isfinite(g.fragility_p50));
    CHECK(g.composite_index < l.composite_index);
    CHECK(g.composite_index >= 0.5);

    // Cutting the grid in two severs routes; that must raise the score, not drop them from it.
    double last = g.composite_index;
    for (NodeID c = 0; c < 6; ++c) {
        cc.blocked_edges.push_back({12 + c, 18 + c});
        const double now = county_fragility_index(grid, ch_g, idx_g, cc).composite_index;
        CHECK(now >= last - 1e-12);
        last = now;
    }
    CHECK(last > g.composite_index + 0.1);
}

TEST_CASE("County routes: the sample now varies, so ensembles can measure it", "[county_fragility]") {
    const auto g = random_roads(5, 60);
    const auto ch = build_ch(g);
    EnsembleConfig ec;
    ec.base_config = routes_only(20);
    ec.num_runs = 8;
    const auto r = ensemble_fragility(g, ch, ShortcutIndex(ch), ec);
    CHECK(r.std_composite > 1e-4);  // well above rounding noise
}

TEST_CASE("County routes: a dead-end street is set aside, the only bridge is not",
          "[county_fragility]") {
    // Two triangles 0-1-2 and 3-4-5 joined by one bridge 2-3; house 6 is on a dead end off node 0.
    std::vector<Coord> coords;
    for (NodeID v = 0; v < 7; ++v) coords.push_back({35.0 + 0.001 * v, -83.0 + 0.001 * (v % 3)});
    std::vector<Edge> edges;
    for (auto [u, v] : std::vector<std::pair<NodeID, NodeID>>{
             {0, 1}, {1, 2}, {0, 2}, {2, 3}, {3, 4}, {4, 5}, {3, 5}, {0, 6}}) {
        edges.push_back({u, v, 1.0});
        edges.push_back({v, u, 1.0});
    }
    const auto g = graph_from_edges(coords, edges);
    const auto ch = build_ch(g);
    const ShortcutIndex idx(ch);
    const auto between = [&](NodeID a, NodeID b) {
        auto cc = routes_only(60);
        cc.node_weights.assign(7, 0.0);
        cc.node_weights[a] = cc.node_weights[b] = 1.0;
        return cc;
    };

    // House 6 to node 1: 6-0-1 is 2 long, or 3 by way of node 2.
    auto cc = between(6, 1);
    auto r = county_fragility_index(g, ch, idx, cc);
    CHECK_THAT(r.fragility_p50, Catch::Matchers::WithinAbs(1.5, 1e-12));
    CHECK(r.no_detour_fraction == 0.0);
    CHECK(r.dead_end_fraction == 1.0);
    // Closing the dead end itself still cuts the house off.
    cc.blocked_edges = {{0, 6}};
    CHECK(county_fragility_index(g, ch, idx, cc).no_detour_fraction == 1.0);
    // A dead end that closures create is damage too: with 0-2 shut, 0-1 is the only way on.
    cc.blocked_edges = {{0, 2}};
    r = county_fragility_index(g, ch, idx, cc);
    CHECK(r.no_detour_fraction == 1.0);
    CHECK(r.sampled_fragilities.front().bottleneck().source != 6);
    CHECK(r.sampled_fragilities.front().bottleneck().target != 6);

    r = county_fragility_index(g, ch, idx, between(6, 5));  // has to cross the bridge
    CHECK(r.no_detour_fraction == 1.0);
    const auto& b = r.sampled_fragilities.front().bottleneck();
    CHECK(std::set<NodeID>{b.source, b.target} == std::set<NodeID>{2, 3});
}
