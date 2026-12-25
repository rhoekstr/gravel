/// @file node_weights.h
/// @brief Shared checks for the optional per-node weights (population, jobs, …) analyses accept.
///
/// Internal header — not part of the public API.

#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <stdexcept>
#include <string>
#include <vector>

namespace gravel::internal {

/// Throw std::invalid_argument unless `weights` is empty (meaning "unweighted") or has one finite,
/// non-negative entry per node with a positive, finite total.
inline void check_node_weights(const std::vector<double>& weights, std::size_t node_count,
                               const std::string& where) {
    if (weights.empty()) return;
    if (weights.size() != node_count) {
        throw std::invalid_argument(where + ": node_weights has " +
                                    std::to_string(weights.size()) + " entries but the graph has " +
                                    std::to_string(node_count) + " nodes");
    }
    double total = 0.0;
    for (double w : weights) {
        if (!(w >= 0.0) || !std::isfinite(w))
            throw std::invalid_argument(where + ": node_weights must be finite and non-negative");
        total += w;
    }
    if (!(total > 0.0) || !std::isfinite(total))
        throw std::invalid_argument(where + ": node_weights must have a positive, finite total");
}

/// Throw unless an origin and a different destination can both be drawn. `weights` covers the nodes
/// being sampled from; empty means uniform sampling and always passes.
inline void check_weights_span_two_nodes(const std::vector<double>& weights,
                                         const std::string& where) {
    if (weights.empty()) return;
    if (std::count_if(weights.begin(), weights.end(), [](double w) { return w > 0.0; }) < 2)
        throw std::invalid_argument(
            where + ": at least two nodes in the analysis area need a positive node weight");
}

/// Weights of a subset of nodes, in that subset's order. Empty in, empty out.
template <typename NodeList>
std::vector<double> select_node_weights(const std::vector<double>& weights,
                                        const NodeList& nodes) {
    std::vector<double> out;
    if (weights.empty()) return out;
    out.reserve(nodes.size());
    for (auto v : nodes) out.push_back(weights[v]);
    return out;
}

}  // namespace gravel::internal
