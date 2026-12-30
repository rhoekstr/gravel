#include "gravel/core/removal_distances.h"
#include "gravel/core/four_heap.h"
#include <algorithm>
#include <functional>
#include <numeric>
#include <queue>
#include <span>
#include <stdexcept>
#include <utility>

namespace gravel {
namespace {

constexpr uint32_t NONE = UINT32_MAX;

/// Offsets into a list grouped by ``key[i]``, and the grouped list of indices ``i``.
/// Entries whose key is NONE are left out. Indices keep their order within a group.
struct Grouped {
    std::vector<uint32_t> offsets;
    std::vector<uint32_t> items;
};

Grouped group_by(const std::vector<uint32_t>& key, size_t groups) {
    Grouped g;
    g.offsets.assign(groups + 1, 0);
    for (uint32_t k : key)
        if (k != NONE) ++g.offsets[k + 1];
    std::partial_sum(g.offsets.begin(), g.offsets.end(), g.offsets.begin());
    g.items.resize(g.offsets.back());
    auto next = g.offsets;
    for (uint32_t i = 0; i < key.size(); ++i)
        if (key[i] != NONE) g.items[next[key[i]]++] = i;
    return g;
}

/// What one thread needs. ``fresh`` and ``cut`` are per node, and reset after each group.
struct Workspace {
    using Entry = std::pair<Weight, NodeID>;
    std::vector<Weight> fresh;
    std::vector<uint8_t> cut;
    std::vector<std::pair<uint32_t, Weight>> changes;  // (target, distance)
    std::priority_queue<Entry, std::vector<Entry>, std::greater<Entry>> queue;

