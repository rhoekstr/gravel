// Per-node weights (people, jobs, …) in the analyses, and carrying them through contraction.
#include <catch2/catch_test_macros.hpp>
#include <catch2/matchers/catch_matchers_floating_point.hpp>
#include "gravel/analysis/analysis_context.h"
#include "gravel/analysis/county_fragility.h"
#include "gravel/analysis/location_fragility.h"
#include "gravel/analysis/od_sampling.h"
#include "gravel/analysis/progressive_fragility.h"
#include "gravel/analysis/tiled_fragility.h"
#include "gravel/ch/contraction.h"
#include "gravel/ch/shortcut_index.h"
#include "gravel/core/dijkstra.h"
#include "gravel/simplify/simplify.h"

#include <cmath>
#include <cstdint>
#include <limits>
#include <map>
#include <numeric>
#include <random>
#include <set>
#include <stdexcept>
#include <utility>
#include <vector>

using namespace gravel;
using Catch::Matchers::WithinAbs;

namespace {

constexpr Coord CENTER{35.0, -83.0};

ArrayGraph make_graph(const std::vector<Coord>& coords, const std::vector<Edge>& edges) {
    std::vector<uint32_t> offsets(coords.size() + 1, 0);
    for (const auto& e : edges) ++offsets[e.source + 1];
    std::partial_sum(offsets.begin(), offsets.end(), offsets.begin());
    std::vector<NodeID> targets(edges.size());
    std::vector<Weight> weights(edges.size());
    auto pos = offsets;
    for (const auto& e : edges) {
        targets[pos[e.source]] = e.target;
        weights[pos[e.source]++] = e.weight;
    }
    return ArrayGraph(std::move(offsets), std::move(targets), std::move(weights), coords);
}

void two_way(std::vector<Edge>& edges, NodeID u, NodeID v, Weight w) {
    edges.push_back({u, v, w});
    edges.push_back({v, u, w});
}

// A k×k grid of junctions centred on CENTER, with random weights. With `subdivide`, every road also
// has a degree-2 node in its middle; those come after the k*k junctions.
ArrayGraph make_town(uint32_t k, bool subdivide, uint64_t seed = 3) {
    std::mt19937_64 rng(seed);
    std::vector<Coord> coords;
    for (uint32_t r = 0; r < k; ++r)
        for (uint32_t c = 0; c < k; ++c)
            coords.push_back({CENTER.lat + (r - (k - 1) / 2.0) * 0.002,
                              CENTER.lon + (c - (k - 1) / 2.0) * 0.002});
    std::vector<Edge> edges;
    const auto road = [&](NodeID u, NodeID v) {
        const Weight w = static_cast<Weight>(2 + rng() % 7);
        if (!subdivide) return two_way(edges, u, v, w);
        const auto mid = static_cast<NodeID>(coords.size());
        coords.push_back({(coords[u].lat + coords[v].lat) / 2, (coords[u].lon + coords[v].lon) / 2});
        two_way(edges, u, mid, w / 4);
        two_way(edges, mid, v, 3 * w / 4);
    };
    for (uint32_t r = 0; r < k; ++r)
        for (uint32_t c = 0; c < k; ++c) {
            const NodeID u = r * k + c;
            if (c + 1 < k) road(u, u + 1);
            if (r + 1 < k) road(u, u + k);
        }
    return make_graph(coords, edges);
}

Polygon everything() {
    return {{{34.0, -84.0}, {36.0, -84.0}, {36.0, -82.0}, {34.0, -82.0}, {34.0, -84.0}}};
}

std::vector<double> random_people(NodeID n, uint64_t seed) {
    std::mt19937_64 rng(seed);
    std::vector<double> w(n);
    for (auto& x : w) {
        const double u = static_cast<double>(rng() % 1000) / 1000.0;
        x = rng() % 3 == 0 ? 0.0 : std::exp(4.0 * u);  // a third empty, the rest skewed
    }
    return w;
}

LocationFragilityConfig location_config(uint32_t samples) {
    LocationFragilityConfig cfg;
    cfg.center = CENTER;
    cfg.radius_meters = 20000;
    cfg.sample_count = samples;
    cfg.strategy = SelectionStrategy::GREEDY_BETWEENNESS;
    cfg.betweenness_samples = 0;  // exact, so the removed roads do not depend on the seed
    cfg.removal_fraction = 0.3f;
    return cfg;
}

// Isolation of `source`, from the definition: Dijkstra with and without the removed roads.
double isolation_by_hand(const ArrayGraph& g, NodeID source, const std::vector<double>& people,
                         const std::vector<std::pair<NodeID, NodeID>>& removed, uint32_t sectors) {
    std::set<std::pair<NodeID, NodeID>> gone;
    for (auto [u, v] : removed) { gone.insert({u, v}); gone.insert({v, u}); }
    std::vector<Edge> open;
    for (NodeID u = 0; u < g.node_count(); ++u)
        for (std::size_t i = 0; i < g.outgoing_targets(u).size(); ++i)
            if (!gone.count({u, g.outgoing_targets(u)[i]}))
                open.push_back({u, g.outgoing_targets(u)[i], g.outgoing_weights(u)[i]});
    const ArrayGraph cut(g.node_count(), std::move(open));

    constexpr double pi = 3.14159265358979323846;
    double all = 0, lost = 0, stretch = 0;
    std::set<int> covered;
    for (NodeID v = 0; v < g.node_count(); ++v) {
        if (v == source || people[v] == 0.0) continue;
        const Weight before = dijkstra_pair(g, source, v), after = dijkstra_pair(cut, source, v);
        all += people[v];
        if (after >= INF_WEIGHT) { lost += people[v]; continue; }
        stretch += people[v] * std::min(6.0, after / std::max(1.0, before));
        const Coord c = *g.node_coordinate(v);
        const double lat1 = CENTER.lat * pi / 180, lat2 = c.lat * pi / 180;
        const double dlon = (c.lon - CENTER.lon) * pi / 180;
        double b = std::atan2(std::sin(dlon) * std::cos(lat2),
                              std::cos(lat1) * std::sin(lat2) -
                                  std::sin(lat1) * std::cos(lat2) * std::cos(dlon));
        if (b < 0) b += 2 * pi;
        covered.insert(static_cast<int>(b / (2 * pi / sectors)) % static_cast<int>(sectors));
    }
    const double inflation = lost < all ? (stretch / (all - lost) - 1.0) / 5.0 : 0.0;
    return 0.5 * lost / all + 0.3 * std::min(1.0, inflation) +
           0.2 * (1.0 - static_cast<double>(covered.size()) / sectors);
}

}  // namespace

