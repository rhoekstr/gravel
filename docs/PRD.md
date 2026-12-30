# Gravel — Product Requirements Document

**Reflects Gravel 5.2.0.** The `gravel.flow` layer and the cascade remain experimental (see [`FLOW_LAYER.md`](FLOW_LAYER.md) and "Cascade validation"). Last updated: 2026-12-29

## Executive Summary

Gravel is a C++20 library with first-class Python bindings that quantifies how vulnerable
road/infrastructure networks are to edge failures. It combines contraction-hierarchy routing with
replacement-path fragility analysis to produce composite isolation scores for geographic regions,
supporting disaster-preparedness research, infrastructure planning, and transportation-equity
analysis.

Gravel is **published and in use** — PyPI (`gravel-fragility`), currently **5.2.0**, Apache-2.0.
(conda-forge is not a current channel; the feedstock is out of date — install via pip.) It is
deliberately **dual-purpose**:

- a **network-fragility research tool** — generating defensible, reproducible measures of how isolated
  a place becomes under infrastructure failure, for social-science and hazards research; and
- a **workforce-planning resource** (Awry Labs) — ranking where infrastructure isolation risk is
  highest for planners and emergency managers.

> **Scope note (2026-07):** Gravel began as a disaster-sociology dissertation covariate, but that tie
> has ended — road fragility washed out under covariates in the post-disaster-crime analysis (a null
> result). Gravel is now a **general** network-fragility tool with an academic/research core and a
> public-sector audience, not a bespoke covariate generator for one study.

That dual purpose is the lens for every prioritization call in this document: a change earns its
place when it serves a defensible research measure, an adopter's workflow, or (ideally) both.

## Problem Statement

Traditional routing libraries answer "what is the shortest path?" Gravel answers a harder question:
**"how does that path degrade when edges fail?"** This matters because:

- Disaster-response plans assume road networks remain functional; they rarely do
- Rural and mountain communities depend on single critical routes that have no viable detours
- Emergency services need to know where redundancy is genuinely absent versus merely reduced
- FEMA disaster declarations intersect with network topology in ways that aren't visible from map
  inspection alone

Gravel produces quantitative fragility scores that make these vulnerabilities comparable across
counties, states, and regions.

## Users and Use Cases

### Primary users
- **Disaster-sociology researchers** — studying how infrastructure failure correlates with FEMA
  disaster outcomes
- **Transportation planners** — identifying critical links that warrant redundancy investment
- **Emergency management** — pre-positioning resources where isolation risk is highest
- **Civil engineers** — bridge and road criticality analysis beyond traditional ADT-based methods

### Primary use cases

1. **Rank regions by vulnerability** — produce a fragility score for every county in a state/nation
   and rank them
2. **Scenario analysis** — given a hazard footprint (flood, wildfire, landslide), measure its impact
   on connectivity
3. **Progressive failure simulation** — degrade edges one at a time, plot the resulting isolation
   curve
4. **Inter-regional connectivity** — quantify how dependent one county is on another's roads
5. **Directional analysis** — reveal asymmetric vulnerability (e.g., a coastal town's evacuation
   routes north are fine but east is fragile)

## What Gravel Computes Today (current capability, 5.2.0)

Gravel's **core fragility is topological**: it removes edges and recomputes shortest-paths /
isolation, with no traffic-assignment flow, congestion, or user-equilibrium model — edge `Weight` is
a fixed travel-time scalar. Where modeling depth is added (capacity-weighted criticality,
per-edge failure probabilities, the experimental cascade, and real substrate capacity),
it enters as **disclosed, sensitivity-tested input arrays**, never as a new simulated paradigm in the
core. This is a deliberate, defensible position (see DD-6 and the Roadmap), not an omission.

**Routing & core**
- OSM PBF, CSV, and programmatic graph construction; binary serialize/deserialize
- Contraction-hierarchy shortest-path and distance-matrix queries; blocked-edge queries
- Degree-2 simplification, bridge detection, structure-of-arrays CSR representation
- Region collapse to a meta-graph (`ReducedGraph`) for inter-region work

**Fragility analyses** (all topological, edge-removal based)
- **Route** (`route_fragility`) — per-edge replacement-path ratio along an s→t path; bottleneck ID
- **Location** (`location_fragility`) — isolation-risk degradation curve for a point as local roads
  fail
