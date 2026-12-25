#include <catch2/catch_test_macros.hpp>

#include "gravel/analysis/scenario_fragility.h"
#include "gravel/ch/contraction.h"
#include "gravel/ch/shortcut_index.h"
#include "gravel/core/geo_math.h"

#include <cmath>
#include <random>
#include <stdexcept>
#include <utility>
#include <vector>

using namespace gravel;

namespace {

Polygon box(double lat0, double lon0, double lat1, double lon1) {
    Polygon p;
    p.vertices = {{lat0, lon0}, {lat0, lon1}, {lat1, lon1}, {lat1, lon0}};
    return p;
}

// Two-way roads between coordinate-bearing nodes; edges land in CSR order.
ArrayGraph road_graph(const std::vector<Coord>& coords,
                      const std::vector<std::pair<NodeID, NodeID>>& roads) {
    std::vector<std::vector<NodeID>> adj(coords.size());
    for (auto [u, v] : roads) {
        adj[u].push_back(v);
        adj[v].push_back(u);
    }
    std::vector<uint32_t> offsets{0};
    std::vector<NodeID> targets;
    for (const auto& a : adj) {
        targets.insert(targets.end(), a.begin(), a.end());
        offsets.push_back(static_cast<uint32_t>(targets.size()));
    }
    std::vector<Weight> weights(targets.size(), 1.0);
    return ArrayGraph(std::move(offsets), std::move(targets), std::move(weights), coords);
}

}  // namespace

TEST_CASE("segments_intersect: crossing, touching, collinear, apart", "[hazard][geo]") {
    // Coord is {lat, lon}.
    CHECK(segments_intersect({0, 0}, {2, 2}, {0, 2}, {2, 0}));        // proper crossing
    CHECK(segments_intersect({0, 0}, {0, 2}, {0, 1}, {1, 1}));        // T-junction
    CHECK(segments_intersect({0, 0}, {1, 1}, {1, 1}, {2, 0}));        // shared endpoint
    CHECK(segments_intersect({0, 0}, {0, 2}, {0, 1}, {0, 3}));        // collinear overlap
    CHECK_FALSE(segments_intersect({0, 0}, {0, 1}, {0, 2}, {0, 3}));  // collinear, apart
    CHECK_FALSE(segments_intersect({0, 0}, {0, 2}, {1, 0}, {1, 2}));  // parallel
    CHECK_FALSE(segments_intersect({0, 0}, {1, 1}, {0, 2}, {2, 1}));  // lines meet, segments don't
    CHECK(segments_intersect({0, 1}, {0, 1}, {0, 0}, {0, 2}));        // a point on a segment
}

TEST_CASE("HazardRule: INTERSECTS catches a road that crosses with no node inside", "[hazard]") {
    // 0 --- 1 crosses the strip; 2 --- 3 is inside it; 4 --- 5 is clear of it; 0 -- 2 enters it.
    const auto g = road_graph({{0, 0}, {0, 10}, {1, 5}, {2, 5}, {0, 6}, {0, 10}},
                              {{0, 1}, {2, 3}, {4, 5}, {0, 2}});
    const Polygon strip = box(-5, 4.9, 5, 5.1);

    using Edges = std::vector<std::pair<NodeID, NodeID>>;
    CHECK(edges_in_polygon(g, strip, HazardRule::BOTH_ENDPOINTS) == Edges{{2, 3}, {3, 2}});
    CHECK(edges_in_polygon(g, strip) ==
          Edges{{0, 1}, {0, 2}, {1, 0}, {2, 3}, {2, 0}, {3, 2}});

    // CSR order: 0->1 0->2 | 1->0 | 2->3 2->0 | 3->2 | 4->5 | 5->4
    using V = std::vector<double>;
    CHECK(hazard_edge_probabilities(g, {{strip, 0.8}}, 0.1, HazardRule::BOTH_ENDPOINTS) ==
          V{0.1, 0.1, 0.1, 0.8, 0.1, 0.8, 0.1, 0.1});
    CHECK(hazard_edge_probabilities(g, {{strip, 0.8}}, 0.1) ==
          V{0.8, 0.8, 0.8, 0.8, 0.8, 0.8, 0.1, 0.1});
    // Overlapping zones: the maximum wins whatever the order.
    CHECK(hazard_edge_probabilities(g, {{strip, 0.8}, {box(-1, -1, 3, 11), 0.5}}, 0.0,
                                    HazardRule::INTERSECTS) ==
          V{0.8, 0.8, 0.8, 0.8, 0.8, 0.8, 0.5, 0.5});
}

TEST_CASE("HazardRule: INTERSECTS follows the stored road shape", "[hazard]") {
    const auto g = road_graph({{0, 0}, {0, 10}}, {{0, 1}});
    // The real road bows north to lat 3 instead of following the straight line at lat 0.
    EdgeGeometry geom;
    geom.offsets = {0, 4, 8};
    geom.points = {{0, 0}, {3, 1}, {3, 9}, {0, 10}, {0, 10}, {3, 9}, {3, 1}, {0, 0}};

    const Polygon on_chord = box(-0.5, 4, 0.5, 6), on_road = box(2.5, 4, 3.5, 6);
    const auto hit = [&](const Polygon& p, const EdgeGeometry* shape) {
        return edges_in_polygon(g, p, HazardRule::INTERSECTS, shape).size();
    };
    CHECK(hit(on_chord, nullptr) == 2);
    CHECK(hit(on_road, nullptr) == 0);
    CHECK(hit(on_chord, &geom) == 0);
    CHECK(hit(on_road, &geom) == 2);
    const EdgeGeometry empty;  // "no geometry stored" means straight segments
    CHECK(hit(on_chord, &empty) == 2);

    EdgeGeometry wrong;
    wrong.offsets = {0, 2};
    wrong.points = {{0, 0}, {0, 10}};
    CHECK_THROWS_AS(edges_in_polygon(g, on_road, HazardRule::INTERSECTS, &wrong),
                    std::invalid_argument);
    CHECK_THROWS_AS(
        hazard_edge_probabilities(g, {{on_road, 1.0}}, 0.0, HazardRule::INTERSECTS, &wrong),
        std::invalid_argument);
}