// --- carry_node_weights ---

TEST_CASE("carry_node_weights: removed nodes give their weight to the nearest survivor",
          "[node_weights]") {
    // 0 -1- 1 -1- 2 -1- 3 -3- 4, one-way 0→…→4; nodes 0 and 4 survive.
    const ArrayGraph g(5, {{0, 1, 1.0}, {1, 2, 1.0}, {2, 3, 1.0}, {3, 4, 3.0}});
    // Node 1 is nearer 0, node 2 nearer 0 (2 vs 4), node 3 is equidistant (3 vs 3): lower ID wins.
    CHECK(carry_node_weights(g, {0, 4}, {1, 10, 100, 1000, 5}) == std::vector<double>{1111, 5});
    // New IDs follow new_to_original, whatever its order. Now 4 has the lower new ID.
    CHECK(carry_node_weights(g, {4, 0}, {1, 10, 100, 1000, 5}) == std::vector<double>{1005, 111});
    // Everything survives: weights are just reordered.
    CHECK(carry_node_weights(g, {4, 3, 2, 1, 0}, {1, 2, 3, 4, 5}) ==
          std::vector<double>{5, 4, 3, 2, 1});
    CHECK_THROWS_AS(carry_node_weights(g, {0, 4}, {1, 2, 3}), std::invalid_argument);
    CHECK_THROWS_AS(carry_node_weights(g, {0, 9}, {1, 2, 3, 4, 5}), std::out_of_range);
}