- **County** (`county_fragility_index`) — composite index over a polygon region
- **Scenario** (`scenario_fragility`) — baseline vs. hazard-footprint delta over a blocked edge set
- **Progressive** (`progressive_fragility`) — degradation curve over k removals (greedy / betweenness
  / random)
- **Tiled** (`tiled_fragility_analysis`) — spatial grid of location fragility for heatmaps
- **Inter-region / inter-county** — fragility between collapsed regions; national adjacency-driven
  pipeline

**Geographic & US**
- Point-in-polygon node assignment, GeoJSON boundary loading, border-edge summarization, coarsening
- TIGER/Line loaders (counties, states, CBSAs, places, urban areas), FIPS crosswalks

**Analytical depth** (disclosed, sweepable inputs — DD-6)
- `estimate_capacity` — per-edge PCE from `highway`/`lanes`; capacity-weighted betweenness (criticality)
- `stochastic_fragility` — Monte Carlo over per-edge failure probabilities → a fragility *distribution*
- `cascade_fragility` — Motter–Lai load-redistribution cascade (experimental, purely topological; see "Cascade validation")

**Visualization** (`gravel[viz]`, pure Python, downstream of `to_geodataframe`)
- `plot_fragility` — static quantitative choropleth (colorblind-safe) for research artifacts
- `interactive_map` / `animate_failure` (lonboard WebGL) + self-contained `animate_failure_html` /
  `dashboard_html` for comprehension and public reach; real road-shape geometry

**Datasets & hazards** (`gravel.datasets`, `gravel[datasets]`)
- Queryable dataset catalog + info-pull (`list()` / `info(id)` / `summary()`); `DatasetInfo` in core
- Four hazard fetchers — NFHL flood, USGS ShakeMap, US Drought Monitor, FEMA NRI — each
  `fetch(...) → (GeoDataFrame, Provenance)` + `edge_probabilities(...) → np.ndarray` feeding `stochastic_fragility`

**Network substrates** (the engine is network-agnostic — roads were the first example)
- Five infrastructure networks as first-class fragility substrates, each `load(...) → (Graph, capacity)`:
  GridSFM & OPFData (power), CAIDA ITDK (internet), OpenFlights (air), GTFS (transit; incl. NYC/DC/Chicago presets)
- BTS T-100 airline capacity overlay (`t100`, key-join); catalog spans 12 datasets

**Whole-graph edge fragility**
- `edge_fragility` and `bridge_edge_info` — detour ratio for every edge, and how many nodes each bridge strands

**Traffic assignment** (`gravel.flow`, experimental, outside DD-6)
- User equilibrium on top of the core, and the region-wide delay a closure causes (`flow_fragility`)

**Access to services** (`gravel.services`, a Python layer on the public API)
- `access` — who can still reach a hospital, fire station or other service when roads close or slow down, and how much longer it
  takes; shortest paths only, so it respects DD-6
- `rank_roads` — every road closed one at a time, ranked by the people who lose a service
- `us.emergency_departments` — only the hospitals that have one, from Medicare files matched by address, with every match shown
- `Facilities` and `Population` — your own lists or US data (USGS, Census); every location carries a source and a date. Decisions:
  [`SERVICE_ACCESS.md`](SERVICE_ACCESS.md)

**Realism and robustness**
- Hazard zones close every road that crosses them, along its real shape
- Both directions of a road close together in stochastic runs
- `node_weights` and `isolation_weights` — score by people, and choose the balance of the isolation score
- `to_frame()` on results, and the ensemble, sensitivity, tiled and confidence analyses in Python

### Current limitations

- Hazard overlap is judged in plan view, and holes in hazard polygons are ignored.
- Access to services counts *listed* facilities: nothing says whether a hospital is open. Emergency departments at second campuses
  are often missing from Medicare's list, so they are reported as unsettled.
- Real traffic response is not modeled in the core (DD-6); `gravel.flow` is experimental.
- conda-forge packages are not maintained; PyPI is the only channel.

## Architecture Overview

### Sub-library structure

Gravel organizes code into seven sub-libraries with a strict dependency DAG:

