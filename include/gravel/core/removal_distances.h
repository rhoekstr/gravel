/// @file removal_distances.h
/// @brief Shortest-path distances after removing groups of edges, one group at a time.

#pragma once

#include "gravel/core/array_graph.h"
#include "gravel/core/types.h"
#include <cstdint>
#include <vector>

namespace gravel {

/// Which targets each removal affects. The three arrays are parallel: one entry per pair of a group
/// and a target whose shortest path used that group, ordered by group and then by target.
struct RemovalDistances {
    std::vector<uint32_t> group;     ///< the edge group removed
    std::vector<uint32_t> target;    ///< index into ``targets``
    std::vector<Weight> distance;    ///< the new distance, INF_WEIGHT if cut off. Equal to the old one
                                     ///< if another way is just as short.
};

/// Edges with this group are never removed.
inline constexpr uint32_t NO_GROUP = UINT32_MAX;

/// Distances from ``source`` to ``targets`` with each group of edges removed on its own.
///
/// A pair that is not in the result keeps its distance: the shortest path found did not use the group.
/// So the cost depends on how much of the map lies beyond each removed group, not on the number of
/// edges in the graph. Parallelized over groups with OpenMP; the result does not depend on the
/// number of threads. The result takes 16 bytes per entry, which on a long line of road with a target
/// at every node grows with the square of its length.
///
/// @param edge_group  one value per CSR edge: the group it belongs to, or NO_GROUP. Give both
///                    directions of a two-way road the same group to remove them together.
/// @throws std::invalid_argument if ``edge_group`` has the wrong size or a node does not exist.
RemovalDistances removal_distances(const ArrayGraph& graph, NodeID source,
                                   const std::vector<uint32_t>& edge_group,
                                   const std::vector<NodeID>& targets);

}  // namespace gravel