TEST_CASE("carry_node_weights: contraction keeps the total and matches brute force",
          "[node_weights]") {
    const auto g = make_town(12, true);
    const auto people = random_people(g.node_count(), 5);
    const auto simplified = contract_degree2(g, {}, {}, false);
    REQUIRE(simplified.graph->node_count() < g.node_count() / 2);
    const auto carried = carry_node_weights(g, simplified.new_to_original, people);

    std::vector<double> expected(simplified.new_to_original.size(), 0.0);
    std::vector<std::vector<Weight>> from;  // roads are two-way here, so distances are symmetric
    for (NodeID s : simplified.new_to_original) from.push_back(dijkstra(g, s).distances);
    for (NodeID v = 0; v < g.node_count(); ++v) {
        std::size_t best = 0;
        for (std::size_t i = 1; i < from.size(); ++i)
            if (from[i][v] < from[best][v]) best = i;
        expected[best] += people[v];
    }
    REQUIRE(carried.size() == expected.size());
    for (std::size_t i = 0; i < carried.size(); ++i)
        REQUIRE_THAT(carried[i], WithinAbs(expected[i], 1e-9));
    CHECK_THAT(std::accumulate(carried.begin(), carried.end(), 0.0),
               WithinAbs(std::accumulate(people.begin(), people.end(), 0.0), 1e-6));
}

// --- location ---

TEST_CASE("location node_weights: hand-computed star", "[node_weights]") {
    // Four one-road neighbourhoods; 70 of the 100 people live to the north-east.
    std::vector<Coord> coords = {CENTER,
                                 {35.01, -82.99}, {34.99, -82.99}, {34.99, -83.01}, {35.01, -83.01}};
    std::vector<Edge> edges;
    for (NodeID v = 1; v <= 4; ++v) two_way(edges, 0, v, 5.0);
    const auto g = make_graph(coords, edges);
    const auto ch = build_ch(g);

    LocationFragilityConfig cfg;
    cfg.center = CENTER;
    cfg.radius_meters = 5000;
    cfg.angular_bins = 4;
    cfg.strategy = SelectionStrategy::GREEDY_FRAGILITY;
    cfg.removal_fraction = 0.25f;  // one of the four roads
    // One road of four gone: 0.5 * 1/4 + 0.2 * 1/4.
    CHECK_THAT(location_fragility(g, ch, cfg).curve[1].mean_isolation_risk, WithinAbs(0.175, 1e-12));

    // Weighted, the worst road is the one with the people: 0.5 * 70/100 + 0.2 * 1/4. The 900 at the
    // center itself cannot be cut off from it and do not count.
    cfg.node_weights = {900, 70, 10, 10, 10};
    const auto r = location_fragility(g, ch, cfg);
    CHECK_THAT(r.curve[1].mean_isolation_risk, WithinAbs(0.40, 1e-12));
    CHECK(r.removal_sequence == std::vector<std::pair<NodeID, NodeID>>{{0, 1}});
}

TEST_CASE("location node_weights: equal weights reproduce the unweighted result", "[node_weights]") {
    const auto g = make_town(9, false);
    const auto ch = build_ch(g);
    for (auto strategy : {SelectionStrategy::MONTE_CARLO, SelectionStrategy::GREEDY_BETWEENNESS}) {
        auto cfg = location_config(1000);
        cfg.strategy = strategy;
        const auto plain = location_fragility(g, ch, cfg);
        cfg.node_weights.assign(g.node_count(), 2.0);
        const auto weighted = location_fragility(g, ch, cfg);
        REQUIRE(plain.curve.size() == weighted.curve.size());
        REQUIRE(plain.isolation_risk > 0.0);
        for (std::size_t k = 0; k < plain.curve.size(); ++k)
            CHECK_THAT(weighted.curve[k].mean_isolation_risk,
                       WithinAbs(plain.curve[k].mean_isolation_risk, 1e-12));
        CHECK(plain.directional_coverage == weighted.directional_coverage);
        CHECK_THAT(weighted.directional_asymmetry, WithinAbs(plain.directional_asymmetry, 1e-12));
    }
}