TEST_CASE("HazardRule: edge cases flag nothing or touch exactly", "[hazard]") {
    const auto g = road_graph({{0, 0}, {0, 10}}, {{0, 1}});
    const auto count = [&](const std::vector<Coord>& ring) {
        Polygon p;
        p.vertices = ring;
        return edges_in_polygon(g, p, HazardRule::INTERSECTS).size();
    };
    CHECK(count({}) == 0);
    CHECK(count({{-1, 4}, {1, 6}}) == 0);                         // not a polygon
    CHECK(count({{0, 4}, {1, 5}, {0, 6}}) == 2);                  // shares a side with the road
    CHECK(count({{0, 5}, {1, 4}, {1, 6}}) == 2);                  // touches at one vertex
    CHECK(count({{0.001, 5}, {1, 4}, {1, 6}}) == 0);              // just misses
    CHECK(count({{-1, 4}, {1, 4}, {1, 6}, {-1, 6}, {-1, 4}}) == 2);  // closed ring

    const ArrayGraph no_coords(2, {{0, 1, 1.0}, {1, 0, 1.0}});
    CHECK(edges_in_polygon(no_coords, box(-1, -1, 1, 11), HazardRule::INTERSECTS).empty());
}

TEST_CASE("HazardRule: INTERSECTS matches a brute-force check", "[hazard]") {
    std::mt19937_64 rng(3);
    std::uniform_real_distribution<double> unit(0.0, 1.0);
    std::vector<Coord> coords(300);
    for (auto& c : coords) c = {unit(rng), unit(rng)};
    std::vector<std::pair<NodeID, NodeID>> roads;
    for (NodeID u = 0; u < 300; ++u)
        for (int k = 0; k < 3; ++k) roads.push_back({u, static_cast<NodeID>(rng() % 300)});
    const auto g = road_graph(coords, roads);

    for (int trial = 0; trial < 60; ++trial) {
        // Star-shaped, concave, up to 500 sides, sometimes partly outside the map.
        Polygon p;
        const Coord c{unit(rng), unit(rng)};
        const int sides = 3 + static_cast<int>(rng() % 500);
        for (int i = 0; i < sides; ++i) {
            const double a = 2 * 3.141592653589793 * i / sides, r = 0.02 + 0.2 * unit(rng);
            p.vertices.push_back({c.lat + r * std::sin(a), c.lon + r * std::cos(a)});
        }
        std::vector<double> expected;
        for (NodeID u = 0; u < g.node_count(); ++u) {
            for (NodeID v : g.outgoing_targets(u)) {
                bool in = point_in_polygon(coords[u], p.vertices) ||
                          point_in_polygon(coords[v], p.vertices);
                for (int i = 0; i < sides && !in; ++i)
                    in = segments_intersect(coords[u], coords[v], p.vertices[i],
                                            p.vertices[(i + 1) % sides]);
                expected.push_back(in ? 1.0 : 0.0);
            }
        }
        REQUIRE(hazard_edge_probabilities(g, {{p, 1.0}}, 0.0, HazardRule::INTERSECTS) == expected);
    }
}

TEST_CASE("Scenario fragility: hazard_rule and edge_geometry reach the footprint", "[hazard]") {
    // A 5x5 lattice cut by a strip that runs between two columns of nodes.
    std::vector<Coord> coords;
    std::vector<std::pair<NodeID, NodeID>> roads;
    for (NodeID r = 0; r < 5; ++r)
        for (NodeID c = 0; c < 5; ++c) {
            coords.push_back({r * 0.01, c * 0.01});
            if (c + 1 < 5) roads.push_back({r * 5 + c, r * 5 + c + 1});
            if (r + 1 < 5) roads.push_back({r * 5 + c, (r + 1) * 5 + c});
        }
    const auto g = road_graph(coords, roads);
    const auto ch = build_ch(g);
    const ShortcutIndex idx(ch);

    ScenarioConfig cfg;
    cfg.baseline.boundary = box(-0.01, -0.01, 0.05, 0.05);
    cfg.baseline.od_sample_count = 10;
    cfg.hazard_footprint = box(-1, 0.014, 1, 0.016);
    cfg.hazard_rule = HazardRule::BOTH_ENDPOINTS;
    CHECK(scenario_fragility(g, ch, idx, cfg).edges_blocked == 0);  // no road ends in the cut

    cfg.hazard_rule = ScenarioConfig{}.hazard_rule;  // the default, INTERSECTS
    CHECK(scenario_fragility(g, ch, idx, cfg).edges_blocked == 10);  // 5 roads, both directions

    cfg.edge_geometry.offsets = {0};  // empty geometry = straight segments
    CHECK(scenario_fragility(g, ch, idx, cfg).edges_blocked == 10);
    cfg.edge_geometry.offsets = {0, 2};
    cfg.edge_geometry.points = {{0, 0}, {0, 1}};
    CHECK_THROWS_AS(scenario_fragility(g, ch, idx, cfg), std::invalid_argument);
}
