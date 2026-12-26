/// @file scenario_fragility.h
/// @brief Event-conditional fragility analysis (hazard footprint scenarios).
///
/// For disaster research, the relevant question is never "how fragile is this
/// network?" but "how fragile does this network become when the disaster removes
/// edge set S?" This module answers that by computing county fragility on a
/// degraded network and reporting the delta versus baseline.
///
/// The workflow:
/// 1. Define a hazard footprint (flood polygon, wildfire perimeter, etc.)
/// 2. Convert the footprint to a set of blocked edges via edges_in_polygon()
/// 3. Compute fragility on the degraded network
/// 4. Compare against baseline to measure the event's impact
///
/// This directly supports intersecting FEMA disaster declarations with network
/// fragility — the core of the disaster sociology analytical framework.
///
/// @section usage Example
/// @code
/// // Define a flood polygon
/// Polygon flood_zone;
/// flood_zone.vertices = {{35.4, -83.5}, {35.4, -83.3}, {35.5, -83.3}, {35.5, -83.5}, {35.4, -83.5}};
///
/// // Find affected edges
/// auto blocked = edges_in_polygon(graph, flood_zone);
///
/// // Run scenario analysis
/// ScenarioConfig cfg;
/// cfg.baseline.boundary = county_polygon;
/// cfg.blocked_edges = blocked;
/// auto result = scenario_fragility(graph, ch, idx, cfg);
/// // result.delta_composite → how much fragility increased
/// @endcode

#pragma once
#include "gravel/core/array_graph.h"
#include "gravel/core/edge_geometry.h"
#include "gravel/core/subgraph.h"
#include "gravel/ch/contraction.h"
#include "gravel/ch/shortcut_index.h"
#include "gravel/analysis/county_fragility.h"
#include <cstdint>
#include <span>
#include <utility>
#include <vector>

namespace gravel {

/// When does an edge count as being inside a hazard zone?
enum class HazardRule {
    /// Both endpoints lie inside the zone. Misses an edge that crosses a zone without ending in it,
    /// so narrow zones such as river floodplains are badly under-counted.
    BOTH_ENDPOINTS,

    /// Any part of the edge touches the zone, whether or not a node lies inside it (default). The
    /// edge is its stored `EdgeGeometry` polyline when one is supplied, else a straight line between
    /// endpoints. Supply the geometry on a simplified graph, whose edges stand for bent roads.
    ///
    /// This is a plan-view test: a bridge that spans a flood zone IS flagged, although its deck may
    /// stay dry. Pass `elevated` flags to keep bridges open.
    INTERSECTS,
};

struct ScenarioConfig {
    /// Baseline county fragility configuration (polygon, samples, weights).
    CountyFragilityConfig baseline;

    /// Edges to treat as blocked in the scenario.
    /// Each pair is (u, v) in original graph node IDs.
    std::vector<std::pair<NodeID, NodeID>> blocked_edges;

    /// Alternative: provide a hazard polygon and auto-detect blocked edges.
    /// If non-empty AND blocked_edges is empty, edges_in_polygon() is called.
    Polygon hazard_footprint;

    /// Which edges `hazard_footprint` blocks. See HazardRule.
    HazardRule hazard_rule = HazardRule::INTERSECTS;

    /// Optional road shapes for HazardRule::INTERSECTS (CSR-aligned to the graph; empty = straight
    /// segments). Unused by BOTH_ENDPOINTS.
    EdgeGeometry edge_geometry;

    /// Optional flags for roads that `hazard_footprint` passes under, such as road bridges in a
    /// flood: one per graph edge, or one per point of `edge_geometry`. See edges_in_polygon().
    std::vector<uint8_t> elevated;
};

struct ScenarioResult {
    CountyFragilityResult baseline;
    CountyFragilityResult scenario;

    /// Absolute change: scenario.composite_index - baseline.composite_index.
    /// Positive = fragility increased (expected for most hazard scenarios).
    double delta_composite = 0.0;

    /// Relative change: delta / baseline (if baseline > 0).
    /// A value of 0.25 means 25% increase in fragility.
    double relative_change = 0.0;

    /// Number of edges blocked in the scenario.
    uint32_t edges_blocked = 0;

    /// Number of bridges among the blocked edges (critical failures).
    uint32_t bridges_blocked = 0;
};

/// Run baseline + scenario fragility comparison.
///
/// Computes county fragility on the original network (baseline), then removes
/// the blocked edges, rebuilds the CH, and recomputes fragility (scenario).
/// Reports the delta between the two.
ScenarioResult scenario_fragility(
    const ArrayGraph& graph,
    const ContractionResult& ch,
    const ShortcutIndex& idx,
    const ScenarioConfig& config);

/// Find all graph edges inside a polygon, as (u, v) pairs in original graph IDs and CSR order.
/// Useful for converting a hazard footprint (flood zone, wildfire perimeter) into a set of blocked
/// edges for scenario_fragility(). Node pairs cannot tell parallel edges apart: blocking (u, v)
/// closes every edge between u and v.
///
/// @param rule      What counts as inside; by default, any edge that touches the polygon.
/// @param geometry  Optional road shapes for HazardRule::INTERSECTS, CSR-aligned to `graph`.
/// @param elevated  Optional flags for roads the hazard passes under (road bridges in a flood);
///                  nonzero = never closed. Either one per graph edge (CSR order), or one per point
///                  of `geometry` (its `elevated` member), which keeps only the bridge part of a
///                  merged edge open. Under BOTH_ENDPOINTS an edge is spared when all of it is
///                  elevated. Empty = none.
/// @throws std::invalid_argument if a non-empty `geometry` does not match the graph's edge count, or
///         `elevated` matches neither length.
std::vector<std::pair<NodeID, NodeID>> edges_in_polygon(
    const ArrayGraph& graph,
    const Polygon& polygon,
    HazardRule rule = HazardRule::INTERSECTS,
    const EdgeGeometry* geometry = nullptr,
    std::span<const uint8_t> elevated = {});

/// Per-edge failure probability (CSR edge order) from `(polygon, probability)` hazard zones. An
/// edge takes a zone's probability when `rule` places it inside; where zones overlap the maximum
/// wins. `baseline` is the least any edge gets, in a zone or not. Zones are bbox-pre-filtered and per-zone work is shared
/// across edges, so this is far faster than one `edges_in_polygon` call per zone. Feed the result
/// to `stochastic_fragility` as `edge_probabilities`.
///
/// @param rule      What counts as inside; by default, any edge that touches the zone.
/// @param geometry  Optional road shapes for HazardRule::INTERSECTS, CSR-aligned to `graph`.
/// @param elevated  Optional flags for roads the hazard passes under (road bridges in a flood);
///                  nonzero = never closed. Either one per graph edge (CSR order), or one per point
///                  of `geometry` (its `elevated` member), which keeps only the bridge part of a
///                  merged edge open. Under BOTH_ENDPOINTS an edge is spared when all of it is
///                  elevated. Empty = none.
/// @throws std::invalid_argument if a non-empty `geometry` does not match the graph's edge count, or
///         `elevated` matches neither length.
std::vector<double> hazard_edge_probabilities(
    const ArrayGraph& graph,
    const std::vector<std::pair<Polygon, double>>& zones,
    double baseline = 0.0,
    HazardRule rule = HazardRule::INTERSECTS,
    const EdgeGeometry* geometry = nullptr,
    std::span<const uint8_t> elevated = {});

}  // namespace gravel