TEST_CASE("location node_weights: full count matches the definition", "[node_weights]") {
    const auto g = make_town(9, false);
    const auto ch = build_ch(g);
    const NodeID source = 40;  // the junction at CENTER
    for (uint64_t seed = 0; seed < 5; ++seed) {
        auto cfg = location_config(1000);
        cfg.node_weights = random_people(g.node_count(), seed);
        const auto r = location_fragility(g, ch, cfg);
        CHECK_THAT(r.isolation_risk,
                   WithinAbs(isolation_by_hand(g, source, cfg.node_weights, r.removal_sequence, 8),
                             1e-9));
    }
}

TEST_CASE("location node_weights: a sample estimates the full count", "[node_weights]") {
    const auto g = make_town(21, false);
    const auto ch = build_ch(g);
    auto cfg = location_config(1000);
    cfg.removal_fraction = 0.6f;
    // Most people live in the north, so counting intersections gives a different answer.
    cfg.node_weights = random_people(g.node_count(), 11);
    for (NodeID v = 0; v < g.node_count(); ++v)
        if (g.node_coordinate(v)->lat > CENTER.lat + 0.005) cfg.node_weights[v] *= 20;
    const double full = location_fragility(g, ch, cfg).isolation_risk;
    auto unweighted = cfg;
    unweighted.node_weights.clear();
    const double by_intersection = location_fragility(g, ch, unweighted).isolation_risk;

    cfg.sample_count = 60;
    double sum = 0.0, sum_sq = 0.0;
    const int runs = 200;
    for (int s = 0; s < runs; ++s) {
        cfg.seed = 1000 + s;
        const double x = location_fragility(g, ch, cfg).isolation_risk;
        sum += x;
        sum_sq += x * x;
    }
    const double mean = sum / runs;
    const double standard_error = std::sqrt((sum_sq / runs - mean * mean) / runs);
    INFO("full " << full << " mean " << mean << " se " << standard_error << " unweighted "
                 << by_intersection);
    const double tolerance = 4 * standard_error + 0.001;
    CHECK(std::abs(mean - full) < tolerance);
    CHECK(std::abs(by_intersection - full) > 2 * tolerance);  // the check can tell them apart
}

TEST_CASE("location node_weights: weight on contracted nodes is not lost", "[node_weights]") {
    const auto g = make_town(17, true);  // 289 junctions + 544 mid-road nodes: contraction runs
    const auto ch = build_ch(g);
    const NodeID source = 144;  // the junction at CENTER
    const auto simplified = contract_degree2(g, {}, {}, false);
    REQUIRE(simplified.original_to_new.count(source));
    const NodeID kept_source = simplified.original_to_new.at(source);

    auto cfg = location_config(5000);
    cfg.node_weights.assign(g.node_count(), 0.0);
    std::mt19937_64 rng(2);
    for (NodeID v = 289; v < g.node_count(); ++v)  // everyone lives mid-road
        cfg.node_weights[v] = static_cast<double>(rng() % 50);
    for (NodeID v : g.outgoing_targets(source)) cfg.node_weights[v] = 0.0;
    const auto r = location_fragility(g, ch, cfg);
    REQUIRE(r.subgraph_nodes < 300);
    REQUIRE(r.isolation_risk > 0.0);

    // The same people, moved by hand to the junction nearest them, give the same answer.
    const auto carried = carry_node_weights(g, simplified.new_to_original, cfg.node_weights);
    REQUIRE(carried[kept_source] == 0.0);
    auto moved = cfg;
    moved.node_weights.assign(g.node_count(), 0.0);
    for (std::size_t i = 0; i < carried.size(); ++i)
        moved.node_weights[simplified.new_to_original[i]] = carried[i];
    const auto by_hand = location_fragility(g, ch, moved);
    CHECK(by_hand.removal_sequence == r.removal_sequence);
    CHECK_THAT(by_hand.isolation_risk, WithinAbs(r.isolation_risk, 1e-12));

    // A big neighbourhood half a block away contracts onto the source. Those people still count,
    // as connected: what is left of the risk is the part about compass coverage.
    NodeID next_door = INVALID_NODE;
    for (NodeID v : g.outgoing_targets(source)) {
        std::vector<double> one(g.node_count(), 0.0);
        one[v] = 1.0;
        if (carry_node_weights(g, simplified.new_to_original, one)[kept_source] == 1.0) next_door = v;
    }
    REQUIRE(next_door != INVALID_NODE);
    cfg.node_weights[next_door] = 1e9;
    const auto crowded = location_fragility(g, ch, cfg);
    CHECK(crowded.isolation_risk < r.isolation_risk);
    CHECK_THAT(crowded.isolation_risk, WithinAbs(0.2 * (1.0 - r.directional_coverage), 1e-3));
}

