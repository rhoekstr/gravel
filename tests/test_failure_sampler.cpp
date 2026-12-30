#include <catch2/catch_test_macros.hpp>
#include <catch2/matchers/catch_matchers_floating_point.hpp>

#include "gravel/analysis/failure_sampler.h"
#include "gravel/analysis/stochastic_fragility.h"
#include "gravel/ch/contraction.h"
#include "gravel/ch/shortcut_index.h"
#include "gravel/validation/synthetic_graphs.h"

#include <algorithm>
#include <limits>
#include <random>
#include <stdexcept>
#include <vector>

using namespace gravel;
using Catch::Matchers::WithinAbs;

TEST_CASE("FailureSampler: matches stochastic_fragility run for run", "[failure_sampler]") {
    const auto graph = make_grid_graph(8, 8);
    const auto ch = build_ch(*graph);
    const ShortcutIndex idx(ch);
    std::mt19937_64 rng(3);
    std::uniform_real_distribution<double> unif(0.0, 0.6);
    std::vector<double> p(graph->edge_count());
    for (auto& v : p) v = unif(rng) - 0.1;  // some below zero: those never fail

    for (const bool pair : {true, false}) {
        StochasticFragilityConfig cfg;
        cfg.monte_carlo_runs = 25;
        cfg.seed = 11;
        cfg.pair_directions = pair;
        const auto want = stochastic_fragility(*graph, ch, idx, p, cfg).edge_failure_frequency;

        const FailureSampler sampler(*graph, p, pair);
        std::vector<int> count(p.size(), 0);
        std::vector<EdgeID> failed;
        for (uint64_t r = 0; r < 25; ++r) {
            sampler.draw(cfg.seed + r + 1, failed);
            for (EdgeID e : failed) ++count[e];
        }
        for (std::size_t e = 0; e < p.size(); ++e) CHECK(count[e] / 25.0 == want[e]);
    }
}

TEST_CASE("FailureSampler: equal probabilities pair when the directions take different times",
          "[failure_sampler]") {
    // Two roads 0-1 that take 600 one way and 300 the other. CSR: 0->1, 0->1, 1->0, 1->0.
    const ArrayGraph g(2, std::vector<Edge>{{0, 1, 600}, {0, 1, 600}, {1, 0, 300}, {1, 0, 400}});
    CHECK(FailureSampler(g, {0, 1, 1, 0}).twins() == std::vector<EdgeID>{3, 2, 1, 0});
    CHECK(FailureSampler(g, {1, 0, 1, 0}).twins() == std::vector<EdgeID>{2, 3, 0, 1});
    CHECK(FailureSampler(g, {0, 0, 0, 0}).twins() == std::vector<EdgeID>{2, 3, 0, 1});
}

TEST_CASE("FailureSampler: twins are mutual and join opposite ends", "[failure_sampler]") {
    // Two-way 0-1, one-way 1->2, a self-loop on 2, and parallel two-way roads 2-3.
    const ArrayGraph g(4, {{0, 1, 1.0}, {1, 0, 1.0}, {1, 2, 1.0}, {2, 2, 1.0}, {2, 3, 1.0},
                           {2, 3, 7.0}, {3, 2, 7.0}, {3, 2, 1.0}});
    const FailureSampler sampler(g, std::vector<double>(8, 1.0));
    const auto none = FailureSampler::NO_TWIN;
    CHECK(sampler.twins() == std::vector<EdgeID>{1, 0, none, none, 7, 6, 5, 4});
    CHECK(sampler.edge_count() == 8);

    auto failed = sampler.draw(1);  // certain failure: every edge, each listed once
    std::sort(failed.begin(), failed.end());
    CHECK(failed == std::vector<EdgeID>{0, 1, 2, 3, 4, 5, 6, 7});
    CHECK(FailureSampler(g, std::vector<double>(8, 1.0), false).twins().empty());
}

TEST_CASE("FailureSampler: probabilities out of range", "[failure_sampler]") {
    const ArrayGraph g(4, {{0, 1, 1.0}, {1, 2, 1.0}, {2, 3, 1.0}, {3, 0, 1.0}});
    const double nan = std::numeric_limits<double>::quiet_NaN();
    const FailureSampler sampler(g, {nan, -1.0, 2.0, 0.0});
    for (uint64_t seed = 0; seed < 100; ++seed)
        CHECK(sampler.draw(seed) == std::vector<EdgeID>{2});
    CHECK_THROWS_AS(FailureSampler(g, {0.5}), std::invalid_argument);
}

TEST_CASE("FailureSampler: a seed repeats, seeds differ, rates hold", "[failure_sampler]") {
    const auto graph = make_grid_graph(10, 10);
    const FailureSampler sampler(*graph, std::vector<double>(graph->edge_count(), 0.2));
    CHECK(sampler.draw(5) == sampler.draw(5));
    CHECK(sampler.draw(5) != sampler.draw(6));
    std::vector<EdgeID> failed = {99};  // stale contents are discarded
    double total = 0.0;
    for (uint64_t seed = 0; seed < 500; ++seed) {
        sampler.draw(seed, failed);
        total += static_cast<double>(failed.size());
    }
    // 90,000 road-draws: standard error is about 0.0013.
    CHECK_THAT(total / 500.0 / graph->edge_count(), WithinAbs(0.2, 0.006));
}

TEST_CASE("FailureSampler: empty graph", "[failure_sampler]") {
    const ArrayGraph g(0, {});
    CHECK(FailureSampler(g, {}).draw(1).empty());
}