```
gravel-core      → (nothing)
gravel-ch        → gravel-core
gravel-simplify  → gravel-core, gravel-ch
gravel-fragility → gravel-core, gravel-ch, gravel-simplify
gravel-geo       → gravel-core, gravel-simplify
gravel-datasets  → gravel-core, gravel-simplify, gravel-geo
gravel-us        → gravel-geo, gravel-datasets
```

External dependencies are isolated:

| Dependency | Confined to | Optional |
|-----------|-------------|----------|
| libosmium | gravel-datasets | Yes (GRAVEL_USE_OSMIUM, AUTO by default) |
| Eigen + Spectra | gravel-fragility | No (always built) |
| nlohmann/json | gravel-geo, gravel-fragility | No |
| Apache Arrow | gravel-fragility (output) | Yes (GRAVEL_USE_ARROW) |

Consumers link only what they need. A tool that only does routing (no fragility) doesn't pull in
Eigen/Spectra. **The DAG is enforced, not advisory: an include that crosses a boundary the wrong way
is a build error.** See DD-7 for what this means in practice.

### Core data model

- **`ArrayGraph`** — structure-of-arrays CSR representation for cache efficiency
- **`ContractionResult`** — compiled contraction hierarchy for fast shortest-path queries
- **`RegionAssignment`** — per-node region index (e.g., which county each node belongs to)
- **`ReducedGraph`** — region-collapsed meta-graph (one node per region) for inter-region analysis
- **`IncrementalSSSP`** — reverse-incremental shortest-path engine for edge-removal analysis

### Analysis pipeline

```
OSM PBF ──▶ ArrayGraph ──▶ CH ──┬──▶ route queries (microseconds)
                                │
                                ├──▶ location_fragility  (~0.13 s on 200K nodes)
                                │
                                ├──▶ county_fragility    (composite index)
                                │
                                ├──▶ scenario_fragility  (hazard footprint)
                                │
                                └──▶ progressive_fragility (degradation curve)

County boundaries ──▶ RegionAssignment ──┬──▶ border_edges
                                         │
                                         ├──▶ boundary_nodes (protection)
                                         │
                                         └──▶ coarsen_graph ──▶ ReducedGraph ──▶ inter-region fragility
```

## Functional Requirements

### FR-1: Graph Loading
- **FR-1.1** Load OSM PBF files with speed profiles (`load_osm_graph`)
- **FR-1.2** Load CSV edge lists with optional coordinates
- **FR-1.3** Build graphs from programmatic edge lists
- **FR-1.4** Serialize/deserialize graphs to binary format

### FR-2: Routing
- **FR-2.1** Shortest-path queries via contraction hierarchy (`CHQuery`)
- **FR-2.2** Bidirectional Dijkstra for verification
- **FR-2.3** Distance matrices with OpenMP parallelization
- **FR-2.4** Blocked-edge queries (`BlockedCHQuery`) for scenario analysis

### FR-3: Fragility Analysis
- **FR-3.1** Per-edge replacement-path ratios (`route_fragility`)
- **FR-3.2** Location-based isolation risk (`location_fragility`) with Monte Carlo/Greedy strategies
- **FR-3.3** County-level composite index (`county_fragility_index`)
- **FR-3.4** Scenario analysis with hazard footprints (`scenario_fragility`)
- **FR-3.5** Progressive elimination with degradation curves (`progressive_fragility`)
- **FR-3.6** Tiled fragility for heatmaps (`tiled_fragility_analysis`)
- **FR-3.7** Inter-region / inter-county fragility on collapsed graphs
- **FR-3.8** Ensemble and uncertainty quantification

### FR-4: Geographic Analysis
- **FR-4.1** Point-in-polygon node assignment (`assign_nodes_to_regions`)
- **FR-4.2** GeoJSON boundary loading with coordinate swap
- **FR-4.3** Border edge summarization (`summarize_border_edges`)
- **FR-4.4** Graph coarsening (`coarsen_graph`) to `ReducedGraph`
- **FR-4.5** Boundary-aware simplification (preserves inter-regional nodes)
- **FR-4.6** Binary serialization of region assignments

### FR-5: US-Specific Support
- **FR-5.1** TIGER/Line loaders for counties, states, CBSAs, places, urban areas
- **FR-5.2** FIPS crosswalk (county→state, county→CBSA)
- **FR-5.3** Typed wrappers (`CountyAssignment`, `CBSAAssignment`)