TEST_CASE("location node_weights: invalid weights are rejected", "[node_weights]") {
    const auto g = make_town(6, false);
    const auto ch = build_ch(g);
    const NodeID n = g.node_count();
    std::vector<std::vector<double>> bad = {
        std::vector<double>(n - 1, 1.0), std::vector<double>(n + 1, 1.0), std::vector<double>(n, 0.0),
        std::vector<double>(n, 1.0), std::vector<double>(n, 1.0), std::vector<double>(n, 1.0)};
    bad[3][4] = -1.0;
    bad[4][4] = std::numeric_limits<double>::quiet_NaN();
    bad[5][4] = std::numeric_limits<double>::infinity();
    const ShortcutIndex idx(ch);
    for (const auto& w : bad) {
        auto cfg = location_config(10);
        cfg.node_weights = w;
        CHECK_THROWS_AS(location_fragility(g, ch, cfg), std::invalid_argument);

        TileConfig tiles;
        tiles.min_lat = 34.99; tiles.max_lat = 35.01;
        tiles.min_lon = -83.01; tiles.max_lon = -82.99;
        tiles.tile_size_meters = 500;
        tiles.location_config = cfg;
        CHECK_THROWS_AS(tiled_fragility_analysis(g, ch, tiles), std::invalid_argument);

        SamplingConfig sc;
        sc.node_weights = w;
        CHECK_THROWS_AS(stratified_sample(g, ch, sc), std::invalid_argument);

        CountyFragilityConfig cc;
        cc.boundary = everything();
        cc.node_weights = w;
        CHECK_THROWS_AS(county_fragility_index(g, ch, idx, cc), std::invalid_argument);

        for (auto strategy : {SelectionStrategy::MONTE_CARLO, SelectionStrategy::GREEDY_BETWEENNESS,
                              SelectionStrategy::GREEDY_FRAGILITY}) {
            ProgressiveFragilityConfig pc;
            pc.base_config = cc;
            pc.k_max = 1;
            pc.selection_strategy = strategy;
            CHECK_THROWS_AS(progressive_fragility(g, ch, idx, pc), std::invalid_argument);
        }
    }
}

TEST_CASE("location node_weights: nobody in reach means no isolation", "[node_weights]") {
    const auto g = make_town(6, false);
    const auto ch = build_ch(g);
    auto cfg = location_config(100);
    cfg.radius_meters = 250;  // the four junctions around the center; the people are in the corner
    cfg.node_weights.assign(g.node_count(), 0.0);
    cfg.node_weights[0] = 50.0;
    const auto r = location_fragility(g, ch, cfg);
    CHECK(r.reachable_nodes == 4);
    CHECK(r.curve.empty());
    CHECK(r.isolation_risk == 0.0);
}

// --- O-D sampling, county, progressive ---

