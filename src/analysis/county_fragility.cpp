#include "gravel/analysis/county_fragility.h"
#include "gravel/analysis/algebraic_connectivity.h"
#include "gravel/analysis/kirchhoff.h"
#include "gravel/core/incremental_sssp.h"
#include "gravel/core/dijkstra.h"
#include "gravel/simplify/simplify.h"
#include "node_weights.h"
#include "worst_detour.h"
#include <algorithm>
#include <cmath>
#include <random>
#include <unordered_set>
#include <limits>
#include <unordered_map>
#include <vector>

namespace gravel {

namespace {

// Per-node weights of the full graph, moved onto the graph the analysis runs on.
std::vector<double> analysis_node_weights(const std::vector<double>& node_weights,
                                          const std::vector<NodeID>& analysis_to_original,
                                          const AnalysisContext* ctx) {
    if (node_weights.empty() || !ctx || !ctx->valid() || !ctx->simplified)
        return internal::select_node_weights(node_weights, analysis_to_original);

    // The context's graph was contracted: hand the removed nodes' weight to the survivors.
    const auto& raw = ctx->raw_subgraph;
    std::vector<NodeID> analysis_to_raw;
    analysis_to_raw.reserve(analysis_to_original.size());
    for (NodeID v : analysis_to_original) analysis_to_raw.push_back(raw.original_to_new.at(v));
    return carry_node_weights(*raw.graph, analysis_to_raw,
                              internal::select_node_weights(node_weights, raw.new_to_original));
}

}  // namespace

CountyFragilityResult county_fragility_index(
    const ArrayGraph& full_graph,
    const ContractionResult& full_ch,
    const ShortcutIndex& full_idx,
    const CountyFragilityConfig& config,
    const AnalysisContext* ctx) {

    CountyFragilityResult result;
    internal::check_node_weights(config.node_weights, full_graph.node_count(),
                                 "county_fragility_index");

    // --- Resolve analysis graph: from context or extract fresh ---
    const ArrayGraph* analysis_graph = nullptr;
    const std::vector<NodeID>* node_mapping = nullptr;  // analysis_id → original_id
    SubgraphResult fresh_sub;

    if (ctx && ctx->valid()) {
        // Use cached context — skip extraction, simplification, bridge detection
        analysis_graph = ctx->analysis_graph.get();
        node_mapping = &ctx->analysis_to_original;
        result.bridges = ctx->bridges;
        result.entry_point_count = static_cast<uint32_t>(ctx->entry_points.size());
    } else {
        // Fresh extraction (original behavior)
        fresh_sub = extract_subgraph(full_graph, config.boundary);
        if (!fresh_sub.graph || fresh_sub.graph->node_count() == 0) return result;
        analysis_graph = fresh_sub.graph.get();
        node_mapping = &fresh_sub.new_to_original;
        result.bridges = find_bridges(*analysis_graph);
    }

    result.subgraph_nodes = analysis_graph->node_count();
    result.subgraph_edges = analysis_graph->edge_count();

    // --- Metrics that run on the analysis graph ---

    // Betweenness
    BetweennessConfig bc;
    bc.sample_sources = config.betweenness_samples;
    bc.seed = config.seed;
    result.betweenness = edge_betweenness(*analysis_graph, bc);

    // Algebraic connectivity (skip if fast-approximate mode)
    if (!config.skip_spectral) {
        result.algebraic_connectivity = algebraic_connectivity(*analysis_graph);
    }

    // Kirchhoff index (skip if fast-approximate mode)
    if (!config.skip_spectral) {
        KirchhoffConfig kc;
        kc.seed = config.seed;
        result.kirchhoff_index_value = kirchhoff_index(*analysis_graph, kc);
    }

    // Accessibility — use context entry points or compute fresh
    if (ctx && ctx->valid()) {
        // Build a minimal AccessibilityResult from context entry points
        result.accessibility.entry_points = ctx->entry_points;
        result.accessibility.accessibility_score = (ctx->entry_points.size() > 1) ? 0.5 : 0.0;
        result.entry_point_count = static_cast<uint32_t>(ctx->entry_points.size());
    } else {
        result.accessibility = analyze_accessibility(full_graph, full_ch, full_idx, fresh_sub);
        result.entry_point_count = static_cast<uint32_t>(result.accessibility.entry_points.size());
    }

    // --- Route fragility: the worst single closure on sampled O-D routes ---
    // Runs entirely on the analysis graph, so it needs no full-graph CH queries.
    if (config.od_sample_count > 0 && analysis_graph->node_count() >= 2) {
        std::mt19937_64 rng(config.seed);
        std::uniform_int_distribution<NodeID> node_dist(0, analysis_graph->node_count() - 1);
        const auto weights = analysis_node_weights(config.node_weights, *node_mapping, ctx);
        internal::check_weights_span_two_nodes(weights, "county_fragility_index");
        std::discrete_distribution<NodeID> weighted_dist(weights.begin(), weights.end());
        const auto draw_node = [&] {
            return weights.empty() ? node_dist(rng) : weighted_dist(rng);
        };

        std::vector<std::pair<NodeID, NodeID>> od_pairs;  // analysis graph IDs
        for (uint32_t i = 0; i < config.od_sample_count; ++i) {
            const NodeID s = draw_node();
            const NodeID t = draw_node();
            if (s != t) od_pairs.push_back({s, t});
        }

        std::unordered_set<uint64_t> closed;
        if (!config.blocked_edges.empty()) {
            std::unordered_map<NodeID, NodeID> to_analysis;
            for (NodeID i = 0; i < node_mapping->size(); ++i) to_analysis[(*node_mapping)[i]] = i;
            for (const auto& [u, v] : config.blocked_edges) {
                const auto iu = to_analysis.find(u);
                const auto iv = to_analysis.find(v);
                if (iu != to_analysis.end() && iv != to_analysis.end())
                    closed.insert(IncrementalSSSP::edge_key(iu->second, iv->second));
            }
        }

        const auto detours = internal::worst_detours(*analysis_graph, closed, od_pairs);
        const auto original = [&](NodeID v) {
            return v == INVALID_NODE ? INVALID_NODE : (*node_mapping)[v];
        };
        std::size_t routes = 0, dead_ends = 0, no_detour = 0;
        result.sampled_fragilities.resize(od_pairs.size());
        for (std::size_t i = 0; i < od_pairs.size(); ++i) {
            const auto& d = detours[i];
            if (d.intact >= INF_WEIGHT) continue;  // no route even with every road open
            ++routes;
            dead_ends += d.dead_end;
            no_detour += d.detour >= INF_WEIGHT;
            auto& fr = result.sampled_fragilities[i];
            fr.primary_distance = d.intact;
            fr.primary_path = {original(od_pairs[i].first), original(od_pairs[i].second)};
            EdgeFragility ef;
            ef.source = original(d.source);
            ef.target = original(d.target);
            ef.replacement_distance = d.detour;
            if (d.detour >= INF_WEIGHT) {
                ef.fragility_ratio = std::numeric_limits<double>::infinity();
            } else if (d.intact > 0.0) {
                ef.fragility_ratio = d.detour / d.intact;
            } else {
                ef.fragility_ratio = d.detour > 0.0 ? std::numeric_limits<double>::infinity() : 1.0;
            }
            fr.edge_fragilities.push_back(ef);
        }
        if (routes > 0) {
            result.no_detour_fraction = static_cast<double>(no_detour) / static_cast<double>(routes);
            result.dead_end_fraction = static_cast<double>(dead_ends) / static_cast<double>(routes);
        }
    }

    // --- Composite scoring ---
    double bridge_score = static_cast<double>(result.bridges.bridges.size()) /
                          std::max(1u, result.subgraph_edges / 2);

    double ac_score = (result.algebraic_connectivity > 0.0) ?
                      1.0 / (1.0 + result.algebraic_connectivity) : 1.0;

    double accessibility_score = 1.0 - result.accessibility.accessibility_score;

    // Routes with no way around stay in as infinite ratios: leaving them out would make a network look
    // better the more of its routes are cut.
    std::vector<double> ratios;
    for (const auto& f : result.sampled_fragilities) {
        if (f.valid() && !f.edge_fragilities.empty())
            ratios.push_back(f.bottleneck().fragility_ratio);
    }

    // Each route scores 1 - 1/(1 + ratio): 0.5 if every closure can be avoided at no cost, 1 if one
    // closure severs it (dead-end stretches at its ends aside). Scoring route by route keeps the mean finite.
    double fragility_score = 0.5;
    if (!ratios.empty()) {
        std::sort(ratios.begin(), ratios.end());
        size_t nr = ratios.size();
        result.fragility_p25 = ratios[nr * 25 / 100];
        result.fragility_p50 = ratios[nr / 2];
        result.fragility_p75 = ratios[nr * 75 / 100];
        result.fragility_p90 = ratios[std::min(nr - 1, nr * 9 / 10)];
        result.fragility_p99 = ratios[std::min(nr - 1, nr * 99 / 100)];

        double total = 0.0;
        for (double r : ratios) total += 1.0 - 1.0 / (1.0 + r);
        fragility_score = total / static_cast<double>(nr);
    }

    const auto& w = config.weights;
    result.composite_index = w.bridge_weight * bridge_score +
                              w.connectivity_weight * ac_score +
                              w.accessibility_weight * accessibility_score +
                              w.fragility_weight * fragility_score;

    return result;
}

}  // namespace gravel
