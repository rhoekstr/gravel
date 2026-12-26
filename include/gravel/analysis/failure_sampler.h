#pragma once
/// @file failure_sampler.h
/// @brief Draw which roads fail, given a failure probability per edge.

#include "gravel/core/array_graph.h"

#include <cstdint>
#include <limits>
#include <vector>

namespace gravel {

/// Draws random sets of failed edges from per-edge failure probabilities.
///
/// Build it once per graph and probability array, then call `draw` once per run. The draws are
/// the ones `stochastic_fragility` makes: its run `r` (from 0) is `draw(config.seed + r + 1)`.
///
/// Drawing is `const` and keeps no state, so one sampler can serve many threads.
class FailureSampler {
public:
    /// Twin of an edge that has no reverse edge (a one-way road or a self-loop).
    static constexpr EdgeID NO_TWIN = std::numeric_limits<EdgeID>::max();

    /// @param graph              Read during construction only; it need not outlive the sampler.
    /// @param edge_probabilities One per directed edge, in CSR order. Clamped to [0, 1]; NaN never
    ///                           fails.
    /// @param pair_directions    Fail the two directions of a road together, with the larger of
    ///                           their probabilities. See
    ///                           `StochasticFragilityConfig::pair_directions` for how reverse
    ///                           twins are matched.
    /// @throws std::invalid_argument if the array length is not the edge count.
    FailureSampler(const ArrayGraph& graph, std::vector<double> edge_probabilities,
                   bool pair_directions = true);

    /// The edges that fail for `seed`, each listed once, in no particular order. The same seed
    /// always gives the same edges.
    std::vector<EdgeID> draw(uint64_t seed) const;

    /// As above, reusing the memory of `failed`, which is overwritten.
    void draw(uint64_t seed, std::vector<EdgeID>& failed) const;

    /// Per edge, the reverse edge of the same road, or `NO_TWIN`. Empty when `pair_directions` is
    /// off.
    const std::vector<EdgeID>& twins() const { return twin_; }

    /// Number of directed edges in the graph.
    EdgeID edge_count() const { return static_cast<EdgeID>(prob_.size()); }

private:
    std::vector<double> prob_;       // per edge, clamped
    std::vector<EdgeID> twin_;       // empty when directions fail separately
    std::vector<double> road_prob_;  // the road's probability (the larger of the twins')
    std::vector<char> decides_;      // does this edge's random draw settle the road?
};

}  // namespace gravel