TEST_CASE("node_weights: O-D sampling follows the weights", "[node_weights]") {
    const auto g = make_town(8, true);
    const auto ch = build_ch(g);
    const ShortcutIndex idx(ch);
    std::vector<double> people(g.node_count(), 0.0);
    people[3] = 1.0;
    people[20] = 2.0;
    people[63] = 5.0;
    const std::set<NodeID> populated = {3, 20, 63};

    SamplingConfig sc;
    sc.total_samples = 200;
    sc.node_weights = people;
    const auto pairs = stratified_sample(g, ch, sc);
    CHECK(pairs.size() > 50);
    for (auto [s, t] : pairs) {
        CHECK(populated.count(s));
        CHECK(populated.count(t));
    }

    CountyFragilityConfig cc;
    cc.boundary = everything();
    cc.od_sample_count = 4000;
    cc.betweenness_samples = 5;
    cc.skip_spectral = true;
    cc.node_weights = people;
    std::map<NodeID, double> origins;
    const auto result = county_fragility_index(g, ch, idx, cc);
    for (const auto& f : result.sampled_fragilities) {
        REQUIRE(populated.count(f.primary_path.front()));
        REQUIRE(populated.count(f.primary_path.back()));
        origins[f.primary_path.front()] += 1.0 / result.sampled_fragilities.size();
    }
    // P(origin = i | origin ≠ destination) with shares p = 1/8, 2/8, 5/8: p_i (1 - p_i) / 34/64.
    CHECK_THAT(origins[3], WithinAbs(7.0 / 34, 0.03));
    CHECK_THAT(origins[20], WithinAbs(12.0 / 34, 0.03));
    CHECK_THAT(origins[63], WithinAbs(15.0 / 34, 0.03));
}

TEST_CASE("node_weights: county keeps people on contracted nodes with a context", "[node_weights]") {
    const auto g = make_town(8, true);
    const auto ch = build_ch(g);
    const ShortcutIndex idx(ch);
    AnalysisContextConfig ac;
    ac.boundary = everything();
    const auto ctx = build_analysis_context(g, ch, idx, ac);
    REQUIRE(ctx.simplified);

    CountyFragilityConfig cc;
    cc.boundary = everything();
    cc.betweenness_samples = 5;
    cc.skip_spectral = true;
    cc.node_weights.assign(g.node_count(), 0.0);
    // Mid-road nodes 80 and 150 are contracted; each lies nearest one junction.
    cc.node_weights[80] = cc.node_weights[150] = 1.0;
    std::set<NodeID> expected;
    for (NodeID mid : {NodeID{80}, NodeID{150}}) {
        const auto t = g.outgoing_targets(mid);
        const auto w = g.outgoing_weights(mid);
        expected.insert(w[0] < w[1] ? t[0] : t[1]);
    }
    const auto result = county_fragility_index(g, ch, idx, cc, &ctx);
    REQUIRE(!result.sampled_fragilities.empty());
    for (const auto& f : result.sampled_fragilities)
        CHECK(std::set<NodeID>(f.primary_path.begin(), f.primary_path.end()) == expected);
}

TEST_CASE("node_weights: progressive elimination samples trips between people", "[node_weights]") {
    // A six-node chain; its middle road has the highest betweenness and goes first.
    std::vector<Coord> coords;
    std::vector<Edge> edges;
    for (NodeID v = 0; v < 6; ++v) coords.push_back({35.0, -83.0 + 0.001 * v});
    for (NodeID v = 0; v < 5; ++v) two_way(edges, v, v + 1, 1.0);
    const auto g = make_graph(coords, edges);
    const auto ch = build_ch(g);
    const ShortcutIndex idx(ch);
    ProgressiveFragilityConfig pc;
    pc.base_config.boundary = everything();
    pc.selection_strategy = SelectionStrategy::GREEDY_BETWEENNESS;
    pc.k_max = 1;
    CHECK(progressive_fragility(g, ch, idx, pc).curve[1].mean_composite > 0.1);
    // Everyone lives on nodes 0 and 1 and never uses the middle road.
    pc.base_config.node_weights = {1, 1, 0, 0, 0, 0};
    CHECK(progressive_fragility(g, ch, idx, pc).curve[1].mean_composite == 0.0);
    // One populated node cannot make a trip.
    pc.base_config.node_weights = {1, 0, 0, 0, 0, 0};
    CHECK_THROWS_AS(progressive_fragility(g, ch, idx, pc), std::invalid_argument);
}
