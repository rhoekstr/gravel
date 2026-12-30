#include "gravel/analysis/failure_sampler.h"

#include <algorithm>
#include <numeric>
#include <random>
#include <stdexcept>
#include <tuple>
#include <utility>

namespace gravel {

namespace {

// Pair each directed edge with the reverse edge of the same road, if it has one.
std::vector<EdgeID> match_twins(const std::vector<NodeID>& sources,
                                const std::vector<NodeID>& targets,
                                const std::vector<Weight>& weights,
                                const std::vector<double>& prob) {
    const auto m = static_cast<EdgeID>(targets.size());
    std::vector<EdgeID> twin(m, FailureSampler::NO_TWIN);

    const auto group_of = [&](EdgeID e) {
        return std::pair(std::min(sources[e], targets[e]), std::max(sources[e], targets[e]));
    };
    std::vector<EdgeID> order(m);
    std::iota(order.begin(), order.end(), EdgeID{0});
    std::sort(order.begin(), order.end(), [&](EdgeID a, EdgeID b) {
        return std::tuple(group_of(a), weights[a], prob[a], a) <
               std::tuple(group_of(b), weights[b], prob[b], b);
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
                twin[a] = b;
                twin[b] = a;
                ++i;
                ++j;
            }
        }
        const auto paired = [&](EdgeID e) { return twin[e] != FailureSampler::NO_TWIN; };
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
        match([&](EdgeID e) { return std::pair(weights[e], prob[e]); });
        match([&](EdgeID e) { return weights[e]; });
        // The directions take different times. Equal probabilities next, then whatever is left.
        const auto sort_by = [&](auto key) {
            const auto less = [&](EdgeID a, EdgeID b) { return key(a) < key(b); };
            std::sort(forward.begin(), forward.end(), less);
            std::sort(reverse.begin(), reverse.end(), less);
        };
        sort_by([&](EdgeID e) { return std::tuple(prob[e], weights[e], e); });
        match([&](EdgeID e) { return prob[e]; });
        sort_by([&](EdgeID e) { return std::tuple(weights[e], prob[e], e); });
        match([](EdgeID) { return 0; });
    }
    return twin;
}

}  // namespace

FailureSampler::FailureSampler(const ArrayGraph& graph, std::vector<double> edge_probabilities,
                               bool pair_directions)
    : prob_(std::move(edge_probabilities)) {
    const EdgeID m = graph.edge_count();
    if (prob_.size() != static_cast<std::size_t>(m)) {
        throw std::invalid_argument(
            "FailureSampler: edge_probabilities length must equal edge_count");
    }
    // NaN never fails, and must not reach the sort in match_twins.
    for (double& p : prob_) p = p > 0.0 ? std::min(p, 1.0) : 0.0;
    if (!pair_directions) return;

    const auto& offsets = graph.raw_offsets();
    std::vector<NodeID> sources(m);
    for (NodeID u = 0; u + 1 < offsets.size(); ++u)
        std::fill(sources.begin() + offsets[u], sources.begin() + offsets[u + 1], u);
    twin_ = match_twins(sources, graph.raw_targets(), graph.raw_weights(), prob_);

    // Each edge keeps drawing its own random number, so one-way roads see the same stream as with
    // pairing off. The first twin that draws decides for both.
    road_prob_.resize(m);
    decides_.resize(m);
    for (EdgeID e = 0; e < m; ++e) {
        const EdgeID t = twin_[e];
        road_prob_[e] = t == NO_TWIN ? prob_[e] : std::max(prob_[e], prob_[t]);
        decides_[e] = prob_[e] > 0.0 && (t == NO_TWIN || e < t || !(prob_[t] > 0.0));
    }
}

void FailureSampler::draw(uint64_t seed, std::vector<EdgeID>& failed) const {
    failed.clear();
    std::mt19937_64 rng(seed);
    std::uniform_real_distribution<double> unif(0.0, 1.0);
    for (EdgeID e = 0; e < edge_count(); ++e) {
        if (!(prob_[e] > 0.0)) continue;
        const double draw = unif(rng);
        if (twin_.empty()) {
            if (draw < prob_[e]) failed.push_back(e);
        } else if (decides_[e] && draw < road_prob_[e]) {
            failed.push_back(e);
            if (twin_[e] != NO_TWIN) failed.push_back(twin_[e]);
        }
    }
}

std::vector<EdgeID> FailureSampler::draw(uint64_t seed) const {
    std::vector<EdgeID> failed;
    draw(seed, failed);
    return failed;
}

}  // namespace gravel
