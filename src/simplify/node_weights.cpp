#include "gravel/simplify/simplify.h"
#include <limits>
#include <functional>
#include <queue>
#include <stdexcept>
#include <tuple>
#include <vector>

namespace gravel {

std::vector<double> carry_node_weights(
    const ArrayGraph& original,
    const std::vector<NodeID>& new_to_original,
    const std::vector<double>& node_weights) {

    const NodeID n = original.node_count();
    if (node_weights.size() != n)
        throw std::invalid_argument("carry_node_weights: need one weight per original node");

    constexpr NodeID NONE = std::numeric_limits<NodeID>::max();
    std::vector<NodeID> owner(n, NONE);  // surviving node (new ID) this node's weight goes to
    std::vector<double> carried(new_to_original.size(), 0.0);
    for (NodeID i = 0; i < new_to_original.size(); ++i) {
        if (new_to_original[i] >= n)
            throw std::out_of_range("carry_node_weights: node ID out of range");
        owner[new_to_original[i]] = i;
    }

    bool any_removed = false;
    for (NodeID v = 0; v < n; ++v) any_removed |= owner[v] == NONE && node_weights[v] != 0.0;

    if (any_removed) {
        // Undirected adjacency: people walk out of a one-way street in either direction, and a
        // removed node on a one-way chain must still find its nearest survivor.
        const auto& offsets = original.raw_offsets();
        const auto& targets = original.raw_targets();
        const auto& weights = original.raw_weights();
        std::vector<uint32_t> start(static_cast<std::size_t>(n) + 1, 0);
        for (NodeID u = 0; u < n; ++u) {
            for (uint32_t e = offsets[u]; e < offsets[u + 1]; ++e) {
                ++start[u + 1];
                ++start[targets[e] + 1];
            }
        }
        for (NodeID v = 0; v < n; ++v) start[v + 1] += start[v];
        std::vector<NodeID> neighbor(start[n]);
        std::vector<Weight> length(start[n]);
        auto pos = start;
        for (NodeID u = 0; u < n; ++u) {
            for (uint32_t e = offsets[u]; e < offsets[u + 1]; ++e) {
                const NodeID v = targets[e];
                neighbor[pos[u]] = v;
                length[pos[u]++] = weights[e];
                neighbor[pos[v]] = u;
                length[pos[v]++] = weights[e];
            }
        }

        // One Dijkstra from every survivor at once. Ordering by (distance, survivor ID) settles
        // ties the same way every time.
        using Entry = std::tuple<Weight, NodeID, NodeID>;  // distance, survivor, node
        std::priority_queue<Entry, std::vector<Entry>, std::greater<Entry>> queue;
        for (NodeID i = 0; i < new_to_original.size(); ++i) queue.push({0.0, i, new_to_original[i]});
        std::vector<char> done(n, 0);
        while (!queue.empty()) {
            const auto [d, survivor, v] = queue.top();
            queue.pop();
            if (done[v]) continue;
            done[v] = 1;
            owner[v] = survivor;
            for (uint32_t k = start[v]; k < start[v + 1]; ++k)
                if (!done[neighbor[k]]) queue.push({d + length[k], survivor, neighbor[k]});
        }
    }

    for (NodeID v = 0; v < n; ++v)
        if (owner[v] != NONE) carried[owner[v]] += node_weights[v];
    return carried;
}

}  // namespace gravel
