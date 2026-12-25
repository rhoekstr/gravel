#include "worst_detour.h"
#include "gravel/core/incremental_sssp.h"
#include <algorithm>
#include <functional>
#include <queue>

namespace gravel::internal {

namespace {

constexpr uint32_t NO_EDGE = UINT32_MAX;

// The graph as outgoing and incoming adjacency over shared edge indices, plus the shut edges.
struct Roads {
    const std::vector<uint32_t>& out_offsets;
    const std::vector<NodeID>& heads;
    const std::vector<Weight>& weights;
    std::vector<NodeID> tails;        // per edge
    std::vector<uint32_t> in_offsets;
    std::vector<uint32_t> in_edges;   // edge indices grouped by head
    std::vector<char> shut;           // per edge
    bool any_shut = false;

    Roads(const ArrayGraph& g, const std::unordered_set<uint64_t>& closed)
        : out_offsets(g.raw_offsets()), heads(g.raw_targets()), weights(g.raw_weights()),
          tails(heads.size()), in_offsets(g.node_count() + 1, 0), in_edges(heads.size()),
          shut(heads.size(), 0) {
        for (NodeID u = 0; u < g.node_count(); ++u) {
            for (uint32_t e = out_offsets[u]; e < out_offsets[u + 1]; ++e) {
                tails[e] = u;
                ++in_offsets[heads[e] + 1];
                if (!closed.empty() && closed.count(IncrementalSSSP::edge_key(u, heads[e]))) {
                    shut[e] = 1;
                    any_shut = true;
                }
            }
        }
        for (std::size_t v = 1; v < in_offsets.size(); ++v) in_offsets[v] += in_offsets[v - 1];
        auto next = in_offsets;
        for (uint32_t e = 0; e < heads.size(); ++e) in_edges[next[heads[e]]++] = e;
    }
};

// Search state for one thread. Labels are reset through the list of touched nodes, so a search that
// stays local costs nothing for the rest of the network.
class Router {
public:
    explicit Router(const Roads& roads)
        : roads_(roads), dist_(roads.in_offsets.size() - 1, INF_WEIGHT),
          to_target_(dist_.size(), INF_WEIGHT), via_(dist_.size(), NO_EDGE),
          position_(dist_.size(), NO_EDGE), seen_(dist_.size(), 0),
          on_detour_(roads.heads.size(), 0) {}

    WorstDetour solve(NodeID s, NodeID t) {
        WorstDetour result;
        result.intact = route(s, t, NO_EDGE, /*avoid_shut=*/false, /*guided=*/false);
        if (result.intact >= INF_WEIGHT) return result;

        // Dead ends belong to the full network: one that `closed` creates is damage, not access.
        path_ = route_edges(s, t);
        const auto cuts = find_cuts(s, /*avoid_shut=*/false);
        const auto way_around = [](char cut) { return !cut; };
        const auto head = static_cast<std::size_t>(
            std::find_if(cuts.begin(), cuts.end(), way_around) - cuts.begin());
        const auto tail = static_cast<std::size_t>(
            std::find_if(cuts.rbegin(), cuts.rend(), way_around) - cuts.rbegin());
        result.dead_end = head > 0 || tail > 0;

        Weight current = result.intact;
        if (roads_.any_shut) {
            current = route(s, t, NO_EDGE, /*avoid_shut=*/true, false);
            if (current >= INF_WEIGHT) return result;
            path_ = route_edges(s, t);
        }
        if (head == cuts.size()) return name(result, 0);

        // Every route shares the dead-end stretches, so they are the same edges on this one.
        const std::size_t first = head, last = path_.size() - tail;
        if (roads_.any_shut) {
            const auto now = find_cuts(s, true);
            for (std::size_t i = first; i < last; ++i)
                if (now[i]) return name(result, i);
        } else {
            for (std::size_t i = first; i < last; ++i)
                if (cuts[i]) return name(result, i);
        }
        std::size_t worst = first;
        result.detour = longest_detour(s, t, current, first, last, worst);
        return name(result, worst);
    }

private:
    using Item = std::pair<Weight, NodeID>;
    const Roads& roads_;
    std::vector<Weight> dist_, to_target_;
    std::vector<uint32_t> via_;       // edge by which a node was reached
    std::vector<uint32_t> position_;  // index of a node on the route
    std::vector<char> seen_;
    std::vector<char> on_detour_;     // per edge
    std::vector<NodeID> touched_, target_touched_;
    std::vector<Item> heap_;
    std::vector<uint32_t> path_;      // edges of the route, in order

    void push(Weight key, NodeID v) {
        heap_.emplace_back(key, v);
        std::push_heap(heap_.begin(), heap_.end(), std::greater<>{});
    }
    Item pop() {
        std::pop_heap(heap_.begin(), heap_.end(), std::greater<>{});
        const Item top = heap_.back();
        heap_.pop_back();
        return top;
    }

    // Shortest s-t distance without edge `avoid`. Guided searches steer by to_target_, which never
    // overestimates what is left, and so skip everything that is not on the way.
    Weight route(NodeID s, NodeID t, uint32_t avoid, bool avoid_shut, bool guided) {
        for (NodeID v : touched_) {
            dist_[v] = INF_WEIGHT;
            via_[v] = NO_EDGE;
        }
        touched_.assign(1, s);
        heap_.clear();
        dist_[s] = 0.0;
        push(guided ? to_target_[s] : 0.0, s);
        while (!heap_.empty()) {
            const auto [key, u] = pop();
            if (u == t) return dist_[t];
            const Weight du = dist_[u];
            if (key > (guided ? du + to_target_[u] : du)) continue;  // superseded
            for (uint32_t e = roads_.out_offsets[u]; e < roads_.out_offsets[u + 1]; ++e) {
                if (e == avoid || (avoid_shut && roads_.shut[e])) continue;
                const NodeID v = roads_.heads[e];
                const Weight dv = du + roads_.weights[e];
                if (dv >= dist_[v] || (guided && to_target_[v] >= INF_WEIGHT)) continue;
                if (dist_[v] >= INF_WEIGHT) touched_.push_back(v);
                dist_[v] = dv;
                via_[v] = e;
                push(guided ? dv + to_target_[v] : dv, v);
            }
        }
        return INF_WEIGHT;
    }