    explicit Workspace(NodeID n) : fresh(n, INF_WEIGHT), cut(n, 0) {}
};

}  // namespace

RemovalDistances removal_distances(const ArrayGraph& graph, NodeID source,
                                   const std::vector<uint32_t>& edge_group,
                                   const std::vector<NodeID>& targets) {
    const NodeID n = graph.node_count();
    const auto& offsets = graph.raw_offsets();
    const auto& heads = graph.raw_targets();
    const auto& weights = graph.raw_weights();
    if (edge_group.size() != heads.size())
        throw std::invalid_argument("edge_group must have one value per edge");
    if (source >= n) throw std::invalid_argument("source is not a node of the graph");
    for (NodeID t : targets)
        if (t >= n) throw std::invalid_argument("a target is not a node of the graph");

    // Shortest-path tree, remembering the edge into each node so parallel edges stay apart.
    std::vector<Weight> dist(n, INF_WEIGHT);
    std::vector<uint32_t> parent(n, NONE), parent_edge(n, NONE);
    FourHeap heap;
    heap.reserve(n);
    dist[source] = 0.0;
    heap.push(source, 0.0);
    while (!heap.empty()) {
        auto [u, d] = heap.pop();
        if (d > dist[u]) continue;
        for (uint32_t e = offsets[u]; e < offsets[u + 1]; ++e) {
            const NodeID v = heads[e];
            if (d + weights[e] < dist[v]) {
                dist[v] = d + weights[e];
                parent[v] = u;
                parent_edge[v] = e;
                heap.push(v, dist[v]);
            }
        }
    }

    // Number the tree so that everything beyond a node is one range: order[enter[v] .. leave[v]).
    const Grouped children = group_by(parent, n);
    std::vector<uint32_t> enter(n, NONE), leave(n, 0), order;
    order.reserve(n);
    std::vector<std::pair<uint32_t, uint32_t>> stack{{source, children.offsets[source]}};
    enter[source] = 0;
    order.push_back(source);
    while (!stack.empty()) {
        auto& [v, next] = stack.back();
        if (next < children.offsets[v + 1]) {
            const uint32_t child = children.items[next++];
            enter[child] = static_cast<uint32_t>(order.size());
            order.push_back(child);
            stack.emplace_back(child, children.offsets[child]);
        } else {
            leave[v] = static_cast<uint32_t>(order.size());
            stack.pop_back();
        }
    }

    // Only groups on the way to some target matter. Collect the tree edges of each, by the node
    // they lead to.
    std::vector<uint32_t> wanted;
    std::vector<uint8_t> seen(n, 0);
    for (NodeID t : targets) {
        if (dist[t] == INF_WEIGHT) continue;
        for (uint32_t v = t; v != source && !seen[v]; v = parent[v]) {
            seen[v] = 1;
            if (edge_group[parent_edge[v]] != NO_GROUP) wanted.push_back(edge_group[parent_edge[v]]);
        }
    }
    std::sort(wanted.begin(), wanted.end());
    wanted.erase(std::unique(wanted.begin(), wanted.end()), wanted.end());
    auto slot_of = [&](uint32_t group) {
        const auto it = std::lower_bound(wanted.begin(), wanted.end(), group);
        return it != wanted.end() && *it == group ? static_cast<uint32_t>(it - wanted.begin()) : NONE;
    };
    std::vector<uint32_t> slot(n, NONE);
    for (NodeID v = 0; v < n; ++v)
        if (parent_edge[v] != NONE && edge_group[parent_edge[v]] != NO_GROUP)
            slot[v] = slot_of(edge_group[parent_edge[v]]);
    const Grouped entries = group_by(slot, wanted.size());

    // Incoming edges, and targets in tree order.
    const Grouped incoming = group_by(heads, n);
    std::vector<uint32_t> tail(heads.size());
    for (NodeID u = 0; u < n; ++u)
        std::fill(tail.begin() + offsets[u], tail.begin() + offsets[u + 1], u);
    std::vector<std::pair<uint32_t, uint32_t>> places;  // (position in the tree, target index)
    for (uint32_t i = 0; i < targets.size(); ++i)
        if (dist[targets[i]] != INF_WEIGHT) places.emplace_back(enter[targets[i]], i);
    std::sort(places.begin(), places.end());

    // Everything beyond each group's removed edges. Tree ranges either nest or are disjoint, so keep
    // the outer ones. Counting the targets in them first lets every group write to its own part of
    // the result.
    using Range = std::pair<uint32_t, uint32_t>;
    std::vector<Range> ranges;
    std::vector<size_t> range_start{0}, result_start{0};
    const auto first_place = [&](uint32_t position) {
        return std::lower_bound(places.begin(), places.end(), Range{position, 0}) - places.begin();
    };
    for (size_t s = 0; s < wanted.size(); ++s) {
        const size_t begin = ranges.size();
        for (uint32_t i = entries.offsets[s]; i < entries.offsets[s + 1]; ++i)
            ranges.emplace_back(enter[entries.items[i]], leave[entries.items[i]]);
        std::sort(ranges.begin() + begin, ranges.end());
        size_t kept = begin, affected = 0;
        for (size_t i = begin; i < ranges.size(); ++i) {
            if (kept > begin && ranges[i].first < ranges[kept - 1].second) continue;
            ranges[kept++] = ranges[i];
            affected += first_place(ranges[i].second) - first_place(ranges[i].first);
        }
        ranges.resize(kept);
        range_start.push_back(kept);
        result_start.push_back(result_start.back() + affected);
    }
    RemovalDistances result;
    result.group.resize(result_start.back());
    result.target.resize(result_start.back());
    result.distance.resize(result_start.back());
    const auto count = static_cast<int64_t>(wanted.size());

    // One group, start to finish. Kept out of the parallel region, where MSVC's OpenMP 2.0 may share
    // variables that a loop or a structured binding declares.
    const auto remove_group = [&](size_t s, Workspace& work) {
        auto& fresh = work.fresh;
        auto& cut = work.cut;
        auto& changes = work.changes;
        auto& queue = work.queue;
        const uint32_t group = wanted[s];

        const std::span beyond(ranges.data() + range_start[s], ranges.data() + range_start[s + 1]);
        for (auto [from, to] : beyond)
            for (uint32_t p = from; p < to; ++p) cut[order[p]] = 1;

        // Come back in from the nodes whose distance stands, then spread.
        for (auto [from, to] : beyond)
            for (uint32_t p = from; p < to; ++p) {
                const NodeID v = order[p];
                for (uint32_t i = incoming.offsets[v]; i < incoming.offsets[v + 1]; ++i) {
                    const uint32_t e = incoming.items[i];
                    if (edge_group[e] == group || cut[tail[e]]) continue;
                    fresh[v] = std::min(fresh[v], dist[tail[e]] + weights[e]);
                }
                if (fresh[v] != INF_WEIGHT) queue.emplace(fresh[v], v);
            }
        while (!queue.empty()) {
            const auto [d, u] = queue.top();
            queue.pop();
            if (d > fresh[u]) continue;
            for (uint32_t e = offsets[u]; e < offsets[u + 1]; ++e) {
                const NodeID v = heads[e];
                if (!cut[v] || edge_group[e] == group || !(d + weights[e] < fresh[v])) continue;
                fresh[v] = d + weights[e];
                queue.emplace(fresh[v], v);
            }
        }

        changes.clear();
        for (auto [from, to] : beyond) {
            for (auto i = first_place(from), end = first_place(to); i < end; ++i)
                changes.emplace_back(places[i].second, fresh[order[places[i].first]]);
            for (uint32_t p = from; p < to; ++p) {
                cut[order[p]] = 0;
                fresh[order[p]] = INF_WEIGHT;
            }
        }
        std::sort(changes.begin(), changes.end());
        size_t at = result_start[s];
        for (const auto& [target, distance] : changes) {
            result.group[at] = group;
            result.target[at] = target;
            result.distance[at++] = distance;
        }
    };

    #pragma omp parallel if(count > 1)
    {
        Workspace work(n);
        #pragma omp for schedule(dynamic)
        for (int64_t s = 0; s < count; ++s) remove_group(static_cast<size_t>(s), work);
    }
    return result;
}

}  // namespace gravel
