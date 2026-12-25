#pragma once
#include "gravel/core/array_graph.h"
#include <cstdint>
#include <unordered_set>
#include <utility>
#include <vector>

namespace gravel::internal {

/// How much a route suffers from the worst single road closure.
struct WorstDetour {
    Weight intact = INF_WEIGHT;    ///< Route length with nothing closed; INF_WEIGHT = no route.
    Weight detour = INF_WEIGHT;    ///< Length after the worst closure; INF_WEIGHT = no way around.
    NodeID source = INVALID_NODE;  ///< The road whose closure does it. Invalid if there is no route
    NodeID target = INVALID_NODE;  ///< left to close a road on.
    bool dead_end = false;         ///< The route starts or ends on a dead-end stretch.
};

/// For each (origin, destination) pair, close every road on the shortest route one at a time and keep
/// the longest detour. The result is the exact maximum, though only a few closures are actually routed.
///
/// Dead-end stretches at either end are not closed. Those are the roads from the origin up to the first
/// one that has a way around it in the full network, and likewise back from the destination. Nearly every
/// trip has some, so closing them would only say that people live on streets. If the whole route is such
/// a stretch there is nothing else to judge it by, and it counts as having no way around.
///
/// `closed` holds IncrementalSSSP::edge_key pairs that are shut throughout, in both directions. Routes
/// are found without them, while `intact` ignores them. A closure takes out one edge: a parallel edge
/// stays open, which matches find_bridges.
///
/// Origin and destination of a pair must differ. Runs in parallel over pairs.
std::vector<WorstDetour> worst_detours(const ArrayGraph& graph,
                                       const std::unordered_set<uint64_t>& closed,
                                       const std::vector<std::pair<NodeID, NodeID>>& od_pairs);

}  // namespace gravel::internal
