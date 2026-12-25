#include "gravel/analysis/stochastic_fragility.h"

#include "gravel/ch/ch_query.h"
#include "gravel/ch/blocked_ch_query.h"

#include <algorithm>
#include <cmath>
#include <limits>
#include <numeric>
#include <random>
#include <stdexcept>
#include <tuple>

#ifdef _OPENMP
#include <omp.h>
#endif

namespace gravel {

namespace {

// Build probe O-D pairs and their intact-network baseline distances. Only pairs
// reachable in the intact graph are kept (infinite-baseline pairs are dropped).
void build_probes(const ArrayGraph& graph, const ContractionResult& ch,
                  const StochasticFragilityConfig& config,
                  std::vector<std::pair<NodeID, NodeID>>& pairs,
                  std::vector<Weight>& baseline) {
    CHQuery query(ch);
    const NodeID n = graph.node_count();
    if (n == 0) return;

    auto add_pair = [&](NodeID s, NodeID t) {
        if (s == t || s >= n || t >= n) return;
        Weight d = query.distance(s, t);
        if (d < INF_WEIGHT && d > 0.0) {
            pairs.push_back({s, t});
            baseline.push_back(d);
        }
    };

    if (config.target == StochasticTarget::INTER_REGION) {
        for (const auto& [s, t] : config.od_pairs) add_pair(s, t);
        return;
    }

    std::mt19937_64 rng(config.seed);
    std::uniform_int_distribution<NodeID> node_dist(0, n - 1);
    const std::size_t want = config.od_sample_count;
    const int max_attempts = static_cast<int>(want) * 40 + 100;

    if (config.target == StochasticTarget::LOCATION_ISOLATION) {
        NodeID center = (config.center != INVALID_NODE && config.center < n)
                            ? config.center : 0;
        for (int a = 0; a < max_attempts && pairs.size() < want; ++a)
            add_pair(center, node_dist(rng));
    } else {  // OD_DISTANCE_INFLATION
        for (int a = 0; a < max_attempts && pairs.size() < want; ++a)
            add_pair(node_dist(rng), node_dist(rng));
    }
}

// The roads of a graph: each directed edge with its reverse twin, if it has one.
struct RoadPairs {
    static constexpr EdgeID NO_TWIN = std::numeric_limits<EdgeID>::max();
    std::vector<EdgeID> twin;    // reverse edge of the same road, or NO_TWIN
    std::vector<double> prob;    // the road's failure probability (the larger of the twins')
    std::vector<char> decides;   // does this edge's random draw settle the road?
};

RoadPairs pair_directions(const std::vector<NodeID>& sources, const std::vector<NodeID>& targets,
                          const std::vector<Weight>& weights, const std::vector<double>& prob) {
    const auto m = static_cast<EdgeID>(targets.size());
    RoadPairs roads;
    roads.twin.assign(m, RoadPairs::NO_TWIN);

    // NaN never fails, and must not reach the sort below.
    const auto p_of = [&](EdgeID e) { return prob[e] > 0.0 ? prob[e] : 0.0; };
    const auto group_of = [&](EdgeID e) {
        return std::pair(std::min(sources[e], targets[e]), std::max(sources[e], targets[e]));
    };
    std::vector<EdgeID> order(m);
    std::iota(order.begin(), order.end(), EdgeID{0});
    std::sort(order.begin(), order.end(), [&](EdgeID a, EdgeID b) {
        return std::tuple(group_of(a), weights[a], p_of(a), a) <
               std::tuple(group_of(b), weights[b], p_of(b), b);
    });

    // Walk two sorted lists of unpaired edges and pair the ones whose keys are equal.
    std::vector<EdgeID> forward, reverse;
    const auto match = [&](auto key) {
        std::size_t i = 0, j = 0;
        while (i < forward.size() && j < reverse.size()) {
            const EdgeID a = forward[i], b = reverse[j];
            if (key(a) < key(b)) {
                ++i;
            } else if (key(b) < key(a)) {
                ++j;
            } else {
                roads.twin[a] = b;
                roads.twin[b] = a;
                ++i;
                ++j;
            }
        }
        const auto paired = [&](EdgeID e) { return roads.twin[e] != RoadPairs::NO_TWIN; };
        std::erase_if(forward, paired);
        std::erase_if(reverse, paired);
    };
    for (std::size_t begin = 0, end; begin < order.size(); begin = end) {
        const auto group = group_of(order[begin]);
        forward.clear();
        reverse.clear();
        for (end = begin; end < order.size() && group_of(order[end]) == group; ++end) {
            const EdgeID e = order[end];
            if (sources[e] == targets[e]) continue;  // a self-loop is its own road
            (sources[e] < targets[e] ? forward : reverse).push_back(e);
        }
        match([&](EdgeID e) { return std::pair(weights[e], p_of(e)); });
        match([&](EdgeID e) { return weights[e]; });
        match([](EdgeID) { return 0; });
    }

    // Each edge keeps drawing its own random number, so one-way roads see the same stream as with
    // pairing off. The first twin that draws decides for both.
    roads.prob.resize(m);
    roads.decides.resize(m);
    for (EdgeID e = 0; e < m; ++e) {
        const EdgeID t = roads.twin[e];
        roads.prob[e] = t == RoadPairs::NO_TWIN ? p_of(e) : std::max(p_of(e), p_of(t));
        roads.decides[e] =
            p_of(e) > 0.0 && (t == RoadPairs::NO_TWIN || e < t || !(p_of(t) > 0.0));
    }
    return roads;
}

}  // namespace

StochasticFragilityResult stochastic_fragility(
    const ArrayGraph& graph, const ContractionResult& ch, const ShortcutIndex& idx,
    const std::vector<double>& edge_probabilities,
    const StochasticFragilityConfig& config) {

    const EdgeID m = graph.edge_count();
    if (edge_probabilities.size() != static_cast<std::size_t>(m)) {
        throw std::invalid_argument(
            "stochastic_fragility: edge_probabilities length must equal edge_count");
    }

    StochasticFragilityResult result;

    // Per-edge source node, for turning a failed edge index into a blocked (u,v) edge.
    const auto& offsets = graph.raw_offsets();
    const auto& targets = graph.raw_targets();
    std::vector<NodeID> src_of_edge(m);
    for (NodeID u = 0; u + 1 < offsets.size(); ++u)
        for (uint32_t e = offsets[u]; e < offsets[u + 1]; ++e)
            src_of_edge[e] = u;

    std::vector<std::pair<NodeID, NodeID>> pairs;
    std::vector<Weight> baseline;
    build_probes(graph, ch, config, pairs, baseline);
    result.probe_pairs = static_cast<uint32_t>(pairs.size());
    if (pairs.empty()) return result;

    const int runs = static_cast<int>(config.monte_carlo_runs);
    if (runs <= 0) return result;
    result.run_values.assign(runs, 0.0);
    result.run_disconnected.assign(runs, 0.0);

    std::vector<double> prob(edge_probabilities);
    for (auto& p : prob) p = std::clamp(p, 0.0, 1.0);

    RoadPairs roads;
    if (config.pair_directions)
        roads = pair_directions(src_of_edge, targets, graph.raw_weights(), prob);

    // Per-edge failure counts, summed across runs. Integer addition is associative, so the
    // thread-local → shared reduction below is thread-count invariant.
    std::vector<uint64_t> total_fail(m, 0);

    #pragma omp parallel if(runs > 2)
    {
        BlockedCHQuery blocked(ch, idx, graph);
        std::vector<std::pair<NodeID, NodeID>> failed;
        std::vector<EdgeID> failed_edges;  // pair_directions only
        std::vector<uint64_t> local_fail(m, 0);

        #pragma omp for schedule(dynamic)
        for (int r = 0; r < runs; ++r) {
            // run r uses a distinct seed → per-run reproducibility, order-independent.
            std::mt19937_64 rng(config.seed + static_cast<uint64_t>(r) + 1);
            std::uniform_real_distribution<double> unif(0.0, 1.0);
            failed.clear();
            failed_edges.clear();
            if (config.pair_directions) {
                for (EdgeID e = 0; e < m; ++e) {
                    if (!(prob[e] > 0.0)) continue;
                    const double draw = unif(rng);
                    if (!roads.decides[e] || draw >= roads.prob[e]) continue;
                    for (EdgeID side : {e, roads.twin[e]}) {
                        if (side == RoadPairs::NO_TWIN) continue;
                        failed_edges.push_back(side);
                        ++local_fail[side];
                    }
                }
            } else {
                for (EdgeID e = 0; e < m; ++e)
                    if (prob[e] > 0.0 && unif(rng) < prob[e]) {
                        failed.push_back({src_of_edge[e], targets[e]});
                        ++local_fail[e];
                    }
            }

            double sum_infl = 0.0;
            int connected = 0, disconnected = 0;
            for (std::size_t i = 0; i < pairs.size(); ++i) {
                const auto [s, t] = pairs[i];
                Weight d = config.pair_directions
                               ? blocked.distance_blocking_edges(s, t, failed_edges)
                               : blocked.distance_blocking(s, t, failed);
                if (d < INF_WEIGHT) {
                    sum_infl += d / baseline[i];
                    ++connected;
                } else {
                    ++disconnected;
                }
            }
            // No probe pair survived: infinite inflation, not zero (which would rank the worst
            // outcome below an intact network).
            result.run_values[r] = connected > 0
                                       ? sum_infl / connected
                                       : std::numeric_limits<double>::infinity();
            result.run_disconnected[r] =
                static_cast<double>(disconnected) / static_cast<double>(pairs.size());
        }

        #pragma omp critical
        for (EdgeID e = 0; e < m; ++e) total_fail[e] += local_fail[e];
    }

    // Per-edge empirical failure probability (CSR order) — for visualization / mapping.
    result.edge_failure_frequency.assign(m, 0.0);
    for (EdgeID e = 0; e < m; ++e)
        result.edge_failure_frequency[e] =
            static_cast<double>(total_fail[e]) / static_cast<double>(runs);

    // Aggregate on a sorted copy → statistics are thread-count invariant.
    result.runs = static_cast<uint32_t>(runs);
    std::vector<double> sorted = result.run_values;
    std::sort(sorted.begin(), sorted.end());
    const std::size_t nr = sorted.size();

    // Severed runs are infinite, so they sort last: [begin, finite_end) is the finite part.
    // mean/std_dev describe the finite runs; percentiles and exceedance use every run.
    const auto finite_end = std::lower_bound(sorted.begin(), sorted.end(),
                                             std::numeric_limits<double>::infinity());
    const auto nf = static_cast<std::size_t>(finite_end - sorted.begin());
    result.severed_run_fraction = static_cast<double>(nr - nf) / static_cast<double>(nr);
    if (nf == 0) {
        result.mean = std::numeric_limits<double>::infinity();
    } else {
        result.mean = std::accumulate(sorted.begin(), finite_end, 0.0) / static_cast<double>(nf);
        double sq = 0.0;
        for (auto it = sorted.begin(); it != finite_end; ++it)
            sq += (*it - result.mean) * (*it - result.mean);
        result.std_dev = nf > 1 ? std::sqrt(sq / static_cast<double>(nf - 1)) : 0.0;
    }
    result.p50 = sorted[nr / 2];
    result.p90 = sorted[std::min(nr - 1, nr * 9 / 10)];
    result.p99 = sorted[std::min(nr - 1, nr * 99 / 100)];

    const double disc_sum = std::accumulate(result.run_disconnected.begin(),
                                            result.run_disconnected.end(), 0.0);
    result.mean_disconnected_fraction = disc_sum / static_cast<double>(nr);

    result.exceedance.reserve(config.exceedance_thresholds.size());
    for (double thr : config.exceedance_thresholds) {
        int cnt = 0;
        for (double v : result.run_values) if (v > thr) ++cnt;
        result.exceedance.push_back(static_cast<double>(cnt) / static_cast<double>(nr));
    }

    return result;
}

}  // namespace gravel
