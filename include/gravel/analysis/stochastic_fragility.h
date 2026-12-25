/// @file stochastic_fragility.h
/// @brief Fragility as a distribution under stochastic per-edge failures.
///
/// Point-estimate fragility answers "what if exactly these edges fail?" Stochastic
/// fragility answers "given each edge fails with probability p_e, what is the
/// *distribution* of network degradation?" — yielding a covariate with uncertainty
/// bounds rather than a single number.
///
/// Each Monte Carlo realization samples a failure set (edge e fails with probability
/// edge_probabilities[e], CSR edge order), then measures distance inflation and
/// disconnection across a set of probe O-D pairs. The three targets differ only in how
/// the probe pairs are chosen; the measurement and aggregation are shared.
///
/// The per-edge probabilities are an input array — the derivation (hazard footprint,
/// bridge/flood exposure, floodplain intersection) lives in geo/Python, keeping the
/// DAG intact. Uses BlockedCHQuery (no CH rebuild); parallel over runs; seeded with an
/// ordered reduction so reported statistics are thread-count invariant.

#pragma once
#include "gravel/core/array_graph.h"
#include "gravel/ch/contraction.h"
#include "gravel/ch/shortcut_index.h"
#include <cstdint>
#include <utility>
#include <vector>

namespace gravel {

/// How the probe O-D pairs are chosen (the only thing that differs between targets).
enum class StochasticTarget {
    OD_DISTANCE_INFLATION,  ///< Random reachable O-D pairs (default; general covariate).
    LOCATION_ISOLATION,     ///< Pairs from `center` to sampled targets (a place's isolation).
    INTER_REGION,           ///< Use the explicit `od_pairs` (e.g. region-centroid pairs).
};

struct StochasticFragilityConfig {
    uint32_t monte_carlo_runs = 100;  ///< Realizations; run i uses seed + i.
    uint64_t seed = 42;
    StochasticTarget target = StochasticTarget::OD_DISTANCE_INFLATION;

    uint32_t od_sample_count = 50;    ///< Probe-pair count for OD / LOCATION targets.
    NodeID center = INVALID_NODE;     ///< LOCATION_ISOLATION source node.
    std::vector<std::pair<NodeID, NodeID>> od_pairs;  ///< INTER_REGION / explicit pairs.

    /// Inflation-ratio thresholds for the exceedance curve (P(mean inflation > t)).
    std::vector<double> exceedance_thresholds = {1.5, 2.0, 3.0};

    /// Fail the two directions of a road together (default). Each edge is paired with at most one
    /// reverse twin and the pair fails as a unit, with the larger of the two probabilities. Twins are
    /// matched edge by edge, first on equal weight and probability, then on equal weight, then in
    /// weight order, so two parallel roads between the same nodes stay two independent roads; a
    /// failed one closes only itself, and traffic can still use the other. Two separate one-way roads
    /// running in opposite directions between the same two nodes cannot be told apart from a two-way
    /// road and are paired.
    ///
    /// Off, every directed edge fails on its own, so at p = 0.3 a two-way road closes completely in
    /// only 9% of runs, and a failed edge closes every parallel edge in its direction. An edge with
    /// no reverse twin fails the same way in either mode, run for run. Turn it off for networks
    /// whose two directions are separate things, such as flights.
    bool pair_directions = true;
};

struct StochasticFragilityResult {
    /// Per-run mean distance inflation over the probe pairs still *connected* in that run. A run
    /// that severs every probe pair has infinite inflation.
    ///
    /// `mean` / `std_dev` cover only the runs with a surviving pair (`mean` is infinite if there
    /// are none). The percentiles cover every run, so they are infinite once enough runs are
    /// severed. Read `mean` together with `mean_disconnected_fraction`: pairs that were cut do not
    /// contribute to it.
    double mean = 0.0;
    double std_dev = 0.0;
    double p50 = 0.0, p90 = 0.0, p99 = 0.0;

    /// Fraction of runs in which every probe pair was disconnected.
    double severed_run_fraction = 0.0;

    /// Mean over runs of the fraction of probe pairs left disconnected by the failures.
    double mean_disconnected_fraction = 0.0;

    /// Aligned with config.exceedance_thresholds: fraction of runs whose mean inflation
    /// exceeded each threshold. Fully severed runs exceed every threshold.
    std::vector<double> exceedance;

    /// Per-run mean inflation (run order — deterministic; infinite for a fully severed run) and
    /// per-run disconnected fraction.
    std::vector<double> run_values;
    std::vector<double> run_disconnected;

    /// Per-edge failure frequency (fraction of runs in which the edge failed), in CSR edge
    /// order (length == edge_count). Thread-count invariant (integer counts, then divided by
    /// runs). Feeds visualization: colour edges by empirical P(fail). Empty if runs == 0.
    std::vector<double> edge_failure_frequency;

    uint32_t runs = 0;
    uint32_t probe_pairs = 0;
};

/// Monte Carlo fragility under per-edge failures. Roads fail independently of each other; the two
/// directions of a road fail together unless `StochasticFragilityConfig::pair_directions` is off.
/// `edge_probabilities` is per-edge (CSR edge order, length == edge_count); values outside [0,1]
/// are clamped.
StochasticFragilityResult stochastic_fragility(
    const ArrayGraph& graph,
    const ContractionResult& ch,
    const ShortcutIndex& idx,
    const std::vector<double>& edge_probabilities,
    const StochasticFragilityConfig& config = {});

}  // namespace gravel
