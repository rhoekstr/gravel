#include "gravel/analysis/location_fragility.h"
#include "gravel/ch/ch_query.h"
#include "gravel/core/incremental_sssp.h"
#include "gravel/core/subgraph.h"
#include "gravel/core/geo_math.h"
#include "gravel/core/constants.h"
#include "gravel/simplify/simplify.h"
#include "gravel/analysis/betweenness.h"
#include "node_weights.h"
#include <algorithm>
#include <cmath>
#include <memory>
#include <numeric>
#include <random>
#include <stdexcept>
#include <unordered_set>
#include <limits>
#include <vector>

namespace gravel {

namespace {

NodeID find_nearest_node(const ArrayGraph& graph, Coord center) {
    NodeID best = INVALID_NODE;
    double best_dist = std::numeric_limits<double>::infinity();
    for (NodeID v = 0; v < graph.node_count(); ++v) {
        auto coord = graph.node_coordinate(v);
        if (!coord) continue;
        double d = haversine_meters(center, *coord);
        if (d < best_dist) { best_dist = d; best = v; }
    }
    return best;
}

// Nodes `start` can reach, following edges forward (`reverse` false) or backward.
std::vector<bool> reachable_from(const ArrayGraph& graph, NodeID start, bool reverse) {
    const NodeID n = graph.node_count();
    std::vector<std::vector<NodeID>> incoming;
    if (reverse) {
        incoming.resize(n);
        for (NodeID u = 0; u < n; ++u)
            for (NodeID v : graph.outgoing_targets(u)) incoming[v].push_back(u);
    }
    std::vector<bool> seen(n, false);
    std::vector<NodeID> stack = {start};
    seen[start] = true;
    const auto visit = [&](NodeID v) {
        if (!seen[v]) { seen[v] = true; stack.push_back(v); }
    };
    while (!stack.empty()) {
        const NodeID u = stack.back();
        stack.pop_back();
        if (reverse) {
            for (NodeID v : incoming[u]) visit(v);
        } else {
            for (NodeID v : graph.outgoing_targets(u)) visit(v);
        }
    }
    return seen;
}

double bearing(Coord from, Coord to) {
    double dlon = (to.lon - from.lon) * PI / 180.0;
    double lat1 = from.lat * PI / 180.0;
    double lat2 = to.lat * PI / 180.0;
    double y = std::sin(dlon) * std::cos(lat2);
    double x = std::cos(lat1) * std::sin(lat2) -
               std::sin(lat1) * std::cos(lat2) * std::cos(dlon);
    double b = std::atan2(y, x);
    if (b < 0) b += 2.0 * PI;
    return b;
}

Polygon circle_polygon(Coord center, double radius_meters) {
    Polygon p;
    for (int i = 0; i < 8; ++i) {
        double angle = 2.0 * PI * i / 8.0;
        double dlat = (radius_meters / 111320.0) * std::cos(angle);
        double dlon = (radius_meters / (111320.0 * std::cos(center.lat * PI / 180.0))) * std::sin(angle);
        p.vertices.push_back({center.lat + dlat, center.lon + dlon});
    }
    p.vertices.push_back(p.vertices.front());
    return p;
}

struct SPEdge {
    uint32_t local_u, local_v;
    Weight weight;
    NodeID orig_u, orig_v;
};

std::vector<SPEdge> find_sp_edges(
    const LocalGraph& local,
    const std::vector<Weight>& ch_dist_local) {

    std::vector<SPEdge> sp_edges;
    for (uint32_t u = 0; u < local.n_nodes; ++u) {
        Weight du = ch_dist_local[u];
        if (du >= IncrementalSSSP::INF) continue;
        for (const auto& e : local.adj[u]) {
            Weight dv = ch_dist_local[e.to];
            if (dv >= IncrementalSSSP::INF) continue;
            Weight expected = du + e.weight;
            double eps = 1e-6 * std::max(1.0, static_cast<double>(std::max(du, dv)));
            if (std::abs(static_cast<double>(expected) - static_cast<double>(dv)) < eps) {
                sp_edges.push_back({u, e.to, e.weight,
                                    local.local_to_original[u],
                                    local.local_to_original[e.to]});
            }
        }
    }
    return sp_edges;
}

// The places isolation is scored against, and how much each one counts.
struct Targets {
    std::vector<uint32_t> nodes;    // local node IDs
    std::vector<uint32_t> bins;     // compass sector of each node
    std::vector<double> weights;    // people at each node; empty = every node counts once
    double at_source = 0.0;         // people who live at the source itself: never cut off
    // Weighted runs only: every populated node per sector. A sample drawn by population tends to
    // miss thinly populated sectors, which would read as cut off, so coverage looks at all of them.
    std::vector<std::vector<uint32_t>> populated_by_sector;
    uint32_t angular_bins = 8;
    IsolationWeights score_weights;  // already divided by their sum
};

// Compute isolation risk from distances to sampled target nodes only.
struct IsolationScore {
    double isolation_risk;
    double disconnected_frac;
    double distance_inflation;
    double coverage_gap;
    std::vector<double> per_bin_inflation;
};

IsolationScore compute_isolation(
    const std::vector<Weight>& dist_blocked,
    const std::vector<Weight>& dist_full,
    const Targets& targets) {

    const uint32_t angular_bins = targets.angular_bins;
    IsolationScore score{};
    // Everyone at the source is reachable at no extra distance (inflation ratio 1).
    double reachable_baseline = targets.at_source;
    double disconnected = 0.0;
    double total_inflation = targets.at_source;
    double inflation_count = targets.at_source;

    std::vector<double> bin_inflation(angular_bins, 0.0);
    std::vector<double> bin_count(angular_bins, 0.0);
    std::vector<bool> bin_reachable(angular_bins, false);

    for (size_t i = 0; i < targets.nodes.size(); ++i) {
        uint32_t v = targets.nodes[i];
        if (dist_full[v] >= IncrementalSSSP::INF) continue;
        const double weight = targets.weights.empty() ? 1.0 : targets.weights[i];
        reachable_baseline += weight;
        uint32_t bin = targets.bins[i];

        if (dist_blocked[v] >= IncrementalSSSP::INF) {
            disconnected += weight;
        } else {
            double ratio = static_cast<double>(dist_blocked[v]) /
                           std::max(1.0, static_cast<double>(dist_full[v]));
            ratio = std::min(ratio, 6.0);
            total_inflation += weight * ratio;
            inflation_count += weight;
            bin_inflation[bin] += weight * ratio;
            bin_count[bin] += weight;
            bin_reachable[bin] = true;
        }
    }

    if (reachable_baseline == 0) {
        score.per_bin_inflation.resize(angular_bins, 0.0);
        return score;
    }

    score.disconnected_frac = disconnected / reachable_baseline;
    double avg_inflation = (inflation_count > 0) ? total_inflation / inflation_count : 1.0;
    score.distance_inflation = std::min(1.0, (avg_inflation - 1.0) / 5.0);

    for (size_t b = 0; b < targets.populated_by_sector.size(); ++b) {
        const auto& nodes = targets.populated_by_sector[b];
        bin_reachable[b] = std::any_of(nodes.begin(), nodes.end(), [&](uint32_t v) {
            return dist_blocked[v] < IncrementalSSSP::INF;
        });
    }
    uint32_t sectors_reachable = 0;
    for (uint32_t b = 0; b < angular_bins; ++b) {
        if (bin_reachable[b]) sectors_reachable++;
    }
    score.coverage_gap = 1.0 - static_cast<double>(sectors_reachable) / angular_bins;

    score.isolation_risk = targets.score_weights.disconnection * score.disconnected_frac +
                           targets.score_weights.distance_inflation * score.distance_inflation +
                           targets.score_weights.coverage_gap * score.coverage_gap;
    score.isolation_risk = std::clamp(score.isolation_risk, 0.0, 1.0);

    score.per_bin_inflation.resize(angular_bins, 0.0);
    for (uint32_t b = 0; b < angular_bins; ++b) {
        if (bin_count[b] > 0)
            score.per_bin_inflation[b] = (bin_inflation[b] / bin_count[b]) - 1.0;
    }

    return score;
}

void compute_level_stats(LocationKLevel& level) {
    if (level.run_values.empty()) return;
    auto sorted = level.run_values;
    std::sort(sorted.begin(), sorted.end());
    size_t n = sorted.size();

    double sum = 0.0;
    for (double v : sorted) sum += v;
    level.mean_isolation_risk = sum / n;

    double sq = 0.0;
    for (double v : sorted) sq += (v - level.mean_isolation_risk) * (v - level.mean_isolation_risk);
    level.std_isolation_risk = (n > 1) ? std::sqrt(sq / (n - 1)) : 0.0;

    level.p50 = sorted[n / 2];
    level.p90 = sorted[std::min(n - 1, n * 9 / 10)];
}

std::vector<double> run_single_trial(
    const LocalGraph& local,
    uint32_t source_local,
    const std::vector<SPEdge>& removal_order,
    uint32_t k_edges,
    const Targets& targets,
    const std::vector<std::vector<Weight>>* dist_full_precomputed = nullptr) {

    // Entries that share a pair of nodes close together, so they reopen only when the last one does.
    std::unordered_set<uint64_t> blocked;
    std::vector<bool> reopens(k_edges, false);
    for (uint32_t i = 0; i < k_edges; ++i)
        reopens[i] = blocked.insert(IncrementalSSSP::edge_key(
            removal_order[i].local_u, removal_order[i].local_v)).second;

    std::vector<uint32_t> sources = {source_local};
    std::unique_ptr<IncrementalSSSP> sssp_ptr;
    if (dist_full_precomputed)
        sssp_ptr = std::make_unique<IncrementalSSSP>(local, sources, blocked, *dist_full_precomputed);
    else
        sssp_ptr = std::make_unique<IncrementalSSSP>(local, sources, blocked);
    auto& sssp = *sssp_ptr;

    std::vector<double> curve(k_edges + 1);

    auto score = compute_isolation(sssp.dist_matrix()[0], sssp.dist_full_matrix()[0], targets);
    curve[0] = score.isolation_risk;

    for (uint32_t i = 0; i < k_edges; ++i) {
        uint32_t restore_idx = k_edges - 1 - i;
        const auto& e = removal_order[restore_idx];
        if (reopens[restore_idx]) sssp.restore_edge(e.local_u, e.local_v, e.weight);

        auto sc = compute_isolation(sssp.dist_matrix()[0], sssp.dist_full_matrix()[0], targets);
        curve[i + 1] = sc.isolation_risk;
    }

    return curve;
}

// Pick up to `count` candidates with probability proportional to weight, and set the weight each pick
// stands for so that the picks always add up to the candidates' total. Systematic sampling: lay the
// candidates end to end (in the given, already shuffled, order) and take evenly spaced points from a
// random start. With enough room for every candidate this is a full count with exact weights.
void sample_by_weight(const std::vector<uint32_t>& candidates, const std::vector<double>& weights,
                      uint32_t count, std::mt19937_64& rng, Targets& targets) {
    if (candidates.size() <= count) {
        targets.nodes = candidates;
        targets.weights = internal::select_node_weights(weights, candidates);
        return;
    }
    if (count == 0) return;
    double total = 0.0;
    for (uint32_t v : candidates) total += weights[v];
    const double step = total / count;
    double next = step * std::uniform_real_distribution<double>(0.0, 1.0)(rng);
    uint32_t taken = 0;
    double cumulative = 0.0;
    for (std::size_t i = 0; i < candidates.size() && taken < count; ++i) {
        cumulative += weights[candidates[i]];
        const bool last = i + 1 == candidates.size();  // rounding must not drop the final points
        uint32_t hits = 0;
        while (taken < count && (next < cumulative || last)) {
            ++hits;
            ++taken;
            next += step;
        }
        if (hits > 0) {
            targets.nodes.push_back(candidates[i]);
            targets.weights.push_back(hits * step);
        }
    }
}

IsolationWeights normalized(const IsolationWeights& w) {
    const double total = w.disconnection + w.distance_inflation + w.coverage_gap;
    return {w.disconnection / total, w.distance_inflation / total, w.coverage_gap / total};
}

}  // namespace

void IsolationWeights::validate() const {
    double total = 0.0;
    for (double w : {disconnection, distance_inflation, coverage_gap}) {
        if (!(w >= 0.0) || !std::isfinite(w))
            throw std::invalid_argument("isolation_weights must be finite and non-negative");
        total += w;
    }
    if (!(total > 0.0) || !std::isfinite(total))
        throw std::invalid_argument("isolation_weights must have a positive, finite total");
}

LocationFragilityResult location_fragility(
    const ArrayGraph& graph,
    const ContractionResult& ch,
    const LocationFragilityConfig& config) {

    LocationFragilityResult result;
    result.strategy_used = config.strategy;
    internal::check_node_weights(config.node_weights, graph.node_count(), "location_fragility");
    config.isolation_weights.validate();

    // Step 1: Find source node
    NodeID source = find_nearest_node(graph, config.center);
    if (source == INVALID_NODE) return result;

    // Step 2: Extract and simplify local subgraph
    auto polygon = circle_polygon(config.center, config.radius_meters * 1.1);
    auto sub = extract_subgraph(graph, polygon);
    if (!sub.graph || sub.graph->node_count() < 3) return result;

    // Degree-2 simplification for speed (92% reduction on real data).
    // Skip on small graphs where contraction would remove too much structure.
    SimplificationResult simplified;
    bool use_simplified = (sub.graph->node_count() > 500);
    if (use_simplified) {
        // emit_geometry=false: geometry is unused here (routing only), skip the cost.
        simplified = contract_degree2(*sub.graph, {}, {}, false);
        if (!simplified.graph || simplified.graph->node_count() < 10)
            use_simplified = false;
    }
    const ArrayGraph& analysis_graph = use_simplified ? *simplified.graph : *sub.graph;

    result.subgraph_nodes = analysis_graph.node_count();
    result.subgraph_edges = analysis_graph.edge_count();

    // Build local graph from simplified subgraph
    auto local = build_local_graph(analysis_graph);

    // Map: local node → original graph node (compose simplified → raw_sub → original)
    for (uint32_t i = 0; i < local.n_nodes; ++i) {
        NodeID id = local.local_to_original[i];  // = i (identity from build_local_graph)
        NodeID raw_sub_id = use_simplified ? simplified.new_to_original[id] : id;
        local.local_to_original[i] = sub.new_to_original[raw_sub_id];
    }

    // Find source in local coordinates
    uint32_t source_local = UINT32_MAX;
    for (uint32_t v = 0; v < local.n_nodes; ++v) {
        if (local.local_to_original[v] == source) { source_local = v; break; }
    }
    if (source_local == UINT32_MAX) {
        // Source was contracted away. Stand in the nearest surviving node on the same roads: one the
        // source can reach and return from. The nearest by distance alone may be on a fragment that
        // connects to nothing, which would score 0.
        auto src_coord = graph.node_coordinate(source);
        if (!src_coord) return result;
        // A source outside the radius is not in the subgraph; then distance alone has to do.
        std::vector<bool> out(sub.graph->node_count(), true), back = out;
        if (auto it = sub.original_to_new.find(source); it != sub.original_to_new.end()) {
            out = reachable_from(*sub.graph, it->second, false);
            back = reachable_from(*sub.graph, it->second, true);
        }
        // Only a source on a one-way stretch it cannot return to needs the second pass.
        for (const bool round_trip : {true, false}) {
            double best = std::numeric_limits<double>::infinity();
            for (uint32_t v = 0; v < local.n_nodes; ++v) {
                const NodeID in_sub = use_simplified ? simplified.new_to_original[v] : v;
                if (!out[in_sub] || (round_trip && !back[in_sub])) continue;
                auto c = graph.node_coordinate(local.local_to_original[v]);
                if (!c) continue;
                double d = haversine_meters(*src_coord, *c);
                if (d < best) { best = d; source_local = v; }
            }
            if (source_local != UINT32_MAX) break;
        }
    }
    if (source_local == UINT32_MAX) return result;

    // Step 3: CH distances from source to all local nodes
    CHQuery chq(ch);
    std::vector<Weight> ch_dist_local(local.n_nodes, IncrementalSSSP::INF);
    uint32_t reachable = 0;
    for (uint32_t v = 0; v < local.n_nodes; ++v) {
        Weight d = chq.distance(source, local.local_to_original[v]);
        ch_dist_local[v] = d;
        if (d < IncrementalSSSP::INF) reachable++;
    }
    result.reachable_nodes = reachable;
    if (reachable < 2) return result;

    // Step 4: Sample target nodes for scoring
    std::vector<uint32_t> reachable_nodes;
    for (uint32_t v = 0; v < local.n_nodes; ++v) {
        if (ch_dist_local[v] < IncrementalSSSP::INF && v != source_local)
            reachable_nodes.push_back(v);
    }

    std::mt19937_64 sample_rng(config.seed);
    std::shuffle(reachable_nodes.begin(), reachable_nodes.end(), sample_rng);
    Targets targets;
    targets.angular_bins = config.angular_bins;
    targets.score_weights = normalized(config.isolation_weights);
    if (config.node_weights.empty()) {
        uint32_t sample_count = std::min(config.sample_count,
                                          static_cast<uint32_t>(reachable_nodes.size()));
        targets.nodes.assign(reachable_nodes.begin(), reachable_nodes.begin() + sample_count);
    } else {
        // People at the source node are not among those it can lose touch with, just as the source
        // is never a target in the unweighted score.
        auto weights = internal::select_node_weights(config.node_weights, sub.new_to_original);
        if (auto it = sub.original_to_new.find(source); it != sub.original_to_new.end())
            weights[it->second] = 0.0;
        // Contracted nodes hand their people to the nearest surviving one, which may be the source.
        if (use_simplified)
            weights = carry_node_weights(*sub.graph, simplified.new_to_original, weights);
        targets.at_source = weights[source_local];

        std::erase_if(reachable_nodes, [&](uint32_t v) { return !(weights[v] > 0.0); });
        if (reachable_nodes.empty()) return result;  // nobody within reach to be cut off from
        sample_by_weight(reachable_nodes, weights, config.sample_count, sample_rng, targets);
    }

    // Assign angular bins to sampled nodes
    double bin_width = 2.0 * PI / config.angular_bins;
    const auto sector_of = [&](uint32_t v) -> uint32_t {
        auto coord = graph.node_coordinate(local.local_to_original[v]);
        if (!coord) return 0;
        double b = bearing(config.center, *coord);
        return static_cast<uint32_t>(b / bin_width) % config.angular_bins;
    };
    targets.bins.reserve(targets.nodes.size());
    for (uint32_t v : targets.nodes) targets.bins.push_back(sector_of(v));
    if (!config.node_weights.empty()) {
        targets.populated_by_sector.resize(config.angular_bins);
        for (uint32_t v : reachable_nodes) targets.populated_by_sector[sector_of(v)].push_back(v);
    }

    // Step 5: Identify shortest-path edges
    auto sp_edges = find_sp_edges(local, ch_dist_local);
    result.sp_edges_total = static_cast<uint32_t>(sp_edges.size());
    if (sp_edges.empty()) return result;

    // Step 6: Determine k_edges
    uint32_t k_edges = static_cast<uint32_t>(
        std::ceil(config.removal_fraction * sp_edges.size()));
    k_edges = std::min(k_edges, static_cast<uint32_t>(sp_edges.size()));
    if (k_edges == 0) k_edges = 1;
    result.sp_edges_removed = k_edges;

    // Step 7: Precompute unblocked distances once (shared by all strategies)
    std::vector<uint32_t> sources_vec = {source_local};
    std::unordered_set<uint64_t> empty_blocked;
    IncrementalSSSP baseline_sssp(local, sources_vec, empty_blocked);
    auto dist_full_shared = baseline_sssp.dist_full_matrix();

    // Step 8: Strategy dispatch
    if (config.strategy == SelectionStrategy::MONTE_CARLO) {
        uint32_t mc_runs = config.monte_carlo_runs;
        result.curve.resize(k_edges + 1);
        for (uint32_t k = 0; k <= k_edges; ++k) {
            result.curve[k].k = k_edges - k;
            result.curve[k].run_values.reserve(mc_runs);
        }

        #pragma omp parallel for schedule(dynamic) if(mc_runs > 2)
        for (int run = 0; run < static_cast<int>(mc_runs); ++run) {
            std::mt19937_64 rng(config.seed + run);
            auto shuffled = sp_edges;
            std::shuffle(shuffled.begin(), shuffled.end(), rng);

            auto trial_curve = run_single_trial(
                local, source_local, shuffled, k_edges, targets, &dist_full_shared);

            #pragma omp critical
            {
                for (uint32_t i = 0; i <= k_edges; ++i)
                    result.curve[i].run_values.push_back(trial_curve[i]);
            }
        }

        for (auto& level : result.curve) compute_level_stats(level);

    } else if (config.strategy == SelectionStrategy::GREEDY_BETWEENNESS) {
        BetweennessConfig bc;
        bc.sample_sources = config.betweenness_samples;
        bc.seed = config.seed;
        auto bet = edge_betweenness(analysis_graph, bc);

        struct ScoredEdge { SPEdge edge; double betweenness; };
        std::vector<ScoredEdge> scored;
        for (const auto& spe : sp_edges) {
            double b = 0.0;
            auto nbrs = analysis_graph.outgoing_targets(spe.local_u);
            for (size_t i = 0; i < nbrs.size(); ++i) {
                if (nbrs[i] == spe.local_v) {
                    uint32_t edge_idx = analysis_graph.raw_offsets()[spe.local_u] + i;
                    if (edge_idx < bet.edge_scores.size()) b = bet.edge_scores[edge_idx];
                    break;
                }
            }
            scored.push_back({spe, b});
        }

        std::sort(scored.begin(), scored.end(),
                  [](const ScoredEdge& a, const ScoredEdge& b) { return a.betweenness > b.betweenness; });

        std::vector<SPEdge> removal_order;
        for (uint32_t i = 0; i < k_edges && i < scored.size(); ++i) {
            removal_order.push_back(scored[i].edge);
            result.removal_sequence.push_back({scored[i].edge.orig_u, scored[i].edge.orig_v});
        }

        auto trial_curve = run_single_trial(
            local, source_local, removal_order, k_edges, targets, &dist_full_shared);

        result.curve.resize(k_edges + 1);
        for (uint32_t i = 0; i <= k_edges; ++i) {
            result.curve[i].k = k_edges - i;
            result.curve[i].mean_isolation_risk = trial_curve[i];
            result.curve[i].run_values = {trial_curve[i]};
        }

    } else {
        // Greedy Fragility
        std::unordered_set<uint64_t> blocked;
        std::vector<SPEdge> remaining = sp_edges;

        // Like the other strategies, the curve runs from maximum removal back to the intact network.
        const auto record = [&](uint32_t k, double risk) {
            auto& level = result.curve[k_edges - k];
            level.k = k;
            level.mean_isolation_risk = risk;
            level.run_values = {risk};
        };
        result.curve.resize(k_edges + 1);
        record(0, compute_isolation(dist_full_shared[0], dist_full_shared[0], targets).isolation_risk);

        for (uint32_t k = 1; k <= k_edges; ++k) {
            double best_risk = -1.0;
            size_t best_idx = 0;

            #pragma omp parallel for schedule(dynamic) if(remaining.size() > 8)
            for (int i = 0; i < static_cast<int>(remaining.size()); ++i) {
                auto trial_blocked = blocked;
                trial_blocked.insert(IncrementalSSSP::edge_key(
                    remaining[i].local_u, remaining[i].local_v));

                IncrementalSSSP sssp(local, sources_vec, trial_blocked, dist_full_shared);

                auto score = compute_isolation(sssp.dist_matrix()[0], sssp.dist_full_matrix()[0],
                                               targets);

                #pragma omp critical
                {
                    if (score.isolation_risk > best_risk) {
                        best_risk = score.isolation_risk;
                        best_idx = i;
                    }
                }
            }

            blocked.insert(IncrementalSSSP::edge_key(
                remaining[best_idx].local_u, remaining[best_idx].local_v));
            result.removal_sequence.push_back({remaining[best_idx].orig_u, remaining[best_idx].orig_v});

            record(k, best_risk);

            remaining.erase(remaining.begin() + best_idx);
        }
    }

    // Step 9: Summary metrics
    if (!result.curve.empty()) {
        result.isolation_risk = result.curve[0].mean_isolation_risk;
        result.baseline_isolation_risk = result.curve.back().mean_isolation_risk;

        double auc = 0.0;
        for (const auto& level : result.curve) auc += level.mean_isolation_risk;
        result.auc_normalized = auc / result.curve.size();
    }

    // Step 10: Directional analysis at maximum removal
    {
        std::unordered_set<uint64_t> max_blocked;
        if (config.strategy == SelectionStrategy::MONTE_CARLO) {
            std::mt19937_64 rng(config.seed);
            auto shuffled = sp_edges;
            std::shuffle(shuffled.begin(), shuffled.end(), rng);
            for (uint32_t i = 0; i < k_edges; ++i)
                max_blocked.insert(IncrementalSSSP::edge_key(shuffled[i].local_u, shuffled[i].local_v));
        } else {
            for (const auto& spe : sp_edges) {
                for (const auto& [ru, rv] : result.removal_sequence) {
                    if (spe.orig_u == ru && spe.orig_v == rv) {
                        max_blocked.insert(IncrementalSSSP::edge_key(spe.local_u, spe.local_v));
                        break;
                    }
                }
            }
        }

        IncrementalSSSP sssp(local, sources_vec, max_blocked, dist_full_shared);
        auto score = compute_isolation(sssp.dist_matrix()[0], sssp.dist_full_matrix()[0], targets);

        result.directional_coverage = 1.0 - score.coverage_gap;
        result.directional_fragility = score.per_bin_inflation;

        double total_frag = 0.0;
        for (double f : result.directional_fragility) total_frag += f;
        if (total_frag > 0.0) {
            double hhi = 0.0;
            for (double f : result.directional_fragility) {
                double share = f / total_frag;
                hhi += share * share;
            }
            result.directional_asymmetry = hhi;
        }
    }

    return result;
}

}  // namespace gravel
