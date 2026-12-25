#include "gravel/simplify/simplify.h"
#include "gravel/simplify/bridges.h"
#include <unordered_set>
#include <cstdint>
#include <memory>
#include <stdexcept>
#include <utility>
#include <unordered_map>
#include <vector>
#include <algorithm>

namespace gravel {

// Forward declaration for degradation (defined in degradation.cpp)
DegradationReport estimate_degradation(
    const ArrayGraph& orig_graph,
    const ContractionResult& orig_ch,
    const ArrayGraph& simp_graph,
    const std::vector<NodeID>& new_to_original,
    const std::unordered_map<NodeID, NodeID>& original_to_new,
    uint32_t num_samples,
    uint64_t seed);

// Compose two node mappings: if stage1 maps A→B and stage2 maps B→C,
// the composed mapping maps A→C.
static void compose_mappings(
    const std::vector<NodeID>& stage1_new_to_orig,
    const SimplificationResult& stage2,
    std::vector<NodeID>& composed_new_to_orig,
    std::unordered_map<NodeID, NodeID>& composed_orig_to_new) {

    composed_new_to_orig.resize(stage2.new_to_original.size());
    composed_orig_to_new.clear();

    for (size_t i = 0; i < stage2.new_to_original.size(); ++i) {
        // stage2.new_to_original[i] is a node ID in stage1's output
        NodeID stage1_id = stage2.new_to_original[i];
        // Map through stage1 to get original ID
        NodeID orig_id = (stage1_id < stage1_new_to_orig.size()) ?
                          stage1_new_to_orig[stage1_id] : stage1_id;
        composed_new_to_orig[i] = orig_id;
        composed_orig_to_new[orig_id] = static_cast<NodeID>(i);
    }
}

SimplificationResult simplify_graph(
    const ArrayGraph& graph,
    const ContractionResult* ch,
    const ShortcutIndex* idx,
    SimplificationConfig config) {

    SimplificationResult result;
    result.original_nodes = graph.node_count();
    result.original_edges = graph.edge_count();

    if (!config.elevated_edges.empty()) {
        if (config.elevated_edges.size() != graph.edge_count()) {
            throw std::invalid_argument("elevated_edges must have one flag per graph edge (CSR order)");
        }
        if (!config.contract_degree2 || !config.emit_geometry || graph.raw_coords().empty() ||
            (ch && config.ch_level_keep_fraction < 1.0)) {
            throw std::invalid_argument(
                "elevated_edges needs contract_degree2, emit_geometry, node coordinates and no "
                "CH-level pruning");
        }
    }
    // One flag per edge of `current`; empty when elevation is not tracked.
    std::vector<uint8_t> elevated = std::move(config.elevated_edges);

    // Detect bridges if needed for any stage
    std::unordered_set<NodeID> bridge_endpoints;
    if (config.preserve_bridges) {
        auto bridges = find_bridges(graph);
        for (const auto& [u, v] : bridges.bridges) {
            bridge_endpoints.insert(u);
            bridge_endpoints.insert(v);
        }
    }

    // Track the current graph through the pipeline
    const ArrayGraph* current = &graph;
    std::shared_ptr<ArrayGraph> owned_current;  // owns intermediate results
    std::vector<NodeID> cumulative_new_to_orig;
    std::unordered_map<NodeID, NodeID> cumulative_orig_to_new;

    // Per-edge polyline geometry from degree-2 contraction. Kept valid only while
    // the edge order it was built against still matches `current`; CH-level
    // pruning (below) rebuilds the edge set and invalidates it.
    EdgeGeometry pipeline_geometry;
    bool geometry_valid = false;

    // Initialize identity mapping
    cumulative_new_to_orig.resize(graph.node_count());
    for (NodeID v = 0; v < graph.node_count(); ++v) {
        cumulative_new_to_orig[v] = v;
        cumulative_orig_to_new[v] = v;
    }

    // --- Stage 1: Edge category filtering (runs on original CSR indices) ---
    if (config.edge_filter) {
        // filter_edges asks about each edge once, in CSR order, and keeps that order.
        std::vector<uint8_t> kept_elevated;
        auto stage = filter_edges(*current, [&](uint32_t e) {
            const bool keep = config.edge_filter(e);
            if (keep && !elevated.empty()) kept_elevated.push_back(elevated[e]);
            return keep;
        });
        elevated = std::move(kept_elevated);

        DegradationReport::StageReport sr;
        sr.stage_name = "edge_category_filter";
        sr.nodes_before = current->node_count();
        sr.edges_before = current->edge_count();
        sr.nodes_after = stage.simplified_nodes;
        sr.edges_after = stage.simplified_edges;
        result.degradation.stages.push_back(sr);

        // Compose mappings
        auto prev_map = cumulative_new_to_orig;
        compose_mappings(prev_map, stage, cumulative_new_to_orig, cumulative_orig_to_new);

        owned_current = stage.graph;
        current = owned_current.get();
    }

    // --- Stage 2: Degree-2 contraction ---
    if (config.contract_degree2) {
        // Remap bridge endpoints to current graph's node IDs
        std::unordered_set<NodeID> current_bridge_eps;
        if (config.preserve_bridges) {
            for (NodeID orig : bridge_endpoints) {
                auto it = cumulative_orig_to_new.find(orig);
                if (it != cumulative_orig_to_new.end()) {
                    current_bridge_eps.insert(it->second);
                }
            }
        }

        auto stage = contract_degree2(*current, current_bridge_eps, {},
                                      config.emit_geometry, elevated);

        if (config.emit_geometry) {
            pipeline_geometry = std::move(stage.edge_geometry);
            geometry_valid = true;
        }

        DegradationReport::StageReport sr;
        sr.stage_name = "degree2_contraction";
        sr.nodes_before = current->node_count();
        sr.edges_before = current->edge_count();
        sr.nodes_after = stage.simplified_nodes;
        sr.edges_after = stage.simplified_edges;
        result.degradation.stages.push_back(sr);

        auto prev_map = cumulative_new_to_orig;
        compose_mappings(prev_map, stage, cumulative_new_to_orig, cumulative_orig_to_new);

        owned_current = stage.graph;
        current = owned_current.get();
    }

    // --- Stage 3: CH-level pruning ---
    if (ch && config.ch_level_keep_fraction < 1.0) {
        // Pruning rebuilds the edge set; degree-2 geometry no longer aligns.
        pipeline_geometry = {};
        geometry_valid = false;

        // Need to map CH levels to current graph's nodes
        // Build a "virtual CH" with levels for current nodes
        // Each current node maps to an original node; use original CH levels
        ContractionResult virtual_ch;
        virtual_ch.num_nodes = current->node_count();
        virtual_ch.node_levels.resize(current->node_count(), 0);

        for (NodeID new_id = 0; new_id < current->node_count(); ++new_id) {
            NodeID orig_id = cumulative_new_to_orig[new_id];
            if (orig_id < ch->node_levels.size()) {
                virtual_ch.node_levels[new_id] = ch->node_levels[orig_id];
            }
        }

        // Remap bridge endpoints
        std::unordered_set<NodeID> current_bridge_eps;
        if (config.preserve_bridges) {
            for (NodeID orig : bridge_endpoints) {
                auto it = cumulative_orig_to_new.find(orig);
                if (it != cumulative_orig_to_new.end()) {
                    current_bridge_eps.insert(it->second);
                }
            }
        }

        auto stage = prune_by_ch_level(*current, virtual_ch,
                                        config.ch_level_keep_fraction,
                                        current_bridge_eps);

        DegradationReport::StageReport sr;
        sr.stage_name = "ch_level_pruning";
        sr.nodes_before = current->node_count();
        sr.edges_before = current->edge_count();
        sr.nodes_after = stage.simplified_nodes;
        sr.edges_after = stage.simplified_edges;
        result.degradation.stages.push_back(sr);

        auto prev_map = cumulative_new_to_orig;
        compose_mappings(prev_map, stage, cumulative_new_to_orig, cumulative_orig_to_new);

        owned_current = stage.graph;
        current = owned_current.get();
    }

    // --- Final result ---
    result.graph = owned_current ? owned_current :
        std::make_shared<ArrayGraph>(
            std::vector<uint32_t>(graph.raw_offsets()),
            std::vector<NodeID>(graph.raw_targets().begin(), graph.raw_targets().end()),
            std::vector<Weight>(graph.raw_weights().begin(), graph.raw_weights().end()),
            std::vector<Coord>(graph.raw_coords()));
    result.new_to_original = cumulative_new_to_orig;
    result.original_to_new = cumulative_orig_to_new;
    result.simplified_nodes = result.graph->node_count();
    result.simplified_edges = result.graph->edge_count();

    if (geometry_valid &&
        pipeline_geometry.edge_count() == result.graph->edge_count()) {
        result.edge_geometry = std::move(pipeline_geometry);
    }

    // --- Degradation estimation ---
    if (config.estimate_degradation && ch) {
        auto stages_backup = result.degradation.stages;
        result.degradation = estimate_degradation(
            graph, *ch, *result.graph,
            result.new_to_original, result.original_to_new,
            config.degradation_samples, config.seed);
        result.degradation.stages = std::move(stages_backup);
    }

    return result;
}

ArrayGraph condense_parallel_edges(const ArrayGraph& graph, ParallelWeightPolicy policy) {
    const NodeID n = graph.node_count();
    const auto& off = graph.raw_offsets();
    const auto& tgt = graph.raw_targets();
    const auto& wt = graph.raw_weights();

    std::vector<uint32_t> new_off(n + 1, 0);
    std::vector<NodeID> new_tgt;
    std::vector<Weight> new_wt;
    new_tgt.reserve(tgt.size());
    new_wt.reserve(wt.size());

    // Per node, merge the outgoing edges by target. Keep first-seen target order (deterministic).
    struct Acc { Weight value; Weight sum; uint32_t count; };
    std::unordered_map<NodeID, uint32_t> slot;  // target -> index into `order`/`acc`
    std::vector<NodeID> order;
    std::vector<Acc> acc;

    for (NodeID u = 0; u < n; ++u) {
        slot.clear();
        order.clear();
        acc.clear();
        for (uint32_t e = off[u]; e < off[u + 1]; ++e) {
            const NodeID v = tgt[e];
            const Weight w = wt[e];
            auto it = slot.find(v);
            if (it == slot.end()) {
                slot.emplace(v, static_cast<uint32_t>(order.size()));
                order.push_back(v);
                acc.push_back({w, w, 1});
            } else {
                Acc& a = acc[it->second];
                a.sum += w;
                a.count += 1;
                if (policy == ParallelWeightPolicy::MIN) {
                    a.value = std::min(a.value, w);
                } else if (policy == ParallelWeightPolicy::MAX) {
                    a.value = std::max(a.value, w);
                }
            }
        }
        for (uint32_t i = 0; i < order.size(); ++i) {
            new_tgt.push_back(order[i]);
            const Acc& a = acc[i];
            new_wt.push_back(policy == ParallelWeightPolicy::MEAN ? a.sum / a.count : a.value);
        }
        new_off[u + 1] = static_cast<uint32_t>(new_tgt.size());
    }

    std::vector<Coord> coords = graph.raw_coords();
    return ArrayGraph(std::move(new_off), std::move(new_tgt), std::move(new_wt), std::move(coords));
}

}  // namespace gravel
