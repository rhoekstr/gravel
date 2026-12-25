#pragma once
#include "gravel/core/array_graph.h"
#include "gravel/core/subgraph.h"
#include "gravel/ch/contraction.h"
#include "gravel/simplify/bridges.h"
#include "gravel/ch/shortcut_index.h"
#include "gravel/fragility/fragility_result.h"
#include "gravel/analysis/betweenness.h"
#include "gravel/analysis/accessibility.h"
#include "gravel/analysis/analysis_context.h"
#include <vector>
#include <utility>

namespace gravel {

struct CountyFragilityWeights {
    double bridge_weight = 0.30;
    double connectivity_weight = 0.25;       // algebraic connectivity
    double accessibility_weight = 0.25;
    double fragility_weight = 0.20;          // sampled route fragility
};

/// A sample count that remembers whether the caller chose it. Reads and assigns like a uint32_t.
class SampleCount {
public:
    /// An unset count that reads as `fallback`.
    static constexpr SampleCount unset(uint32_t fallback) { return SampleCount(fallback, false); }

    constexpr SampleCount(uint32_t value) : value_(value), is_set_(true) {}  // NOLINT: implicit

    constexpr operator uint32_t() const { return value_; }  // NOLINT: implicit
    constexpr bool is_set() const { return is_set_; }

private:
    constexpr SampleCount(uint32_t value, bool is_set) : value_(value), is_set_(is_set) {}
    uint32_t value_;
    bool is_set_;
};

struct CountyFragilityConfig {
    Polygon boundary;

    /// Source nodes sampled for `CountyFragilityResult::betweenness`; 0 = exact. Exact betweenness is
    /// most of the running time on large areas, and `composite_index` does not use it.
    ///
    /// `progressive_fragility` with GREEDY_BETWEENNESS also ranks roads by this setting, and there the
    /// choice of roads depends on it, so it stays exact unless you assign a value.
    SampleCount betweenness_samples = SampleCount::unset(100);
    uint32_t od_sample_count = 100;     // O-D pairs for route fragility sampling
    uint64_t seed = 42;
    CountyFragilityWeights weights;     // composite scoring weights

    /// Optional per-node importance weights for O-D sampling.
    /// Indexed by ORIGINAL graph node IDs (before subgraph extraction).
    /// Weights for nodes outside the polygon boundary are ignored; at least two inside
    /// it must be positive. Must have one finite, non-negative entry per full-graph node,
    /// or std::invalid_argument is thrown. Empty = uniform sampling.
    ///
    /// Decides which routes are sampled, and so the `fragility_p*` percentiles and the
    /// route-fragility part of `composite_index`.
    std::vector<double> node_weights;

    /// Optional edges to treat as blocked (removed) during analysis.
    /// Each pair is (u, v) in ORIGINAL graph node IDs.
    /// Used by progressive elimination and scenario fragility.
    std::vector<std::pair<NodeID, NodeID>> blocked_edges;

    /// Skip spectral metrics (algebraic_connectivity, kirchhoff_index) for speed.
    /// Used by progressive elimination's FAST_APPROXIMATE mode.
    bool skip_spectral = false;
};

struct CountyFragilityResult {
    double composite_index = 0.0;

    // Sub-metrics
    BridgeResult bridges;
    BetweennessResult betweenness;
    double algebraic_connectivity = 0.0;
    double kirchhoff_index_value = 0.0;
    AccessibilityResult accessibility;

    /// One entry per sampled O-D pair, holding the worst that closing any single road can do to it.
    /// Dead-end stretches at either end are not closed: the roads from the origin up to the first one
    /// that has a way around it, and likewise back from the destination. A trip that is nothing but such
    /// roads counts as having no way around.
    ///
    /// `primary_path` is just the two endpoints and `primary_distance` the length with every road
    /// open. The one entry in `edge_fragilities` names the road, its detour, and detour / primary.
    /// Roads in `blocked_edges` stay closed throughout, so their effect is included; if they already
    /// sever the route, the ratio is infinite and no road is named (INVALID_NODE).
    std::vector<FragilityResult> sampled_fragilities;

    /// Share of sampled routes that a single closure severs (or `blocked_edges` already does), dead-end
    /// stretches at the ends aside. Routes that do not exist even on the intact network are left out.
    double no_detour_fraction = 0.0;
    /// Share of sampled routes that start or end on a dead-end stretch, which was set aside.
    double dead_end_fraction = 0.0;

    /// Fragility ratio distribution across sampled O-D pairs, with severed routes as infinite.
    /// These capture the shape of the fragility distribution, not just the mean.
    /// A county where p90=1.1 but p99=15.0 has a few catastrophically fragile routes
    /// hidden by an otherwise resilient network — important for disaster planning.
    double fragility_p25 = 0.0;
    double fragility_p50 = 0.0;   ///< Median bottleneck ratio
    double fragility_p75 = 0.0;
    double fragility_p90 = 0.0;   ///< 90th percentile — "bad day" routes
    double fragility_p99 = 0.0;   ///< 99th percentile — worst-case routes

    // Subgraph info
    uint32_t subgraph_nodes = 0;
    uint32_t subgraph_edges = 0;
    uint32_t entry_point_count = 0;
};

/// Compute the county-level fragility index.
/// Extracts subgraph within polygon, runs all analysis metrics, produces composite score.
///
/// @param ctx  Optional pre-built AnalysisContext. When provided, skips subgraph
///             extraction, simplification, and bridge detection — reusing cached results.
///             This is the recommended path for progressive elimination (600+ calls)
///             and ensemble analysis (multiple seeds on same region).
CountyFragilityResult county_fragility_index(
    const ArrayGraph& full_graph,
    const ContractionResult& full_ch,
    const ShortcutIndex& full_idx,
    const CountyFragilityConfig& config,
    const AnalysisContext* ctx = nullptr);

}  // namespace gravel
