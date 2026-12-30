#include <catch2/catch_test_macros.hpp>
#include <catch2/matchers/catch_matchers_floating_point.hpp>
#include "gravel/core/array_graph.h"
#include "gravel/core/dijkstra.h"
#include "gravel/core/removal_distances.h"
#include <algorithm>
#include <map>
#include <random>
#include <set>
#include <stdexcept>
#include <utility>
#include <vector>

using namespace gravel;
using Catch::Matchers::WithinAbs;

namespace {

std::vector<NodeID> all_nodes(const ArrayGraph& g) {
    std::vector<NodeID> nodes(g.node_count());
    for (NodeID v = 0; v < g.node_count(); ++v) nodes[v] = v;
    return nodes;
}

/// The same graph without one group, searched from scratch.
std::vector<Weight> by_hand(const ArrayGraph& g, NodeID source,
                            const std::vector<uint32_t>& groups, uint32_t removed) {
    std::vector<Edge> left;
    for (NodeID u = 0; u < g.node_count(); ++u)
        for (uint32_t e = g.raw_offsets()[u]; e < g.raw_offsets()[u + 1]; ++e)
            if (groups[e] != removed) left.push_back({u, g.raw_targets()[e], g.raw_weights()[e]});
    return dijkstra(ArrayGraph(g.node_count(), std::move(left)), source).distances;
}

}  // namespace

TEST_CASE("Removal distances on a line with a loop", "[removal_distances]") {
    // 0 -1- 1 -1- 2 -1- 3, and 0 -5- 2. Both directions of a road share a group.
    const std::vector<Edge> roads = {{0, 1, 1}, {1, 2, 1}, {2, 3, 1}, {0, 2, 5}};
    std::vector<Edge> edges;
    for (const Edge& r : roads) {
        edges.push_back(r);
        edges.push_back({r.target, r.source, r.weight});
    }
    const ArrayGraph g(4, std::move(edges));
    std::vector<uint32_t> group;
    for (NodeID u = 0; u < 4; ++u)
        for (uint32_t e = g.raw_offsets()[u]; e < g.raw_offsets()[u + 1]; ++e) {
            const auto [a, b] = std::minmax(u, g.raw_targets()[e]);
            group.push_back(a == 0 ? (b == 1 ? 0u : 3u) : (a == 1 ? 1u : 2u));
        }

    const auto r = removal_distances(g, 0, group, {3, 1});
    // Group 3, the long way round, is on nobody's shortest path.
    REQUIRE(r.group == std::vector<uint32_t>{0, 0, 1, 2});
    REQUIRE(r.target == std::vector<uint32_t>{0, 1, 0, 0});
    REQUIRE_THAT(r.distance[0], WithinAbs(6, 1e-9));
    REQUIRE_THAT(r.distance[1], WithinAbs(6, 1e-9));
    REQUIRE_THAT(r.distance[2], WithinAbs(6, 1e-9));
    REQUIRE(r.distance[3] == INF_WEIGHT);
}

TEST_CASE("Removal distances match a fresh search on random graphs", "[removal_distances]") {
    std::mt19937 rng(7);
    size_t cut_off = 0, moved = 0;
    for (int trial = 0; trial < 60; ++trial) {
        const NodeID n = 2 + rng() % 40;
        std::vector<Edge> edges;
        // Whole-number weights give many ties; zero weights, one-way streets, parallel edges and
        // loops all occur.
        for (uint32_t i = 0; i < 2 * n; ++i) {
            const NodeID a = rng() % n, b = rng() % n;
            const Weight w = rng() % 6;
            edges.push_back({a, b, w});
            if (rng() % 4) edges.push_back({b, a, w});
        }
        const ArrayGraph g(n, std::move(edges));
        std::vector<uint32_t> group(g.edge_count());
        const uint32_t groups = 1 + rng() % 25;
        for (auto& k : group) k = rng() % 6 ? rng() % groups : NO_GROUP;

        const NodeID source = rng() % n;
        const auto before = dijkstra(g, source).distances;
        const auto r = removal_distances(g, source, group, all_nodes(g));
        std::map<std::pair<uint32_t, uint32_t>, Weight> changed;
        for (size_t i = 0; i < r.group.size(); ++i)
            REQUIRE(changed.emplace(std::pair{r.group[i], r.target[i]}, r.distance[i]).second);
        for (uint32_t k = 0; k < groups; ++k) {
            const auto expected = by_hand(g, source, group, k);
            for (NodeID v = 0; v < n; ++v) {
                const auto it = changed.find({k, v});
                const Weight now = it == changed.end() ? before[v] : it->second;
                REQUIRE(now == expected[v]);
                cut_off += now == INF_WEIGHT && before[v] != INF_WEIGHT;
                moved += now != INF_WEIGHT && now > before[v];
            }
        }
    }
    REQUIRE(cut_off > 100);
    REQUIRE(moved > 100);
}

TEST_CASE("Removal distances reject what does not fit the graph", "[removal_distances]") {
    const ArrayGraph g(2, std::vector<Edge>{{0, 1, 1.0}});
    REQUIRE_THROWS_AS(removal_distances(g, 0, {}, {1}), std::invalid_argument);
    REQUIRE_THROWS_AS(removal_distances(g, 2, {0}, {1}), std::invalid_argument);
    REQUIRE_THROWS_AS(removal_distances(g, 0, {0}, {2}), std::invalid_argument);
    REQUIRE(removal_distances(g, 0, {0}, {}).group.empty());
    REQUIRE(removal_distances(g, 1, {0}, {0}).group.empty());  // never reachable
}