    std::vector<uint32_t> route_edges(NodeID s, NodeID t) const {
        std::vector<uint32_t> edges;
        for (NodeID v = t; v != s; v = roads_.tails[via_[v]]) edges.push_back(via_[v]);
        std::reverse(edges.begin(), edges.end());
        return edges;
    }

    WorstDetour name(WorstDetour result, std::size_t i) const {
        result.source = roads_.tails[path_[i]];
        result.target = roads_.heads[path_[i]];
        return result;
    }

    // For each route edge, whether it has no way around. Walk along the route, spreading out over every
    // other road: if nothing further along has been reached by the time an edge must be crossed, that
    // edge is the only way on. Linear in the roads visited.
    std::vector<char> find_cuts(NodeID s, bool avoid_shut) {
        std::vector<char> cuts(path_.size(), 0);
        position_[s] = 0;
        for (std::size_t i = 0; i < path_.size(); ++i)
            position_[roads_.heads[path_[i]]] = static_cast<uint32_t>(i + 1);
        std::vector<NodeID> visited, stack;
        std::size_t furthest = 0;
        for (std::size_t i = 0; i < path_.size(); ++i) {
            stack.push_back(roads_.tails[path_[i]]);
            while (!stack.empty()) {
                const NodeID u = stack.back();
                stack.pop_back();
                for (uint32_t e = roads_.out_offsets[u]; e < roads_.out_offsets[u + 1]; ++e) {
                    if ((avoid_shut && roads_.shut[e]) || !(roads_.weights[e] < INF_WEIGHT)) continue;
                    if (position_[u] < path_.size() && path_[position_[u]] == e) continue;
                    const NodeID v = roads_.heads[e];
                    if (position_[v] != NO_EDGE) {
                        // A node on the route is spread from when the walk gets there.
                        furthest = std::max<std::size_t>(furthest, position_[v]);
                    } else if (!seen_[v]) {
                        seen_[v] = 1;
                        visited.push_back(v);
                        stack.push_back(v);
                    }
                }
            }
            if (furthest <= i) cuts[i] = 1;
        }
        for (NodeID v : visited) seen_[v] = 0;
        position_[s] = NO_EDGE;
        for (uint32_t e : path_) position_[roads_.heads[e]] = NO_EDGE;
        return cuts;
    }

    // The longest detour over closures of route edges [first, last), given that every one leaves a way
    // around. A detour also bounds the damage of every other closure it avoids, so most closures never
    // need a search of their own.
    Weight longest_detour(NodeID s, NodeID t, Weight current, std::size_t first, std::size_t last,
                          std::size_t& worst) {
        distances_to(t);
        std::vector<Weight> bound(last, INF_WEIGHT);
        Weight longest = current;
        for (std::size_t i = first; i < last; ++i) {
            if (bound[i] <= longest) continue;
            const Weight detour = route(s, t, path_[i], true, true);
            if (detour > longest) {
                longest = detour;
                worst = i;
            }
            if (detour >= INF_WEIGHT) break;  // unreachable: such edges are cuts
            const auto edges = route_edges(s, t);
            for (uint32_t e : edges) on_detour_[e] = 1;
            for (std::size_t j = i + 1; j < last; ++j)
                if (!on_detour_[path_[j]]) bound[j] = std::min(bound[j], detour);
            for (uint32_t e : edges) on_detour_[e] = 0;
        }
        return longest;
    }

    // Fill to_target_ with the distance from every node to t over the open roads.
    void distances_to(NodeID t) {
        for (NodeID v : target_touched_) to_target_[v] = INF_WEIGHT;
        target_touched_.assign(1, t);
        heap_.clear();
        to_target_[t] = 0.0;
        push(0.0, t);
        while (!heap_.empty()) {
            const auto [key, v] = pop();
            if (key > to_target_[v]) continue;
            for (uint32_t k = roads_.in_offsets[v]; k < roads_.in_offsets[v + 1]; ++k) {
                const uint32_t e = roads_.in_edges[k];
                const NodeID u = roads_.tails[e];
                const Weight du = key + roads_.weights[e];
                if (roads_.shut[e] || du >= to_target_[u]) continue;
                if (to_target_[u] >= INF_WEIGHT) target_touched_.push_back(u);
                to_target_[u] = du;
                push(du, u);
            }
        }
    }
};

}  // namespace

std::vector<WorstDetour> worst_detours(const ArrayGraph& graph,
                                       const std::unordered_set<uint64_t>& closed,
                                       const std::vector<std::pair<NodeID, NodeID>>& od_pairs) {
    std::vector<WorstDetour> results(od_pairs.size());
    const Roads roads(graph, closed);
    // Signed loop index for MSVC OpenMP 2.0 compatibility.
    const auto n = static_cast<int64_t>(od_pairs.size());
    #pragma omp parallel if(n > 4)
    {
        Router router(roads);
        #pragma omp for schedule(dynamic)
        for (int64_t i = 0; i < n; ++i) {
            const auto [s, t] = od_pairs[static_cast<std::size_t>(i)];
            results[static_cast<std::size_t>(i)] = router.solve(s, t);
        }
    }
    return results;
}

}  // namespace gravel::internal