### FR-6: Python Bindings
- **FR-6.1** Core API exposure via pybind11 (graph construction, routing, all fragility analyses)
- **FR-6.2** NumPy-compatible construction (CSR arrays, edge lists)
- **FR-6.3** Optional OSM loading with graceful degradation (`HAS_OSM` feature flag)
- **FR-6.4** Node coordinates (`Graph.node_coordinates`), COO accessors
  (`to_coo`/`from_coo`), per-edge OSM metadata (`load_osm_graph_with_metadata` → `EdgeMetadata`),
  GeoJSON/JSONL/Parquet export bindings (`HAS_ARROW` flag), and NetworkX/GeoPandas adapters
  (`gravel.interop`, `gravel[interop]` extra)

## Non-Functional Requirements

### Performance

| Target | Scale | Measured |
|--------|-------|----------|
| CH build | 200K nodes | ~0.7s (M4 Mac, release) |
| Location fragility | 200K nodes, 60 MC runs | ~0.13s |
| County fragility | 200K nodes, 20 OD pairs | ~0.7s |
| National pipeline | 3,221 US counties, 60 MC runs | about 2.5 hours |
| Inter-county pipeline | 8,551 adjacent pairs | about 7 hours |

Representative figures; see `README.md` for the full benchmark table (including 593K-node graphs).

### Quality
- **300+ unit tests** via Catch2 (C++), plus pytest for the Python package
- **Real-world validation** — Swain County OSM data as regression test
- **Cross-checked** — CH results verified against Dijkstra
- **No memory leaks** — verified with ASan builds

### Portability
- Wheels for Linux (x86_64, aarch64), macOS (arm64) and Windows (x86_64), Python 3.10 to 3.13; Intel Macs build from
  the source package
- OSM ships in every published wheel
- C++20 compiler required; Python 3.10+ for bindings; CMake 3.24+

