#include <catch2/catch_test_macros.hpp>

#include "gravel/analysis/scenario_fragility.h"
#include "gravel/ch/contraction.h"
#include "gravel/ch/shortcut_index.h"
#include "gravel/core/edge_geometry.h"
#include "gravel/core/geo_math.h"
#include "gravel/simplify/simplify.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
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

TEST_CASE("Hazard probabilities: many zones match testing one zone at a time", "[hazard]") {
    std::mt19937_64 rng(11);
    std::uniform_real_distribution<double> unit(0.0, 1.0);
    // Mostly short roads in clusters, a few that cross the whole map, and one node far away.
    std::vector<Coord> coords(3000);
    for (std::size_t i = 0; i < coords.size(); ++i) {
        coords[i] = i % 10 ? Coord{coords[i - 1].lat + 0.004 * (unit(rng) - 0.5),
                                   coords[i - 1].lon + 0.004 * (unit(rng) - 0.5)}
                           : Coord{unit(rng), unit(rng)};
    }
    coords.back() = {40.0, -70.0};
    std::vector<std::pair<NodeID, NodeID>> roads;
    for (NodeID u = 0; u + 1 < 3000; ++u)
        if (u % 10 != 9 || u % 300 == 9) roads.push_back({u, u + 1});
    roads.push_back({5, 2999});
    const auto g = road_graph(coords, roads);

    std::vector<std::pair<Polygon, double>> zones;
    for (int i = 0; i < 150; ++i) {
        const Coord c = coords[rng() % 2999];
        const double r = i % 25 ? 0.002 + 0.03 * unit(rng) : 0.8;  // some cover most of the map
        Polygon p;
        for (int k = 0; k < 12; ++k) {
            const double a = 2 * 3.141592653589793 * k / 12, q = r * (0.3 + 0.7 * unit(rng));
            p.vertices.push_back({c.lat + q * std::sin(a), c.lon + q * std::cos(a)});
        }
        zones.push_back({p, unit(rng)});
    }
    zones.push_back({Polygon{}, 1.0});                 // empty
    zones.push_back({box(-9.0, -9.0, -8.0, -8.0), 1.0});  // off the map

    for (const HazardRule rule : {HazardRule::INTERSECTS, HazardRule::BOTH_ENDPOINTS}) {
        std::vector<double> expected(g.edge_count(), 0.05);
        for (const auto& [polygon, prob] : zones) {
            const auto hit = edges_in_polygon(g, polygon, rule);
            std::size_t next = 0, e = 0;  // both lists are in CSR order
            for (NodeID u = 0; u < g.node_count(); ++u) {
                for (NodeID v : g.outgoing_targets(u)) {
                    if (next < hit.size() && hit[next] == std::pair{u, v}) {
                        expected[e] = std::max(expected[e], prob);
                        ++next;
                    }
                    ++e;
                }
            }
            REQUIRE(next == hit.size());
        }
        CHECK(hazard_edge_probabilities(g, zones, 0.05, rule) == expected);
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

    cfg.elevated.assign(g.edge_count(), 1);  // every road is a bridge
    CHECK(scenario_fragility(g, ch, idx, cfg).edges_blocked == 0);
    cfg.elevated.clear();

    cfg.edge_geometry.offsets = {0};  // empty geometry = straight segments
    CHECK(scenario_fragility(g, ch, idx, cfg).edges_blocked == 10);
    cfg.edge_geometry.offsets = {0, 2};
    cfg.edge_geometry.points = {{0, 0}, {0, 1}};
    CHECK_THROWS_AS(scenario_fragility(g, ch, idx, cfg), std::invalid_argument);
}

TEST_CASE("Elevated roads: a flagged edge is never in the zone", "[hazard][elevated]") {
    // Both roads cross the strip; the second is a bridge. CSR order: 0->1 | 1->0 | 2->3 | 3->2
    const auto g = road_graph({{0, 0}, {0, 10}, {1, 0}, {1, 10}}, {{0, 1}, {2, 3}});
    const std::vector<uint8_t> bridge{0, 0, 1, 1};
    const Polygon strip = box(-5, 4.9, 5, 5.1), all = box(-5, -5, 5, 15);
    using Edges = std::vector<std::pair<NodeID, NodeID>>;
    using V = std::vector<double>;
    for (const auto& [zone, rule] : {std::pair{strip, HazardRule::INTERSECTS},
                                     std::pair{all, HazardRule::BOTH_ENDPOINTS}}) {
        CHECK(edges_in_polygon(g, zone, rule).size() == 4);
        CHECK(edges_in_polygon(g, zone, rule, nullptr, bridge) == Edges{{0, 1}, {1, 0}});
        CHECK(hazard_edge_probabilities(g, {{zone, 0.8}}, 0.1, rule, nullptr, bridge) ==
              V{0.8, 0.8, 0.1, 0.1});
    }
    const std::vector<uint8_t> wrong{1, 0, 1};
    CHECK_THROWS_AS(edges_in_polygon(g, strip, HazardRule::INTERSECTS, nullptr, wrong),
                    std::invalid_argument);
    CHECK_THROWS_AS(
        hazard_edge_probabilities(g, {{strip, 1.0}}, 0.0, HazardRule::BOTH_ENDPOINTS, nullptr, wrong),
        std::invalid_argument);
}

TEST_CASE("Elevated roads: only the bridge part of a merged edge stays open", "[hazard][elevated]") {
    // 0 -- 1 == 2 -- 3 -- 4 along lat 0, where 1 == 2 is a bridge. Spurs at 0 and 4 make them
    // junctions, and 0 -- 5 is dropped by the filter so the flags have to be remapped.
    const std::vector<Coord> coords{{0, 0}, {0, 1}, {0, 2}, {0, 3}, {0, 4}, {9, 0},
                                    {1, 0}, {-1, 0}, {1, 4}, {-1, 4}};
    const auto g = road_graph(coords, {{0, 5}, {0, 1}, {1, 2}, {2, 3}, {3, 4},
                                       {0, 6}, {0, 7}, {4, 8}, {4, 9}});
    std::vector<uint8_t> bridge;
    std::vector<bool> keep;
    for (NodeID u = 0; u < g.node_count(); ++u)
        for (NodeID v : g.outgoing_targets(u)) {
            bridge.push_back((u == 1 && v == 2) || (u == 2 && v == 1));
            keep.push_back(u != 5 && v != 5);
        }

    SimplificationConfig cfg;
    cfg.estimate_degradation = false;
    cfg.preserve_bridges = false;  // graph-theory bridges: let the chain collapse
    cfg.edge_filter = [&](uint32_t e) { return static_cast<bool>(keep[e]); };
    cfg.elevated_edges = bridge;
    const auto s = simplify_graph(g, nullptr, nullptr, cfg);
    const EdgeGeometry& geom = s.edge_geometry;
    REQUIRE(s.graph->edge_count() == 10);
    REQUIRE(geom.elevated.size() == geom.points.size());

    const auto hits = [&](const Polygon& p, HazardRule rule = HazardRule::INTERSECTS) {
        return edges_in_polygon(*s.graph, p, rule, &geom, geom.elevated).size();
    };
    CHECK(edges_in_polygon(*s.graph, box(-0.5, 1.4, 0.5, 1.6), HazardRule::INTERSECTS, &geom)
              .size() == 2);
    CHECK(hits(box(-0.5, 1.4, 0.5, 1.6)) == 0);  // under the bridge
    CHECK(hits(box(-0.5, 0.4, 0.5, 0.6)) == 2);  // road before it, both directions
    CHECK(hits(box(-0.5, 2.4, 0.5, 2.6)) == 2);  // road after it: flags reverse with the edge
    CHECK(hits(box(-0.5, 1.4, 0.5, 2.6)) == 2);  // a zone that covers both
    CHECK(hits(box(-0.5, 0.9, 0.5, 1.1)) == 2);  // the approach where the bridge starts
    CHECK(hits(box(-0.5, -0.5, 0.5, 4.5), HazardRule::BOTH_ENDPOINTS) == 2);  // not all elevated

    // Thinning the shape for drawing keeps the points where the bridge starts and ends.
    const auto thin = simplify_edge_geometry(geom, 1.0);
    CHECK(thin.points.size() < geom.points.size());
    REQUIRE(thin.elevated.size() == thin.points.size());
    CHECK(edges_in_polygon(*s.graph, box(-0.5, 1.4, 0.5, 1.6), HazardRule::INTERSECTS, &thin,
                           thin.elevated).empty());
    CHECK(edges_in_polygon(*s.graph, box(-0.5, 2.4, 0.5, 2.6), HazardRule::INTERSECTS, &thin,
                           thin.elevated).size() == 2);

    // Settings that cannot carry the flags are refused instead of dropping them.
    const auto refuses = [&](auto change) {
        SimplificationConfig bad = cfg;
        change(bad);
        CHECK_THROWS_AS(simplify_graph(g, nullptr, nullptr, bad), std::invalid_argument);
    };
    refuses([](auto& c) { c.elevated_edges.pop_back(); });
    refuses([](auto& c) { c.emit_geometry = false; });
    refuses([](auto& c) { c.contract_degree2 = false; });
    const auto ch = build_ch(g);
    SimplificationConfig pruned = cfg;
    pruned.ch_level_keep_fraction = 0.5;
    CHECK_THROWS_AS(simplify_graph(g, &ch, nullptr, pruned), std::invalid_argument);
}