### Documentation
- Every public function has a Doxygen-style comment
- `REFERENCE.md` — API reference, C++ and Python; the [docs site](https://rhoekstr.github.io/gravel/) adds generated
  Python API pages
- `CLAUDE.md` — repository working reference (DAG, module map, build/test, conventions)
- PRD (this document) — architecture, requirements, direction
- `CHANGELOG.md` — every user-visible change (Keep-a-Changelog, SemVer)
- `examples/` — runnable tutorials in Python and C++

## Key Design Decisions

### DD-1: Reverse-incremental SSSP over forward approach
For edge-removal analysis, we block all candidate edges first, run one blocked Dijkstra, then
incrementally restore edges with bounded propagation. This is counterintuitive (most tools remove
edges one at a time) but gives tight bounds and enables early termination.

### DD-2: Simplify before analyze
Degree-2 contraction reduces 200K-node county graphs to ~14K nodes with zero loss of
junction-to-junction shortest-path information (isolated degree-2 cycles/lollipops, which carry no
such route, are dropped rather than contracted). All analysis runs on the simplified graph; results
map back to original node IDs via
stored mapping.

### DD-3: Sample-based scoring
Location fragility scores use ~200 target nodes (not all nodes) for distance-inflation measurement.
This caps per-trial cost at O(k) where k is sample count, independent of graph size. Accuracy is
validated against full-node scoring on test graphs.

### DD-4: Composite score formula
```
isolation_risk = 0.5 * disconnected_fraction
               + 0.3 * normalized_distance_inflation
               + 0.2 * coverage_gap
```
Weights chosen empirically to rank Swain County and Bryson City as intuitively "more fragile" than
Asheville. They are defaults, not constants: `LocationFragilityConfig.isolation_weights`
(`IsolationWeights` in `location_fragility.h`) is the single source of truth.

### DD-5: Graph coarsening for inter-county
For inter-county analysis, we coarsen the graph (one node per county) into a `ReducedGraph` rather
than running pairwise analysis on the full graph. This reduces a national matrix from O(3200²)
expensive queries to O(3200) coarsening + O(adjacent pairs) cheap queries on a tiny graph.

### DD-6: Topology, not flow (and why)
Gravel models edge failure as removal + shortest-path recomputation, not as load redistribution under
a demand model. For a research covariate this is a *feature*: a cut-vertex or replacement-path ratio
is an objective topological fact a reviewer cannot attack, whereas a flow/equilibrium result inherits
the validity risk of an uncalibrated demand matrix and capacity parameters. Where modeling depth is
added (capacity weighting, failure probability), it enters as **disclosed, sensitivity-tested
inputs** — never as a new simulated paradigm baked into the core. See Roadmap and Non-Goals.

### DD-7: Attributes and probabilities enter as arrays
Capacity and failure probability reach `gravel-fragility` as plain per-edge arrays. Deriving them from OSM tags or hazard
polygons happens in `gravel-geo`, `gravel-datasets` or Python, so the fragility library never includes geography. Modeling
constants are visible and can be varied, never a single hidden value.

### DD-8: When a dataset gets a fetcher
A dataset gets an automatic fetcher only if it has a stable version and a programmatic endpoint. Otherwise it is a catalog
entry, a pointer to the source's own field documentation, and a loader for a file the user supplies. Loading a user's own file
is the stable contract; fetchers are a convenience that can break when a source moves.

## Cascade validation

`cascade_fragility` (Motter–Lai: load = betweenness, capacity = (1+α) × initial load) was tested against solved power flows to
see whether it could be more than experimental. It cannot, so it stays a labeled topological stress test.

**The units wall (audit).** "Wiring real capacity" turns out to be dimensionally incoherent, not a
plumbing task. The model's load is edge **betweenness** (unitless path-counts, ~10⁴); real capacity is
a **thermal limit** (MVA, ~10²). Making them comparable requires load in MVA — a power-flow solve
governed by Kirchhoff's laws — which is exactly the flow modeling DD-6 excludes. And any topological
redistribution rule (betweenness recompute, proportional spread) is not Kirchhoff: real power splits
across all paths by admittance, and can *rise* on a line when a parallel line is added (Braess). So
capacity cannot be dropped into a betweenness cascade and yield physics.

**What we measured (the necessary condition).** For the cascade to be a physical model, its "load"
must at least track real load. Tested directly on DeepMind **OPFData** solved AC-OPF states, which ship
per branch both the thermal limit (`rate_a`, MVA) and the solved flow |S| = √(pf²+qf²). Per solved
state: Spearman rank correlation of Gravel edge betweenness vs real |S|, and the overlap of the 30%
most-between lines with the 30% most-loaded (random ≈ 0.30). Reproduce with
[`scripts/validate_cascade_powerflow.py`](https://github.com/rhoekstr/gravel/blob/main/scripts/validate_cascade_powerflow.py):

| case | branches | ρ(unit, \|S\|) | ρ(br_x, \|S\|) | ρ(br_x, util) | top-30% overlap |
|---|---:|---:|---:|---:|---:|
| IEEE-14  |  20 | −0.17 | +0.07 | −0.18 | 0.17 |
| IEEE-118 | 186 | +0.22 | +0.35 | +0.17 | 0.40 |
| GOC-500  | 728 | −0.01 | +0.03 | −0.08 | ≈0.30 |

Best case ρ ≈ 0.35 (r² ≤ 0.12); typically ≈ 0, sometimes negative; the critical-line overlap is at or
below chance. This reproduces Hines, Cotilla-Sanchez & Blumsack (*Chaos* 2010, "Do topological models
provide good information about electricity infrastructure vulnerability?") on modern solved data.
Impedance-weighting helps marginally but nowhere near usable. Tellingly, the proxy that *would* track
the physics is current-flow / Laplacian betweenness — essentially the DC power-flow solve DD-6
excludes.

**Verdict.** `cascade_fragility` remains **experimental**. The necessary condition fails across three
standard systems, so the sufficient condition (predicting real contingency propagation) cannot hold.
Kept honest in the API and docs: the cascade is a topological covariate, clearly labeled. A true
graduation would require adding a power-flow (DC/Laplacian) model — a deliberate DD-6 reversal and a
scope decision for the maintainer, not a default.

**Recommended next step for a real N-1 harness.** OPFData's "N-1" re-solves a full AC-OPF with
generators *re-dispatched* (and drops a generator half the time), and GridSFM's "N-1" is
load/gen/derate perturbation, not line outage — so neither is a clean fixed-dispatch line-outage table.
The purpose-built dataset is **PFΔ** (`pfdelta/pfdelta`, arXiv 2510.22048): 859,800 solved flows in
explicit n / n-1 / n-2 folders with per-branch `edge_limits` + solved flows, so "which lines overload
after line k is removed" is directly computable as ground truth. Left as the next validation, and only
worth doing once a physical redistribution model exists to test against it.

## Roadmap

[`CHANGELOG.md`](https://github.com/rhoekstr/gravel/blob/main/CHANGELOG.md) records what has shipped. Open items:

- **Build without network access.** Eigen is vendored; Spectra, nlohmann/json, pybind11 and Catch2 are still cloned from
  GitHub at build time, so an outage there can block a release.
- **More service types**, and other follow-ups to access to services: [`SERVICE_ACCESS.md`](SERVICE_ACCESS.md), "After 5.0".
- **Elevation-aware flood exposure.** Bridges can be kept open, but flood depth and embankments are not considered.
- **More hazards.** Hurricane and tornado tracks need buffering; burn severity is a raster.
- **Customizable Contraction Hierarchies (CCH).** Metric-independent structure (nested-dissection
  order + triangulated shortcuts) built once, then fast weight *customization* — an edge removal
  becomes setting its weight to ∞ and re-customizing the affected triangles, exact and non-degrading.
  The principled route to editable/dynamic networks and cheap repeated re-routing, and the only clean
  way to relax the "static-topology CH" non-goal below. Preferred over hand-rolled incremental CH
  updates (intricate, quality-eroding); today `BlockedCHQuery` already covers fixed-topology edge
  blocking without a rebuild, so CCH is warranted only if a true editable-network use case emerges.
- **Flow / assignment layer (external consumer).** Demand-driven congestion cascades — Stochastic User
  Equilibrium (BPR slow-down delay + logit rerouting, solved by MSA) as a `gravel.flow` layer *on top
  of* the core, importing it one-directionally and leaving DD-6 intact. The honest home for "how much
  slower does the region get when this fails" (ΔTSTT), which the topological cascade cannot answer.
  **Public as `gravel.flow` but experimental:** the solver is exact (Sioux Falls) and
  recovers a known θ synthetically, but real θ does not identify from open corridor data (boundary /
  around-corridor rerouting is invisible at corridor scale). See [`FLOW_LAYER.md`](FLOW_LAYER.md) for the
  full calibration study and the regional-ODME path to graduation.
- Temporal fragility (degradation over construction schedules)
- International road-network support (non-TIGER boundaries)
- ML-assisted edge-importance ranking

## Non-Goals

- Gravel is **not a turn-by-turn navigation library.** Use OSRM or GraphHopper for that.
- Gravel is **not a transit *planner*.** Use OpenTripPlanner for GTFS trip planning and
  live/multi-modal routing. This bounds the *routing* use case, not the *substrate*: the fragility
  engine is network-agnostic (road networks were merely the first example), so a GTFS-derived transit
  network — fixed routes with average historic capacity — is a legitimate **fragility** target
  What is out of scope is live routing on it, not modeling its network fragility.
- Gravel's CH is **static topology.** All CH operations assume a fixed edge set; the hierarchy is
  built once and is not incrementally mutated. (Fragility analysis still removes edges — by
  recomputation on the degraded graph, not by editing the CH.)
- Gravel is **not a traffic-assignment / user-equilibrium engine.** Full flow modeling (BPR cost
  functions plus an origin-destination demand matrix solved to equilibrium) is out of scope *for the
  core*: it requires data Gravel cannot calibrate and would trade a defensible topological covariate for
  a parameter-laden one. The complex-networks cascade model is the supported topological
  alternative. Where a genuine equilibrium answer *is* wanted — congestion as slow-down rather than
  blockage, some travelers taking a longer path to avoid a jam — it belongs in a **separate consumer
  layer** that imports Gravel as a routing/capacity/sampling engine without changing the core. That
  layer is specified in [`FLOW_LAYER.md`](FLOW_LAYER.md) (Stochastic User Equilibrium; explicitly
  outside DD-6, so the core's topological stance is unaffected).
- Gravel does **not yet** model interdependent multi-layer infrastructure as a first-class graph. When
  needed, coupled failures are expressed as an externally-built edge set fed to `scenario_fragility`;
  a true multi-layer core is reserved for a research need that demands interdependency covariates.
  (the added substrates — power, transit, air, internet — are analyzed one network at a time;
  that is substrate breadth, not multi-layer coupling, which stays reserved.)
