# Gravel Technical Reference

Gravel is a C++ library (with Python bindings) for road network routing and vulnerability analysis. It combines contraction hierarchy routing with replacement-path fragility computation to measure how robust a road network is when individual edges fail. Gravel targets transportation resilience research at county, region, and state scales.

**Core design principles:**

- Structure-of-Arrays (SoA) CSR graph layout for cache efficiency
- All graph sources (CSV, OSM, numpy) normalize to a single `ArrayGraph` representation
- Contraction hierarchy for sub-millisecond shortest path queries
- Replacement-path fragility: for every edge on a route, what happens if that edge is removed?
- Composable analysis pipeline: bridges, spectral metrics, betweenness, fragility sampling

---

## Table of Contents

1. [Fundamental Types](#1-fundamental-types)
2. [Graph Construction](#2-graph-construction)
3. [Contraction Hierarchy](#3-contraction-hierarchy)
4. [Route Fragility](#4-route-fragility)
5. [Alternative Routes](#5-alternative-routes)
6. [Network Analysis](#6-network-analysis)
7. [County Fragility Index](#7-county-fragility-index)
8. [Location Fragility](#8-location-fragility)
9. [Graph Simplification](#9-graph-simplification)
10. [Elevation and Closure Risk](#10-elevation-and-closure-risk)
11. [Coordinate Snapping](#11-coordinate-snapping)
12. [Filter Pipeline](#12-filter-pipeline)
13. [Landmarks (ALT Lower Bounds)](#13-landmarks-alt-lower-bounds)
14. [Geographic Utilities](#14-geographic-utilities)
15. [CLI Reference](#15-cli-reference)
16. [Scale Limits and Constraints](#16-scale-limits-and-constraints)
17. [Further County and Location Analysis](#17-further-county-and-location-analysis)
    - 17.1 [Fragility Distribution Statistics](#171-fragility-distribution-statistics)
    - 17.2 [Directional Asymmetry](#172-directional-asymmetry)
    - 17.3 [Bridge Replacement Cost](#173-bridge-replacement-cost)
    - 17.4 [Bridge Classification](#174-bridge-classification)
    - 17.5 [Population-Weighted OD Sampling](#175-population-weighted-od-sampling)
    - 17.6 [Scenario Fragility (Hazard Footprint)](#176-scenario-fragility-hazard-footprint)
    - 17.7 [Ensemble Fragility (Sampling Variance)](#177-ensemble-fragility-sampling-variance)
    - 17.8 [Weight Sensitivity Analysis](#178-weight-sensitivity-analysis)
    - 17.9 [Edge Confidence](#179-edge-confidence)
    - 17.10 [Multi-Scale Tiled Fragility](#1710-multi-scale-tiled-fragility)
    - 17.11 [Edge Metadata (Generic Tag Storage)](#1711-edge-metadata-generic-tag-storage)
18. [Progressive Elimination Fragility](#18-progressive-elimination-fragility)
    - 18.1 [The Degradation Curve](#181-the-degradation-curve)
    - 18.2 [Edge Selection Strategies](#182-edge-selection-strategies)
    - 18.3 [Configuration](#183-configuration)
    - 18.4 [Result Structures](#184-result-structures)
    - 18.5 [AUC Metrics](#185-auc-metrics)
    - 18.6 [Critical K and Jump Detection](#186-critical-k-and-jump-detection)
    - 18.7 [CLI Reference](#187-cli-reference)
    - 18.8 [Code Example](#188-code-example)
    - 18.9 [Interpretation Guide](#189-interpretation-guide)
    - 18.10 [Methodology Notes](#1810-methodology-notes)
19. [AnalysisContext (Performance Cache)](#19-analysiscontext-performance-cache)
20. [Performance Optimizations](#20-performance-optimizations)
21. [Sub-Library Architecture](#21-sub-library-architecture)
22. [EdgeSampler](#22-edgesampler-gravelcoreedge_samplerh)
23. [IncrementalSSSP](#23-incrementalsssp-gravelcoreincremental_sssph)
24. [RegionAssignment](#24-regionassignment-gravelgeoregion_assignmenth)
25. [Boundary-Aware Degree-2 Contraction](#25-boundary-aware-degree-2-contraction)
26. [Border Edge Summarization](#26-border-edge-summarization-gravelgeoborder_edgesh)
27. [Geographic Graph Coarsening](#27-geographic-graph-coarsening-gravelgeograph_coarseningh)
28. [FIPS Crosswalk and Typed Wrappers](#28-fips-crosswalk-and-typed-wrappers-gravelus)
29. [Reduced Graph](#29-reduced-graph-gravelsimplifyreduced_graphh)
30. [Inter-Region Fragility](#30-inter-region-fragility-gravelfragilityinter_region_fragilityh)
31. [Python Interop & Export](#31-python-interop--export)
32. [Parallelism & Reproducibility](#32-parallelism--reproducibility)
33. [Research Depth: Capacity, Stochastic & Cascade](#33-research-depth-capacity-stochastic--cascade)
34. [Visualizing Results (data bridge)](#34-visualizing-results-data-bridge)
35. [Edge geometry — real road shape](#35-edge-geometry--real-road-shape-gravelcoreedge_geometryh)
36. [gravel.datasets — dataset catalog & fetchers](#36-graveldatasets--dataset-catalog--fetchers)
    - 36.8 [Network substrates](#368-network-substrates)
37. [Flow layer — traffic assignment](#37-flow-layer--traffic-assignment-gravelflow-experimental)
38. [Synthetic graphs, validation and serialization](#38-synthetic-graphs-validation-and-serialization)
39. [Access to services](#39-access-to-services-gravelservices)

---

## 1. Fundamental Types

Defined in `gravel/core/types.h`.

| Type | Underlying | Description |
|------|-----------|-------------|
| `NodeID` | `uint32_t` | Node identifier. Max value: 2^32 - 2 (4,294,967,294 nodes). |
| `EdgeID` | `uint32_t` | Edge identifier (position within CSR arrays). |
| `Weight` | `double` | Edge weight (travel time in seconds for OSM, arbitrary for CSV). |
| `Level` | `uint32_t` | Contraction hierarchy level. Higher = more important. |

**Sentinel values:**

| Constant | Value | Meaning |
|----------|-------|---------|
| `INVALID_NODE` | `uint32_t max` (4,294,967,295) | No node / null reference. |
| `INF_WEIGHT` | `+infinity` | Unreachable / no path exists. |

### Coord

Geographic coordinate.

```cpp
struct Coord {
    double lat = 0.0;
    double lon = 0.0;
};
```

### Edge

Full edge representation used during graph construction.

```cpp
struct Edge {
    NodeID source;
    NodeID target;
    Weight weight;
    Weight secondary_weight = 0.0;  // e.g., distance in meters when weight = travel time
    std::string label;               // e.g., OSM highway tag ("primary", "residential")
};
```

### CompactEdge

Minimal edge for CSR storage. Source is implicit from the offset array.

```cpp
struct CompactEdge {
    NodeID target;
    Weight weight;
};
```

---

## 2. Graph Construction

All graph sources produce an `ArrayGraph`, the canonical in-memory representation.

### GravelGraph (Interface)

Defined in `gravel/core/graph_interface.h`. Abstract base class for all graph types.

| Method | Return | Description |
|--------|--------|-------------|
| `node_count()` | `NodeID` | Total number of nodes. |
| `edge_count()` | `EdgeID` | Total number of directed edges. |
| `outgoing_targets(node)` | `span<const NodeID>` | Target array for outgoing edges from `node`. |
| `outgoing_weights(node)` | `span<const Weight>` | Weight array for outgoing edges from `node`. |
| `degree(node)` | `uint32_t` | Out-degree of `node`. |
| `node_coordinate(node)` | `optional<Coord>` | Geographic coordinate, if available. |
| `edge_label(node, local_idx)` | `optional<string>` | Edge label (e.g., road class), if available. |
| `edge_secondary_weight(node, local_idx)` | `optional<Weight>` | Secondary weight (e.g., distance), if available. |

### ArrayGraph

Defined in `gravel/core/array_graph.h`. Compressed Sparse Row graph with SoA layout.

**Constructors:**

```cpp
// From edge list. Nodes numbered [0, num_nodes).
ArrayGraph(NodeID num_nodes, std::vector<Edge> edges);

// From pre-built SoA CSR arrays (deserialization, pybind11).
ArrayGraph(std::vector<uint32_t> offsets,
           std::vector<NodeID> targets,
           std::vector<Weight> weights,
           std::vector<Coord> coords = {});
```

**Raw array access** (for CH builder and serialization):

| Method | Returns | Size |
|--------|---------|------|
| `raw_offsets()` | `const vector<uint32_t>&` | `node_count + 1` |
| `raw_targets()` | `const vector<NodeID>&` | `edge_count` |
| `raw_weights()` | `const vector<Weight>&` | `edge_count` |
| `raw_coords()` | `const vector<Coord>&` | `node_count` or empty |

### CSV Loading

Defined in `gravel/core/csv_graph.h`.

#### CSVConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `path` | `string` | (required) | Path to CSV file. |
| `delimiter` | `char` | `','` | Column delimiter. |
| `has_header` | `bool` | `true` | First row is column names. |
| `source_col` | `string` | `"source"` | Column name for source node ID. |
| `target_col` | `string` | `"target"` | Column name for target node ID. |
| `weight_col` | `string` | `"weight"` | Column name for edge weight. |
| `secondary_weight_col` | `string` | `""` | Column for secondary weight (optional). |
| `label_col` | `string` | `""` | Column for edge labels (optional). |
| `bidirectional` | `bool` | `false` | Add reverse edge for every edge. |

```cpp
std::unique_ptr<ArrayGraph> load_csv_graph(const CSVConfig& config);
```

### OSM Loading

Defined in `gravel/datasets/osm_graph.h`. Requires compile-time flag `GRAVEL_HAS_OSMIUM=1`.

#### SpeedProfile

Provides default speed mappings (km/h) by OSM highway tag.

| Method | Description |
|--------|-------------|
| `SpeedProfile::car()` | Returns a `map<string, double>` with car speed defaults. |

Default car speeds: motorway=110, trunk=90, primary=70, secondary=60, tertiary=50, residential=30, unclassified=40, service=20, living_street=10. Link types are 50-65% of their parent.

#### OSMConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `pbf_path` | `string` | (required) | Path to `.osm.pbf` file. |
| `speed_profile` | `map<string, double>` | (required) | Highway tag to speed (km/h). |
| `bidirectional` | `bool` | `true` | Add reverse edges for two-way roads. |

```cpp
std::unique_ptr<ArrayGraph> load_osm_graph(const OSMConfig& config);
```

The resulting graph has:
- **weight** = travel time in seconds
- **secondary_weight** = distance in meters
- **coordinates** for every node

### Subgraph Extraction

Defined in `gravel/core/subgraph.h`.

#### Polygon

```cpp
struct Polygon {
    std::vector<Coord> vertices;  // closed ring (first == last, or auto-closed)
};
```

#### SubgraphResult

```cpp
struct SubgraphResult {
    std::shared_ptr<ArrayGraph> graph;
    std::vector<NodeID> new_to_original;                // new_id -> original_id
    std::unordered_map<NodeID, NodeID> original_to_new; // original_id -> new_id
};
```

```cpp
SubgraphResult extract_subgraph(const ArrayGraph& graph, const Polygon& boundary);
```

**Inputs:** Graph with node coordinates, polygon boundary.
**Outputs:** Induced subgraph of nodes within the polygon, plus bidirectional ID mappings.
**Complexity:** O(V + E) -- single pass over all nodes and edges.
**Requires:** Graph must have node coordinates.

---

## 3. Contraction Hierarchy

### Build Configuration

Defined in `gravel/ch/contraction.h`.

#### CHBuildConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `edge_diff_weight` | `double` | `190.0` | Priority weight for edge difference (shortcuts_added - edges_removed). |
| `deleted_nbr_weight` | `double` | `120.0` | Priority weight for number of already-contracted neighbors. |
| `level_weight` | `double` | `1.0` | Priority weight for current contraction level. |
| `max_settle_for_witness` | `int` | `500` | Dijkstra settle limit during actual contraction witness search. |
| `max_settle_for_priority` | `int` | `50` | Dijkstra settle limit during priority estimation (cheaper). |
| `parallel` | `bool` | `false` | Use batched parallel contraction (SPoCH-style independent sets). |
| `batch_size` | `uint32_t` | `0` | Max independent set size per parallel batch. 0 = auto-select. |

Node contraction priority = `edge_diff_weight * edge_diff + deleted_nbr_weight * deleted_neighbors + level_weight * level`.

#### ContractionResult

The output of CH construction. Contains bidirectional overlay graphs in SoA CSR format.

| Field | Type | Description |
|-------|------|-------------|
| `num_nodes` | `NodeID` | Total node count. |
| `up_offsets` | `vector<uint32_t>` | CSR offsets for upward graph (size: num_nodes+1). |
| `up_targets` | `vector<NodeID>` | Edge targets in upward graph. |
| `up_weights` | `vector<Weight>` | Edge weights in upward graph. |
| `up_shortcut_mid` | `vector<NodeID>` | Shortcut midpoint. `INVALID_NODE` = original edge. |
| `down_offsets` | `vector<uint32_t>` | CSR offsets for downward graph. |
| `down_targets` | `vector<NodeID>` | Edge targets in downward graph. |
| `down_weights` | `vector<Weight>` | Edge weights in downward graph. |
| `down_shortcut_mid` | `vector<NodeID>` | Shortcut midpoint for downward graph. |
| `node_levels` | `vector<Level>` | Contraction level per node. |
| `order` | `vector<NodeID>` | `order[rank] = original node ID`. |
| `unpack_map` | `unordered_map<uint64_t, NodeID>` | `pack_edge(u,v)` -> midpoint for ALL overlay edges. |

```cpp
ContractionResult build_ch(const ArrayGraph& graph,
                           CHBuildConfig config = {},
                           std::function<void(int)> progress_cb = nullptr);
```

**Inputs:** ArrayGraph, optional config, optional progress callback (receives 0-100).
**Outputs:** ContractionResult with up/down overlay graphs and node ordering.
**Complexity:** O(V log V * witness_search_cost) typical. Witness search bounded by `max_settle_for_witness`.
**Parallel mode:** SPoCH-style batched independent set contraction. Finds maximal independent sets of low-priority nodes and contracts them in parallel.

### CH Query

Defined in `gravel/ch/ch_query.h`.

#### CHQuery

```cpp
class CHQuery {
public:
    explicit CHQuery(const ContractionResult& ch);

    RouteResult route(NodeID source, NodeID target) const;
    Weight distance(NodeID source, NodeID target) const;

    // Snap-aware overloads (phantom nodes)
    Weight distance(const SnapResult& from, const SnapResult& to) const;
    RouteResult route(const SnapResult& from, const SnapResult& to) const;

    // Many-to-many distance matrix (OpenMP-parallelized)
    std::vector<Weight> distance_matrix(
        const std::vector<NodeID>& origins,
        const std::vector<NodeID>& destinations) const;
};
```

#### RouteResult

```cpp
struct RouteResult {
    Weight distance = INF_WEIGHT;
    std::vector<NodeID> path;  // unpacked node sequence; empty if no path
};
```

| Method | Description | Complexity |
|--------|-------------|------------|
| `distance(s, t)` | Distance-only query, no path unpacking. | O(k) where k = nodes settled (typically ~1000 for continental graphs) |
| `route(s, t)` | Full path query with shortcut unpacking. | O(k + path_length) |
| `distance(snap_from, snap_to)` | Phantom-to-phantom via dual-seeded CH search. | O(k) |
| `route(snap_from, snap_to)` | Phantom-to-phantom with path unpacking. | O(k + path_length) |
| `distance_matrix(origins, dests)` | Returns flat row-major vector of size `|O| * |D|`. | O(\|O\| * \|D\| * k) with OpenMP parallelism |

#### One-to-many Dijkstra (`gravel/core/dijkstra.h`)

Plain single-source shortest paths on the graph itself (not the CH). Use it when weights change between
queries — the CH is baked at build time and cannot be re-queried under new weights — or when you need
the full shortest-path *tree*, e.g. whole-graph flow loading (the primitive the flow layer relies on;
see [`docs/FLOW_LAYER.md`](docs/FLOW_LAYER.md)).

```cpp
struct DijkstraResult {
    std::vector<Weight> distances;     // per node; INF_WEIGHT if unreachable
    std::vector<NodeID> predecessors;  // shortest-path tree; INVALID_NODE at source/unreachable
};

DijkstraResult      dijkstra(const ArrayGraph& graph, NodeID source);          // one-to-many, heap-based
Weight              dijkstra_pair(const ArrayGraph& graph, NodeID s, NodeID t); // early-stop single pair
std::vector<NodeID> reconstruct_path(const DijkstraResult&, NodeID s, NodeID t);// empty if unreachable
```

Python: `gravel.dijkstra(graph, source)` returns a `DijkstraResult` with numpy `distances` (float64) and
`predecessors` (uint32), both indexed by node id; plus `gravel.dijkstra_pair(graph, s, t)` and
`gravel.reconstruct_path(result, s, t)`.

| Function | Description | Complexity |
|--------|-------------|------------|
| `dijkstra(graph, source)` | One-to-many SSSP: distances + shortest-path tree from `source`. | O((V+E) log V) |
| `dijkstra_pair(graph, s, t)` | Single-pair, stops when `t` is settled. | O((V+E) log V) worst case |
| `reconstruct_path(result, s, t)` | Node path from a `DijkstraResult`; empty if unreachable. | O(path_length) |

#### Distances with edges removed (`gravel/core/removal_distances.h`)

Removes groups of edges, one group at a time, and gives the new distance from one source to each target.

```cpp
struct RemovalDistances {               // one entry per group and target it affects
    std::vector<uint32_t> group;
    std::vector<uint32_t> target;       // index into targets
    std::vector<Weight>   distance;     // INF_WEIGHT if cut off
};

RemovalDistances removal_distances(const ArrayGraph& graph, NodeID source,
                                   const std::vector<uint32_t>& edge_group,   // per CSR edge, or NO_GROUP
                                   const std::vector<NodeID>& targets);
```

A target that is not listed for a group keeps its distance. After one search of the whole graph, each group only searches the part of
the graph beyond it. Parallelized with OpenMP over groups, with the same result at any thread count. The result
takes 16 bytes per entry.

Python: `gravel.removal_distances(graph, source, edge_group, targets)` returns the three as numpy arrays. Edges with a negative
number are never removed.

---

## 4. Route Fragility

Route fragility measures, for every edge on the shortest s-t path, how much longer the route becomes if that edge is removed.

### Core Concepts

- **Primary path:** Shortest s-t path via CH query.
- **Replacement distance:** Shortest s-t distance with one edge blocked.
- **Fragility ratio:** `replacement_distance / primary_distance`. Always >= 1.0. Infinite if no alternative exists (bridge-like edge).
- **Bottleneck edge:** The path edge with the highest fragility ratio.

### EdgeFragility

```cpp
struct EdgeFragility {
    NodeID source = INVALID_NODE;
    NodeID target = INVALID_NODE;
    Weight replacement_distance = INF_WEIGHT;
    double fragility_ratio = 0.0;  // replacement / primary (>= 1.0, INF if bridge-like)
};
```

### FragilityResult

```cpp
struct FragilityResult {
    Weight primary_distance = INF_WEIGHT;
    std::vector<NodeID> primary_path;
    std::vector<EdgeFragility> edge_fragilities;  // one per path edge (path.size()-1)

    bool valid() const;
    size_t bottleneck_index() const;       // index of highest-ratio edge
    const EdgeFragility& bottleneck() const;
};
```

### AlternateRouteResult

```cpp
struct AlternateRouteResult {
    Weight distance = INF_WEIGHT;
    std::vector<NodeID> path;
    double sharing = 0.0;   // fraction of edges shared with primary
    double stretch = 0.0;   // distance / primary_distance
};
```

### FragilityConfig

```cpp
struct FragilityConfig {
    // Placeholder for future options (e.g., max_replacement_distance).
};
```

### Functions

```cpp
FragilityResult route_fragility(
    const ContractionResult& ch,
    const ShortcutIndex& shortcut_idx,
    const ArrayGraph& graph,
    NodeID source, NodeID target,
    FragilityConfig config = {});
```

**Algorithm:**
1. Compute primary s-t path via CH query.
2. For each edge on the path, run a `BlockedCHQuery` with that edge blocked.
3. The blocked query also blocks all CH shortcuts that expand through the blocked original edge.

**Complexity:** O(path_length * k) where k = CH query cost per blocked query.

```cpp
std::vector<FragilityResult> batch_fragility(
    const ContractionResult& ch,
    const ShortcutIndex& shortcut_idx,
    const ArrayGraph& graph,
    const std::vector<std::pair<NodeID, NodeID>>& od_pairs,
    FragilityConfig config = {});
```

**Parallelism:** OpenMP-parallelized over O-D pairs.

### Whole-Graph Edge Fragility

Defined in `gravel/fragility/edge_fragility.h`. Generalizes `route_fragility` from a single s-t path to **every edge in the graph**: for each edge, how much the shortest path between its endpoints inflates when the edge is removed (the path-inflation ratio), and — for genuine single points of failure (bridges) — how many nodes it strands, counting the smaller side of the split. Every node counts the same; to rank roads by the people who lose a service, see [`services.rank_roads`](#395-ranking-roads-servicesrank_roads). This is the caller to reach for when coloring or ranking a whole network by edge criticality (e.g. every branch of a transmission grid), not just the edges along one route.

```cpp
struct EdgeFragilityConfig {
    bool compute_ratio = true;     // path-inflation ratio per non-bridge edge (blocked CH queries)
    bool compute_stranded = true;  // nodes stranded per bridge (cut size)
};

struct EdgeFragilityResult {
    std::vector<double>   fragility_ratio;       // replacement / primary (>= 1; INF if bridge)
    std::vector<Weight>   replacement_distance;  // endpoint distance with the edge removed (INF if bridge)
    std::vector<uint32_t> stranded_count;        // nodes on the smaller side if the edge fails (0 if not a bridge)
    std::vector<uint8_t>  is_bridge;             // 1 if removing the edge disconnects its endpoints
};

EdgeFragilityResult edge_fragility(
    const ContractionResult& ch,
    const ShortcutIndex& shortcut_idx,
    const ArrayGraph& graph,
    EdgeFragilityConfig config = {});
```

All four arrays are in **CSR edge order**, aligned with `Graph::to_coo()` — one entry per directed edge, and the two directed halves of an undirected edge (plus any parallel circuits) carry the same value.

**Algorithm:**
1. Bridges and cut sizes come from a single `bridge_edge_info` pass (iterative Tarjan carrying DFS subtree sizes, O(V+E)). Parallel edges are redundancy, not bridges.
2. For every non-bridge undirected edge, a `BlockedCHQuery` computes the primary endpoint distance and the replacement distance with the edge blocked; `fragility_ratio = replacement / primary`. Bridges keep an infinite ratio and replacement distance.

**Parallelism:** OpenMP-parallelized over undirected edges (one `BlockedCHQuery` per thread).
**Config:** `compute_ratio = false` skips all CH queries (bridge/stranded only, O(V+E)); `compute_stranded = false` drops cut sizes. Bridge classification is always computed.
**Example:** [`16_which_road_matters_most.py`](https://github.com/rhoekstr/gravel/blob/main/examples/python/16_which_road_matters_most.py) ranks every road in Python, by junctions and by people, and checks the answers.
**Guidance:** On meshed networks the ratio is the informative signal; on near-radial networks (where most edges are bridges) the stranded count is.

### ShortcutIndex

Defined in `gravel/ch/shortcut_index.h`. Maps each original edge to all CH shortcuts that contain it.

```cpp
class ShortcutIndex {
public:
    explicit ShortcutIndex(const ContractionResult& ch);
    std::span<const uint64_t> shortcuts_using(NodeID u, NodeID v) const;
    size_t size() const;
};
```

Built once from `ContractionResult` by recursively expanding every shortcut. Used by `BlockedCHQuery`.

### BlockedCHQuery

Defined in `gravel/ch/blocked_ch_query.h`. CH query that can block specific original edges.

```cpp
class BlockedCHQuery {
public:
    BlockedCHQuery(const ContractionResult& ch, const ShortcutIndex& idx,
                   const ArrayGraph& graph);

    Weight distance_blocking(NodeID source, NodeID target,
                             const std::vector<std::pair<NodeID, NodeID>>& blocked_edges) const;

    // Block individual edges by CSR index (the order of Graph.to_coo()).
    Weight distance_blocking_edges(NodeID source, NodeID target,
                                   const std::vector<EdgeID>& blocked_edges) const;
};
```

`distance_blocking` names an edge by its node pair, so it closes *every* parallel edge u→v.
`distance_blocking_edges` closes only the edges listed, leaving their parallels open; it throws
`std::out_of_range` (`IndexError` in Python) on an index past the last edge.

When an original edge (u,v) is blocked:
- All shortcuts that recursively expand through (u,v) are also blocked.
- If a shortcut is blocked but the underlying original edge exists and is unblocked, the original edge weight is used as a fallback.

**Thread safety:** Workspace is per-instance. Create one `BlockedCHQuery` per thread for parallel use.

### Bridge Detection

Defined in `gravel/simplify/bridges.h`.

```cpp
struct BridgeResult {
    std::vector<std::pair<NodeID, NodeID>> bridges;  // {u, v} with u < v
};

BridgeResult find_bridges(const ArrayGraph& graph);
```

**Algorithm:** Iterative Tarjan's bridge-finding algorithm.
**Complexity:** O(V + E) time and space.
**Notes:** Treats directed graph as undirected. Parallel edges between the same pair are NOT bridges.

#### Per-Edge Bridge Info + Cut Sizes

`bridge_edge_info` answers the same question as `find_bridges` but per CSR edge, and additionally reports each bridge's **cut size** — how many nodes fall to the smaller side when it is removed — in one pass.

```cpp
struct EdgeBridgeInfo {
    std::vector<uint8_t>  is_bridge;  // 1 if this edge is a bridge (per CSR edge)
    std::vector<uint32_t> cut_size;   // nodes on the smaller side if removed (0 if not a bridge)
};

EdgeBridgeInfo bridge_edge_info(const ArrayGraph& graph);
```

Both arrays are in CSR edge order (aligned with `Graph::to_coo()`); the two directed halves of an undirected edge, and any parallel circuits, carry the same value.

**Algorithm:** A single iterative Tarjan pass over a CSR-flattened undirected adjacency (sort-grouped edges + a counting-sort adjacency — no hash maps, no per-node vectors), carrying DFS subtree sizes so cut sizes finalize per connected component without a separate bridge tree.
**Complexity:** O(V + E). On a 28M-edge OSM road network this runs in ~10s, ~8× faster than the earlier hash-map design and bit-identical.
**Notes:** Cut sizes are per connected component. Parallel edges (a double-circuit line) are redundancy, never bridges. This is the core `edge_fragility` uses for its bridge/stranded columns.

### Hershberger-Suri Exact Replacement Paths

Defined in `gravel/fragility/hershberger_suri.h`.

```cpp
FragilityResult hershberger_suri(const ArrayGraph& graph,
                                  NodeID source, NodeID target);
```

**Algorithm:**
1. Forward Dijkstra from s: build SPT and distance array.
2. Reverse Dijkstra from t: backward distances.
3. Extract s-t path from SPT.
4. For each non-tree edge (x,y), compute detour cost: `dist_fwd[x] + w(x,y) + dist_bwd[y]`.
5. Use LCA on SPT to determine which path edge each non-tree edge can replace.
6. For each path edge, replacement distance = min detour cost among applicable non-tree edges.

**Complexity:** O(m + n log n) for a single source-target pair.
**Accuracy:** Exact.

### Bernstein Approximate Replacement Paths

Defined in `gravel/fragility/bernstein_approx.h`.

#### BernsteinConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `epsilon` | `double` | `0.1` | Approximation factor. Results within (1+epsilon) of exact. |

```cpp
FragilityResult bernstein_approx(const ArrayGraph& graph,
                                  NodeID source, NodeID target,
                                  BernsteinConfig config = {});
```

**Algorithm:**
1. Compute SPT from s, extract s-t path.
2. Partition path into O(log n / epsilon) geometrically increasing segments.
3. For each segment boundary, compute detour distances using backward Dijkstra.
4. Combine to get approximate replacement distances.

**Complexity:** O((m + n log n) * log n / epsilon).
**Accuracy:** (1+epsilon)-approximate. All replacement distances are within (1+epsilon) of exact.

---

## 5. Alternative Routes

Defined in `gravel/fragility/via_path.h`.

### ViaPathConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `max_stretch` | `double` | `1.25` | Max ratio of alternative distance to primary distance. |
| `max_sharing` | `double` | `0.80` | Max fraction of edges shared with primary path. |
| `max_alternatives` | `uint32_t` | `3` | Maximum number of alternative routes to return. |

```cpp
std::vector<AlternateRouteResult> find_alternative_routes(
    const ContractionResult& ch,
    NodeID source, NodeID target,
    ViaPathConfig config = {});
```

**Algorithm** (Abraham et al. via-path method):
1. Full forward CH search from s (no early termination).
2. Full backward CH search from t.
3. For each node v settled in both where `dist(s,v) + dist(v,t) <= max_stretch * d*`:
   - Skip if v is on the primary path.
   - Compute path s->v->t, check sharing and stretch.
   - Keep if sharing < max_sharing.
4. Return top-k by stretch.

**Complexity:** O(V + E_overlay) for the two full CH searches, plus O(path_length) per candidate.

---

## 6. Network Analysis

### Algebraic Connectivity

Defined in `gravel/analysis/algebraic_connectivity.h`.

```cpp
double algebraic_connectivity(const ArrayGraph& graph);
```

Computes the Fiedler value (second smallest eigenvalue of the graph Laplacian).

**Inputs:** ArrayGraph.
**Outputs:** `double`. Returns 0.0 for disconnected graphs.
**Complexity:** O(V^2) for eigendecomposition (uses Spectra library).
**Scale:** County/state only. National scale is infeasible.

### Edge Betweenness Centrality

Defined in `gravel/analysis/betweenness.h`.

#### BetweennessConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `sample_sources` | `uint32_t` | `0` | Number of source nodes to sample. 0 = exact (all sources). |
| `range_limit` | `double` | `0.0` | Dijkstra cutoff distance. 0 = unlimited. |
| `seed` | `uint64_t` | `42` | Random seed for source sampling. |
| `deterministic` | `bool` | `false` | Accumulate in a fixed order, so results are bit-identical across runs and thread counts (§32.3). Single-threaded, so slower. |
| `edge_capacity` | `vector<double>` | empty | Capacity per edge in CSR order; fills `criticality` (§33.2). |

#### BetweennessResult

| Field | Type | Description |
|-------|------|-------------|
| `edge_scores` | `vector<double>` | Betweenness score per edge (indexed by CSR position). |
| `node_scores` | `vector<double>` | Betweenness score per node. |
| `criticality` | `vector<double>` | `edge_scores / capacity`; empty unless `edge_capacity` was given. |
| `sources_used` | `uint32_t` | Number of source nodes actually processed. |

```cpp
BetweennessResult edge_betweenness(const ArrayGraph& graph,
                                    BetweennessConfig config = {});
```

**Algorithm:** Brandes' algorithm.
**Complexity:** Exact: O(V * (V + E)). Sampled: O(sample_sources * (V + E)). Range-limited cuts Dijkstra at `range_limit` distance.
**Parallelism:** OpenMP-parallelized over source nodes.
**Scale:** Exact for county scale, sampling-based for state/national.

### Kirchhoff Index

Defined in `gravel/analysis/kirchhoff.h`.

#### KirchhoffConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `num_probes` | `uint32_t` | `30` | Hutchinson's estimator probe count. |
| `seed` | `uint64_t` | `42` | Random seed. |

```cpp
double kirchhoff_index(const ArrayGraph& graph, KirchhoffConfig config = {});
```

Computes R_G = n * trace(L^+), where L^+ is the pseudoinverse of the graph Laplacian.

**Algorithm:** Stochastic trace estimation (Hutchinson's method) for large graphs. Direct computation for small graphs (<1000 nodes).
**Complexity:** O(num_probes * solver_cost). Solver cost depends on graph structure.

### Natural Connectivity

Defined in `gravel/analysis/natural_connectivity.h`.

```cpp
double natural_connectivity(const ArrayGraph& graph,
                             uint32_t num_probes = 20,
                             uint32_t lanczos_steps = 50,
                             uint64_t seed = 42);
```

Computes the natural connectivity: the logarithm of the average of the eigenvalues of the adjacency matrix exponentiated.

Formula: `lambda_bar = ln((1/n) * sum(exp(lambda_i)))`.

**Algorithm:** Stochastic Lanczos quadrature. Approximates the spectral sum without computing individual eigenvalues.
**Parameters:**
- `num_probes` (default 20): Number of random probes for stochastic estimation.
- `lanczos_steps` (default 50): Lanczos iteration depth.
- `seed` (default 42): Random seed.

**Complexity:** O(num_probes * lanczos_steps * E).

---

## 7. County Fragility Index

Defined in `gravel/analysis/county_fragility.h`. Computes a composite fragility score for a geographic region defined by a polygon boundary.

### CountyFragilityWeights

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `bridge_weight` | `double` | `0.30` | Weight for bridge density metric. |
| `connectivity_weight` | `double` | `0.25` | Weight for algebraic connectivity metric. |
| `accessibility_weight` | `double` | `0.25` | Weight for external accessibility metric. |
| `fragility_weight` | `double` | `0.20` | Weight for sampled route fragility metric. |

**Composite scoring formula:**

```
composite_index = bridge_weight * normalized_bridge_density
                + connectivity_weight * (1 - normalized_algebraic_connectivity)
                + accessibility_weight * (1 - normalized_accessibility)
                + fragility_weight * mean over routes of (1 - 1 / (1 + bottleneck_ratio))
```

A route scores 0.5 if any single road on it can close at no cost, and 1 if one closure severs it. Dead-end
stretches at its ends are set aside (§17.1).

All sub-metrics are normalized to [0, 1]. Higher composite index = more fragile.

### CountyFragilityConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `boundary` | `Polygon` | (required) | Geographic polygon defining the county/region. |
| `betweenness_samples` | `SampleCount` (reads and assigns as `uint32_t`) | `100` | Source nodes sampled for `betweenness`; 0 = exact, which dominates the running time on large areas. `composite_index` does not use betweenness, so it is the same either way. Exception: `progressive_fragility` with `GREEDY_BETWEENNESS` ranks roads by this setting, and stays exact unless you assign a value. |
| `od_sample_count` | `uint32_t` | `100` | O-D pairs for route fragility sampling. |
| `seed` | `uint64_t` | `42` | Random seed. |
| `weights` | `CountyFragilityWeights` | (see above) | Composite scoring weights. |
| `node_weights` | `vector<double>` | empty | People per node, for O-D sampling (§17.5). |
| `blocked_edges` | `vector<pair<NodeID, NodeID>>` | empty | Edges treated as closed during the analysis. |
| `skip_spectral` | `bool` | `false` | Skip algebraic connectivity and the Kirchhoff index. Much faster on large areas, but the composite then scores connectivity as worst case (1.0), so compare it only with other runs that skip them. |

### CountyFragilityResult

| Field | Type | Description |
|-------|------|-------------|
| `composite_index` | `double` | Final composite fragility score [0, 1]. |
| `bridges` | `BridgeResult` | All bridges in the subgraph. |
| `betweenness` | `BetweennessResult` | Edge betweenness centrality. |
| `algebraic_connectivity` | `double` | Fiedler value of the subgraph. |
| `kirchhoff_index_value` | `double` | Kirchhoff index of the subgraph. |
| `accessibility` | `AccessibilityResult` | External accessibility analysis. |
| `sampled_fragilities` | `vector<FragilityResult>` | Worst single closure for each sampled O-D pair: `primary_path` holds the two endpoints, and the one `edge_fragilities` entry names the road and its detour. |
| `fragility_p25`, `fragility_p50`, `fragility_p75`, `fragility_p90`, `fragility_p99` | `double` | Percentiles of the worst single-closure ratio over sampled routes; infinite where a closure severs the route (§17.1). |
| `no_detour_fraction` | `double` | Share of sampled routes that one closure severs, dead-end access aside. |
| `dead_end_fraction` | `double` | Share of sampled routes that start or end on a dead-end stretch. |
| `subgraph_nodes` | `uint32_t` | Node count of the extracted subgraph. |
| `subgraph_edges` | `uint32_t` | Edge count of the extracted subgraph. |
| `entry_point_count` | `uint32_t` | Number of entry/exit points to the subgraph. |

```cpp
CountyFragilityResult county_fragility_index(
    const ArrayGraph& full_graph,
    const ContractionResult& full_ch,
    const ShortcutIndex& full_idx,
    const CountyFragilityConfig& config,
    const AnalysisContext* ctx = nullptr);
```

Pass a prebuilt `AnalysisContext` (§19) as `ctx` to skip the setup steps; in Python that is
`county_fragility_with_context(graph, ch, shortcut_index, config, context)`.

**Pipeline:**
1. Extract subgraph within polygon boundary.
2. Find bridges (Tarjan's O(V+E)).
3. Compute algebraic connectivity.
4. Compute Kirchhoff index.
5. Compute edge betweenness centrality.
6. Analyze external accessibility (entry points, corridor fragility).
7. Sample O-D pairs and compute route fragility.
8. Combine into weighted composite score.

### Accessibility Analysis

Defined in `gravel/analysis/accessibility.h`.

#### EntryPoint

```cpp
struct EntryPoint {
    NodeID original_id = INVALID_NODE;
    NodeID subgraph_id = INVALID_NODE;
    std::vector<NodeID> external_neighbors;  // in original graph
};
```

#### AccessibilityResult

```cpp
struct AccessibilityResult {
    std::vector<EntryPoint> entry_points;
    std::vector<FragilityResult> corridor_fragilities;  // between entry point pairs
    double accessibility_score = 0.0;                   // aggregate metric
};
```

```cpp
AccessibilityResult analyze_accessibility(
    const ArrayGraph& full_graph,
    const ContractionResult& full_ch,
    const ShortcutIndex& full_idx,
    const SubgraphResult& subgraph);
```

Identifies entry points (subgraph nodes with external neighbors) and measures fragility of corridors between entry point pairs.

### O-D Sampling

Defined in `gravel/analysis/od_sampling.h`.

#### SamplingConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `total_samples` | `uint32_t` | `1000` | Total O-D pairs to generate. |
| `distance_strata` | `uint32_t` | `10` | Number of distance decile strata. |
| `long_distance_weight` | `double` | `3.0` | Over-sampling factor for long-distance pairs. |
| `long_distance_threshold` | `double` | `0.0` | Auto-detected if 0. |
| `node_weights` | `vector<double>` | empty | Draw endpoints in proportion to these weights (§17.5). |
| `seed` | `uint64_t` | `42` | Random seed. |

```cpp
std::vector<std::pair<NodeID, NodeID>> stratified_sample(
    const ArrayGraph& graph,
    const ContractionResult& ch,
    SamplingConfig config = {});
```

Generates stratified O-D pairs for network-level fragility analysis. Stratifies by shortest-path distance to ensure coverage of both short/local and long/cross-region routes. Long-distance pairs are over-sampled by `long_distance_weight`.

---

## 8. Location Fragility

Defined in `gravel/analysis/location_fragility.h`. Measures isolation risk for a specific geographic location using Dijkstra + incremental SSSP on a simplified local subgraph. Produces a degradation curve showing how isolation worsens as edges are removed.

### LocationFragilityConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `center` | `Coord` | (required) | Geographic center point. |
| `radius_meters` | `double` | `80467.0` | Search radius (50 miles default). |
| `angular_bins` | `uint32_t` | `8` | Compass sectors for directional coverage. |
| `removal_fraction` | `float` | `0.10` | Fraction of shortest-path edges to remove (10%). |
| `sample_count` | `uint32_t` | `200` | Target nodes sampled for scoring. |
| `strategy` | `SelectionStrategy` | `MONTE_CARLO` | Edge selection strategy (see below). |
| `monte_carlo_runs` | `uint32_t` | `60` | MC trials (MONTE_CARLO only). |
| `betweenness_samples` | `uint32_t` | `100` | Betweenness sample sources (GREEDY_BETWEENNESS only). |
| `seed` | `uint64_t` | `42` | Random seed. |
| `isolation_weights` | `IsolationWeights` | 0.5 / 0.3 / 0.2 | Balance of the three parts of the risk score (see Composite Score Formula). |
| `node_weights` | `vector<double>` | empty | Weight per node of `graph` (population, jobs, …). Empty = every node counts once. See below. |

**Where the analysis starts.** It starts from the road point nearest `center`. If that point is a bend the
internal simplification removes, the nearest surviving point on the same connected roads stands in. The
nearest point may itself be on a fragment, such as a driveway the map joins to nothing; the risk then
describes the fragment, usually as exactly 0 or 0.7. **Check that `reachable_nodes` is not far below
`subgraph_nodes`**, and if it is, move `center` onto the network you mean
(`center_on_main_roads` in `scripts/national_fragility.py` shows one way).

**Counting people instead of intersections (`node_weights`).** With weights set, the disconnected share
is a share of the people in range, distance inflation is averaged over people, and a compass sector
counts as covered only if someone in it can still be reached. Target nodes are sampled in proportion to
weight; when `sample_count` is at least the number of populated nodes, all of them are counted exactly.
Coverage always checks every populated node, because a sample drawn by population tends to miss thinly
populated sectors.

- The internal degree-2 contraction removes most nodes. Each removed node's weight moves to the nearest
  surviving node (`carry_node_weights`, §9), so nobody is lost, but people part-way along a road are
  treated as living at its nearer end.
- The source node's own weight does not count. People contracted onto the source do, as connected.
- Sectors with nobody in them count as uncovered even before any road fails, so
  `baseline_isolation_risk` can be above 0. Compare against it.
- If nobody is within reach the result has an empty curve and a risk of 0.
- `std::invalid_argument` (`ValueError`) if the length is not `graph.node_count()`, or a weight is
  negative or not finite, or they are all zero. The same rules apply in `tiled_fragility_analysis`.

### Selection Strategies

| Strategy | Description | Use Case |
|----------|-------------|----------|
| `MONTE_CARLO` | Random shuffle of SP edges, N independent trials. Default. | Cross-county comparative research. |
| `GREEDY_BETWEENNESS` | Remove highest-betweenness SP edges first. | High-traffic corridor failure. |
| `GREEDY_FRAGILITY` | Remove edge causing worst isolation per step. | Worst-case adversarial analysis. |

### LocationFragilityResult

| Field | Type | Description |
|-------|------|-------------|
| `isolation_risk` | `double` | Peak isolation risk at maximum removal [0, 1]. |
| `curve` | `vector<LocationKLevel>` | Degradation curve: curve[0] = max removal, curve[k_max] = restored, for every strategy. |
| `auc_normalized` | `double` | AUC of mean isolation risk, normalized by curve length. |
| `baseline_isolation_risk` | `double` | Isolation risk with no edges removed (~0). |
| `directional_coverage` | `double` | Fraction of sectors reachable at max removal [0, 1]. |
| `directional_fragility` | `vector<double>` | Per-bin mean distance inflation. |
| `directional_asymmetry` | `double` | HHI of directional fragility concentration. |
| `removal_sequence` | `vector<pair<NodeID,NodeID>>` | Ordered removal (greedy strategies only). |
| `reachable_nodes` | `uint32_t` | Nodes reachable at baseline. |
| `sp_edges_total` | `uint32_t` | Shortest-path edges identified. |
| `sp_edges_removed` | `uint32_t` | Edges removed (k_max). |
| `subgraph_nodes` | `uint32_t` | Simplified subgraph node count. |
| `subgraph_edges` | `uint32_t` | Simplified subgraph edge count. |
| `strategy_used` | `SelectionStrategy` | Strategy that produced the curve. |

#### LocationKLevel

One point on the curve.

| Field | Type | Description |
|-------|------|-------------|
| `k` | `uint32_t` | Edges still removed at this level. |
| `mean_isolation_risk`, `std_isolation_risk`, `p50`, `p90` | `double` | Isolation risk across Monte Carlo trials. |
| `mean_disconnected_frac` | `double` | Mean share of destinations cut off. |
| `mean_distance_inflation` | `double` | Mean distance inflation to the destinations still reachable. |
| `run_values` | `vector<double>` | Every trial's isolation risk. |

```cpp
LocationFragilityResult location_fragility(
    const ArrayGraph& graph,
    const ContractionResult& ch,
    const LocationFragilityConfig& config);
```

### Algorithm

1. Extract local subgraph within radius, simplify with `contract_degree2` (92% reduction).
2. CH distances from source to all simplified nodes.
3. Identify shortest-path edges via DAG criterion: edge (u,v,w) is on SP if `dist[u]+w = dist[v]`.
4. Remove `removal_fraction` of SP edges per strategy.
5. Run `IncrementalSSSP` on simplified graph — one blocked Dijkstra + incremental restores.
6. Score at each k-level using sampled target nodes only (not all nodes).

### Composite Score Formula

```
disconnected_frac = unreachable_nodes / reachable_baseline
inflation = mean(dist_blocked / dist_full) for connected nodes, clamped to [1, 6]
normalized_inflation = (inflation - 1) / 5
coverage_gap = 1 - (sectors_reachable / angular_bins)

isolation_risk = 0.5 * disconnected_frac + 0.3 * normalized_inflation + 0.2 * coverage_gap
```

The three weights are `config.isolation_weights`, an `IsolationWeights{disconnection,
distance_inflation, coverage_gap}`. Only their proportions matter: they are divided by their sum, so the
risk stays in [0, 1]. `std::invalid_argument` (`ValueError`) if one is negative or not finite, or all are
zero. The defaults are a judgment (chosen so that Swain County and Bryson City rank as more fragile than
Asheville), so report them and vary them if a conclusion depends on the balance. The greedy-fragility strategy picks roads by this score, so changing the weights
can change which roads it removes.

```python
cfg.isolation_weights = gravel.IsolationWeights(disconnection=1, distance_inflation=0, coverage_gap=0)
```

### Performance

| Graph Size | Time (60 runs) | Notes |
|------------|----------------|-------|
| Swain County (200K nodes) | 0.13 s | Simplified to 14K nodes internally |
| 7x7 grid (49 nodes) | <1ms | No simplification needed |

---

## 9. Graph Simplification

Defined in `gravel/simplify/simplify.h` and `gravel/core/edge_labels.h`.

Three composable, independently optional stages that reduce graph size:

### Stage 1: Degree-2 Contraction (lossless for junction-to-junction routes)

Merges chains of degree-2 nodes into single edges. Preserves all shortest-path distances between
surviving junctions exactly. *Caveat:* an isolated degree-2 cycle (a ring with no junction, or a
lollipop loop) has no anchor and is dropped rather than contracted — it carries no
junction-to-junction route, so routing/fragility on the surviving graph is unaffected.
**Typical reduction:** 25-35% of nodes.
**Error:** 0% on junction-to-junction routes.

### Stage 2: Edge Category Filtering

Removes edges that fail a user-defined predicate. OSM road class filtering is the most common use case.
**Typical reduction:** 60-75% when dropping residential/service roads.

### Stage 3: CH-Level Pruning

Removes structurally unimportant nodes based on contraction hierarchy levels. Bridges are always preserved (unless `preserve_bridges = false`).
**Typical reduction:** 20-30% additional.
**Requires:** Pre-built CH.

### SimplificationConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `contract_degree2` | `bool` | `true` | Enable degree-2 chain contraction (lossless for junction-to-junction routes; isolated cycles/lollipops are dropped). |
| `edge_filter` | `function<bool(uint32_t)>` | `nullptr` | Predicate: given CSR edge index, return true to KEEP. Runs on original graph indices. |
| `ch_level_keep_fraction` | `double` | `1.0` | Fraction of nodes to keep by CH level. 1.0 = disabled, 0.5 = top 50%, 0.3 = top 30%. |
| `preserve_bridges` | `bool` | `true` | Never prune bridge endpoints regardless of CH level. |
| `estimate_degradation` | `bool` | `true` | Run degradation estimation after simplification. |
| `degradation_samples` | `uint32_t` | `1000` | O-D pairs for degradation estimation. |
| `seed` | `uint64_t` | `42` | Random seed. |
| `emit_geometry` | `bool` | `true` | Record each merged edge's road shape in `SimplificationResult::edge_geometry` (§35). Skipped without coordinates, and left empty if CH-level pruning runs. |
| `elevated_edges` | `vector<uint8_t>` | empty | One flag per original edge, nonzero on road bridges. Carried into `edge_geometry.elevated` so hazard zones can spare the bridge part of a merged road (§17.6). Needs degree-2 contraction, `emit_geometry`, coordinates and no CH-level pruning; throws `std::invalid_argument` otherwise. |

**Stage execution order:** edge filtering -> degree-2 contraction -> CH-level pruning.

### DegradationReport

| Field | Type | Description |
|-------|------|-------------|
| `od_pairs_sampled` | `uint32_t` | Number of O-D pairs tested. |
| `max_stretch` | `double` | Maximum stretch factor (d_simplified / d_original). |
| `p99_stretch` | `double` | 99th percentile stretch. |
| `p95_stretch` | `double` | 95th percentile stretch. |
| `p90_stretch` | `double` | 90th percentile stretch. |
| `median_stretch` | `double` | Median stretch. |
| `mean_stretch` | `double` | Mean stretch. |
| `pairs_connected_before` | `uint32_t` | Pairs reachable in original graph. |
| `pairs_connected_after` | `uint32_t` | Pairs reachable in simplified graph. |
| `pairs_disconnected` | `uint32_t` | Pairs reachable before but not after. |
| `connectivity_ratio` | `double` | `pairs_connected_after / pairs_connected_before`. |
| `original_bridges` | `uint32_t` | Bridge count in original graph. |
| `preserved_bridges` | `uint32_t` | Bridge count preserved in simplified graph. |
| `all_bridges_preserved` | `bool` | True if every bridge was preserved. |
| `stages` | `vector<StageReport>` | Per-stage counts: `stage_name`, `nodes_before`, `nodes_after`, `edges_before`, `edges_after`. |

All stretch values are ratios >= 1.0 (1.0 = no degradation).

### SimplificationResult

| Field | Type | Description |
|-------|------|-------------|
| `graph` | `shared_ptr<ArrayGraph>` | The simplified graph. |
| `new_to_original` | `vector<NodeID>` | Simplified node ID -> original node ID. |
| `original_to_new` | `unordered_map<NodeID, NodeID>` | Original -> simplified mapping. |
| `original_nodes` | `uint32_t` | Original node count. |
| `original_edges` | `uint32_t` | Original edge count. |
| `simplified_nodes` | `uint32_t` | Simplified node count. |
| `simplified_edges` | `uint32_t` | Simplified edge count. |
| `degradation` | `DegradationReport` | Populated if `estimate_degradation` was true. |
| `edge_geometry` | `EdgeGeometry` | Road shape per edge, aligned with `graph`; empty if `emit_geometry` was off. |

```cpp
SimplificationResult simplify_graph(
    const ArrayGraph& graph,
    const ContractionResult* ch = nullptr,
    const ShortcutIndex* idx = nullptr,
    SimplificationConfig config = {});
```

### condense_parallel_edges

```cpp
enum class ParallelWeightPolicy { MIN, MAX, MEAN };   // MIN = fastest parallel (default)

ArrayGraph condense_parallel_edges(const ArrayGraph& graph,
                                   ParallelWeightPolicy policy = ParallelWeightPolicy::MIN);
```

Python: `gravel.condense_parallel_edges(graph, policy=gravel.ParallelWeightPolicy.MIN) -> Graph`.

Collapse every set of edges sharing the same **ordered** `(source, target)` pair into a single edge,
merging their weights per `policy`. **Opt-in** — parallel edges are meaningful by default (a doubled
road / double-circuit line is genuine redundancy, so `find_bridges` reports a duplicated span as *not* a
bridge); after condensing, that span is a single edge and *is* a bridge. Node count and coordinates are
preserved; the graph stays directed (a two-way road is two opposite edges, not a parallel pair), and
self-loops pass through. Operates on topology + primary weight only — external per-edge overlays (e.g.
`NetworkGraph` capacity) are not carried through and must be merged separately (typically summed).

### carry_node_weights

```cpp
std::vector<double> carry_node_weights(const ArrayGraph& original,
                                       const std::vector<NodeID>& new_to_original,
                                       const std::vector<double>& node_weights);
```

Python: `gravel.carry_node_weights(graph, result.new_to_original, weights) -> list[float]`.

Move per-node weights (population, jobs, …) onto a simplified graph. A surviving node keeps its own
weight; each removed node's weight goes to the surviving node nearest to it along the original network,
ignoring edge direction (ties go to the lower new ID). The total is kept, except that a connected
component with no survivor at all — an isolated ring of degree-2 nodes — is dropped along with its
weight.

### Edge Category Labels

Defined in `gravel/core/edge_labels.h`.

#### EdgeCategoryLabels

```cpp
struct EdgeCategoryLabels {
    std::vector<uint8_t> categories;  // one per directed edge in CSR order

    static EdgeCategoryLabels from_strings(
        const std::vector<std::string>& labels,
        const std::unordered_map<std::string, uint8_t>& rank_map,
        uint8_t default_rank = 255);

    static std::unordered_map<std::string, uint8_t> osm_road_ranks();
};
```

**OSM road class ranking** (lower = more important):

| Rank | Road classes |
|------|-------------|
| 0 | motorway, motorway_link |
| 1 | trunk, trunk_link |
| 2 | primary, primary_link |
| 3 | secondary, secondary_link |
| 4 | tertiary, tertiary_link |
| 5 | residential, unclassified |
| 6 | service, living_street |

```cpp
std::function<bool(uint32_t)> make_category_filter(
    const EdgeCategoryLabels& labels, uint8_t max_category);
```

Creates a predicate that keeps edges with category <= `max_category`. For example, `make_category_filter(labels, 4)` keeps tertiary roads and above.

### Internal Stage Functions

Exposed for testing:

```cpp
SimplificationResult contract_degree2(
    const ArrayGraph& graph,
    const std::unordered_set<NodeID>& bridge_endpoints = {});

SimplificationResult prune_by_ch_level(
    const ArrayGraph& graph,
    const ContractionResult& ch,
    double keep_fraction,
    const std::unordered_set<NodeID>& bridge_endpoints = {});

SimplificationResult filter_edges(
    const ArrayGraph& graph,
    const std::function<bool(uint32_t)>& predicate);
```

---

## 10. Elevation and Closure Risk

### Elevation Data

Defined in `gravel/geo/elevation.h`.

#### ElevationData

```cpp
struct ElevationData {
    std::vector<double> node_elevation;  // meters, one per node (NaN if unknown)

    double edge_max_elevation(NodeID u, NodeID v) const;
    bool has_elevation(NodeID node) const;
};
```

**Functions:**

```cpp
// Load from SRTM HGT tile directory. Graph must have coordinates.
ElevationData load_srtm_elevation(const ArrayGraph& graph, const std::string& srtm_dir);

// From flat array (testing / external sources).
ElevationData elevation_from_array(std::vector<double> elevations);

// Serialization
void save_elevation(const ElevationData& elev, const std::string& path);
ElevationData load_elevation(const std::string& path);
```

SRTM tiles are 1-arc-second resolution HGT files named by their southwest corner (e.g., `N35W084.hgt`). The loader interpolates elevation for each graph node coordinate.

### Closure Risk

Defined in `gravel/analysis/closure_risk.h`. Classifies road segments by closure likelihood based on elevation and road class.

#### ClosureRiskTier

| Tier | Value | Criteria | Description |
|------|-------|----------|-------------|
| `LOW` | 0 | Low elevation, major road | Rarely closes. |
| `MODERATE` | 1 | Moderate elevation OR minor road | Occasional closures. |
| `HIGH` | 2 | High elevation AND secondary road | Seasonal closures. |
| `SEVERE` | 3 | Very high elevation AND minor road | Frequent/prolonged closures. |

#### ClosureRiskConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `moderate_elevation` | `double` | `900.0` | Meters (~3000 ft). |
| `high_elevation` | `double` | `1200.0` | Meters (~4000 ft). |
| `severe_elevation` | `double` | `1500.0` | Meters (~5000 ft). |
| `road_class_rank` | `map<string, uint8_t>` | (see defaults) | Road class name to rank. Unmapped edges default to rank 5. |

Default road class ranks match OSM conventions (motorway=0 through service=6).

#### ClosureRiskData

```cpp
struct ClosureRiskData {
    std::vector<ClosureRiskTier> edge_tiers;  // one per directed edge

    double tier_fraction(ClosureRiskTier tier) const;
    ClosureRiskTier max_tier_on_path(const std::vector<uint32_t>& edge_indices) const;
};
```

**Functions:**

```cpp
ClosureRiskData classify_closure_risk(
    const ArrayGraph& graph,
    const ElevationData& elevation,
    const std::vector<std::string>& edge_labels = {},
    ClosureRiskConfig config = ClosureRiskConfig::defaults());
```

```cpp
std::vector<double> seasonal_weight_multipliers(
    const ClosureRiskData& risk,
    double tier1_multiplier = 1.0,    // moderate: no penalty
    double tier2_multiplier = 1.5,    // high: 50% penalty
    double tier3_multiplier = 3.0);   // severe: 3x penalty
```

Returns a per-edge weight multiplier for seasonal (winter) analysis. Apply these to edge weights to simulate closure-prone conditions.

---

## 11. Coordinate Snapping

Defined in `gravel/snap/snapper.h` and `gravel/snap/edge_index.h`. Maps arbitrary geographic coordinates to the nearest road edge.

### EdgeIndex (R-tree)

Defined in `gravel/snap/edge_index.h`. Lightweight STR-packed R-tree over edge bounding boxes.

```cpp
class EdgeIndex {
public:
    static EdgeIndex build(const std::vector<Coord>& coords,
                           const std::vector<uint32_t>& offsets,
                           const std::vector<NodeID>& targets);

    std::vector<Candidate> query_nearest(Coord point, size_t k = 16) const;
    size_t size() const;

    void save(const std::string& path) const;    // .gravel.rtree format
    static EdgeIndex load(const std::string& path);
};
```

Bulk-loaded once, queried many times. No dynamic insertions. Candidates are sorted by bounding-box lower-bound distance.

### SnapResult

```cpp
struct SnapResult {
    NodeID edge_source = INVALID_NODE;
    NodeID edge_target = INVALID_NODE;
    double t = 0.0;                    // [0,1] along edge
    Coord snapped_coord = {};
    Weight dist_to_source = 0.0;       // t * edge_weight
    Weight dist_to_target = 0.0;       // (1-t) * edge_weight
    double snap_distance_m = 0.0;      // perpendicular distance in meters
    bool is_exact_node = false;        // t ~ 0 or t ~ 1
    Weight edge_weight = 0.0;          // full edge weight

    bool valid() const;
};
```

A `SnapResult` represents a phantom node on an edge. It splits the edge into two virtual segments with weights `dist_to_source` and `dist_to_target`. The `CHQuery` accepts `SnapResult` directly for phantom-to-phantom routing.

### SnapQualityReport

```cpp
struct SnapQualityReport {
    uint32_t total = 0;
    uint32_t succeeded = 0;
    uint32_t failed = 0;           // no edge within radius
    uint32_t exact_node = 0;       // snapped to existing node
    uint32_t warned = 0;           // snap_distance > warn_threshold

    double p50_distance_m = 0.0;
    double p90_distance_m = 0.0;
    double p95_distance_m = 0.0;
    double p99_distance_m = 0.0;
    double max_distance_m = 0.0;
};
```

```cpp
SnapQualityReport snap_quality(const std::vector<SnapResult>& results,
                                double warn_threshold_m = 200.0);
```

### Snapper

```cpp
class Snapper {
public:
    explicit Snapper(const ArrayGraph& graph);  // graph must have coordinates

    SnapResult snap(Coord point, double max_distance_m = 500.0) const;
    std::vector<SnapResult> snap_batch(const std::vector<Coord>& points,
                                        double max_distance_m = 500.0) const;
};
```

**Algorithm:**
1. Query R-tree for k=16 nearest edge candidates by bounding-box distance.
2. For each candidate, project the query point onto the edge segment (great-circle).
3. Return the edge with minimum perpendicular distance.

**Returns:** Invalid `SnapResult` if no edge is within `max_distance_m`.

Python: `gravel.Snapper(graph)` with the same methods, returning `gravel.SnapResult` (check `.valid()`).
The snapper keeps its graph alive. `snap_batch` output feeds `gravel.snap_quality`.

---

## 12. Filter Pipeline

Defined in `gravel/fragility/fragility_filter.h`. Accelerates route fragility computation by screening out edges that can be proven non-critical without expensive blocked queries.

### FilterConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `ch_level_percentile` | `double` | `0.80` | Top 20% of CH levels pass screening (edges at lower CH levels are screened). |
| `skip_ratio_threshold` | `double` | `1.05` | Skip if ALT lower bound proves ratio < this threshold. |
| `use_ch_level_filter` | `bool` | `true` | Enable CH level screening stage. |
| `use_alt_filter` | `bool` | `true` | Enable ALT lower bound stage. |

### FilteredFragilityResult

Extends `FragilityResult` with filter statistics:

| Field | Type | Description |
|-------|------|-------------|
| `edges_screened` | `uint32_t` | Edges skipped by filters (no expensive computation needed). |
| `edges_computed` | `uint32_t` | Edges requiring exact blocked CH query. |

```cpp
FilteredFragilityResult filtered_route_fragility(
    const ContractionResult& ch,
    const ShortcutIndex& idx,
    const ArrayGraph& graph,
    const LandmarkData& landmarks,
    NodeID source, NodeID target,
    FilterConfig config = {});
```

**Pipeline stages (in order):**

1. **Bridge detection:** Edges that are bridges are immediately assigned infinite fragility ratio (no replacement path exists).
2. **CH level screening:** Edges whose both endpoints have CH level below the `ch_level_percentile` threshold are screened. Low-level CH nodes are structurally unimportant and likely have easy replacements.
3. **ALT lower bound:** Uses precomputed landmark distances to compute a lower bound on the replacement distance. If the lower bound proves the fragility ratio is below `skip_ratio_threshold`, the edge is skipped.
4. **Exact blocked query:** Remaining edges go through the full `BlockedCHQuery` for exact computation.

---

## 13. Landmarks (ALT Lower Bounds)

Defined in `gravel/ch/landmarks.h`.

### LandmarkData

```cpp
struct LandmarkData {
    uint32_t num_landmarks = 0;
    std::vector<std::vector<Weight>> dist_from;  // dist_from[l][v] = d(landmark_l, v)
    std::vector<std::vector<Weight>> dist_to;    // dist_to[l][v] = d(v, landmark_l)

    Weight lower_bound(NodeID s, NodeID t) const;
};
```

The `lower_bound` function computes: `max over landmarks l of |d(l,s) - d(l,t)|`.

```cpp
LandmarkData precompute_landmarks(const ArrayGraph& graph,
                                   uint32_t num_landmarks = 16,
                                   uint64_t seed = 42);
```

**Algorithm:** Farthest-first selection. Picks landmark nodes that are maximally spread out, then runs one full Dijkstra per landmark (forward and backward).
**Complexity:** O(num_landmarks * (V + E log V)).
**Memory:** O(num_landmarks * V * 2) weights (two distance arrays per landmark).
**Typical value:** 16 landmarks.

---

## 14. Geographic Utilities

Defined in `gravel/core/geo_math.h`.

```cpp
double haversine_meters(Coord a, Coord b);
```

Great-circle distance between two coordinates in meters.

```cpp
bool point_in_polygon(Coord point, const std::vector<Coord>& polygon);
```

Ray-casting point-in-polygon test. Polygon is a closed ring (first == last) or auto-closed.

```cpp
bool segments_intersect(Coord a, Coord b, Coord c, Coord d);
```

True if closed segments [a,b] and [c,d] share at least one point; touching and collinear overlap count.

```cpp
struct ProjectionResult {
    Coord projected;       // closest point on segment
    double t;              // parameter along segment [0,1], clamped
    double distance_m;     // perpendicular distance in meters
};

ProjectionResult project_to_segment(Coord point, Coord seg_a, Coord seg_b);
```

Projects a point onto a line segment. Returns the closest point, the parameter t in [0,1], and the perpendicular distance in meters.

---

## 15. CLI Reference

Binary: `gravel`. All commands output JSON to stdout. Logs and progress go to stderr.

### Preprocessing

#### `build-graph`

Convert CSV to `.gravel.meta` binary format.

```
gravel build-graph --csv <file.csv> --output <file.gravel.meta>
    [--source-col <name>]      Column name for source (default: "source")
    [--target-col <name>]      Column name for target (default: "target")
    [--weight-col <name>]      Column name for weight (default: "weight")
    [--delimiter <char>]       Column delimiter (default: ",")
    [--bidirectional]          Add reverse edges
```

#### `build-ch`

Build contraction hierarchy from a `.gravel.meta` graph.

```
gravel build-ch --input <file.gravel.meta> --output <file.gravel.ch>
```

Shows progress percentage on stderr.

### Routing

#### `route`

Query a single shortest path.

```
gravel route --graph <.gravel.meta> --ch <.gravel.ch>
             --from <node_id> --to <node_id>
```

**Output:** `{ "from", "to", "distance", "path" }`. Distance is null if no path exists.

#### `matrix`

Compute distance matrix.

```
gravel matrix --ch <.gravel.ch>
              --origins <id,id,...> --destinations <id,id,...>
```

**Output:** `{ "origins", "destinations", "distances" }`. Distances are a 2D array; -1.0 for unreachable pairs.

#### `snap`

Snap a coordinate to the nearest road edge.

```
gravel snap --graph <.gravel.meta> --lat <lat> --lon <lon>
            [--max-distance <meters>]     Default: 500
```

**Output:** `{ "snapped_lat", "snapped_lon", "snap_distance_meters", "edge_source", "edge_target", "t", "is_exact_node" }`.

### Fragility

#### `route-fragility`

Edge fragility for every edge on the shortest s-t path.

```
gravel route-fragility --graph <.gravel.meta> --ch <.gravel.ch>
                       --from <node_id> --to <node_id>
```

**Output:** `{ "primary_distance", "primary_path", "edge_fragilities": [...], "bottleneck": {...} }`.

#### `batch-fragility`

Batch fragility for multiple O-D pairs.

```
gravel batch-fragility --graph <.gravel.meta> --ch <.gravel.ch>
                       --pairs <pairs.csv>
```

`pairs.csv` format: one `source,target` per line. Lines starting with `#` are comments.

**Output:** JSON array with per-pair `{ "from", "to", "primary_distance", "bottleneck_edge", "bottleneck_ratio", "num_path_edges" }`.

#### `county-fragility`

Full county-level fragility analysis.

```
gravel county-fragility --graph <.gravel.meta> --ch <.gravel.ch>
                        --polygon <geojson>
    [--samples <n>]              O-D sample count (default: 100)
    [--betweenness-samples <n>]  Betweenness sources, 0=exact (default: 100)
    [--seed <n>]                 Random seed (default: 42)
```

`--polygon` is a GeoJSON Feature file with `geometry.coordinates[0]` containing the ring. Coordinates are [lon, lat] per GeoJSON convention.

**Output:** `{ "composite_index", "subgraph_nodes", "subgraph_edges", "entry_point_count", "bridges_count", "algebraic_connectivity", "kirchhoff_index", "accessibility_score", "sampled_fragilities_count" }`.

#### `county-index`

Outputs just the composite index number (no JSON). Suitable for piping.

```
gravel county-index --graph <.gravel.meta> --ch <.gravel.ch>
                    --polygon <geojson>
    [--samples <n>]   [--seed <n>]
```

**Output:** A single floating-point number on stdout.

#### `location-fragility`

Isolation risk for a specific location.

```
gravel location-fragility --graph <.gravel.meta> --ch <.gravel.ch>
                          --lat <latitude> --lon <longitude>
    [--radius-miles <n>]   Search radius in miles (default: 50)
    [--removal-frac <f>]   Fraction of shortest-path edges to remove (default: 0.10)
    [--strategy <s>]       monte-carlo (default) | greedy-betweenness | greedy-fragility
    [--mc-runs <n>]        Monte Carlo trials (default: 60)
    [--seed <n>]           Random seed (default: 42)
```

**Output:** `{ "isolation_risk", "baseline_isolation_risk", "auc_normalized", "directional_coverage", "directional_asymmetry", "reachable_nodes", "sp_edges_total", "sp_edges_removed", "subgraph_nodes", "subgraph_edges", "curve": [{ "k", "mean_isolation_risk", "std" }] }`.

### Simplification

#### `simplify`

Reduce graph size with configurable stages and degradation estimation.

```
gravel simplify --graph <.gravel.meta> [options]

Stages:
    --no-degree2                Disable degree-2 contraction (on by default; lossless for junction routes)
    --ch <.gravel.ch>          Required for CH pruning and degradation
    --ch-keep-fraction <F>      Keep top F by CH level (e.g., 0.7 = top 70%)
    --no-preserve-bridges       Allow pruning bridge endpoints

Degradation:
    --degradation-samples <N>   O-D pairs to sample (default: 1000)
    --no-degradation            Skip degradation estimation
    --seed <N>                  Random seed (default: 42)

Output:
    --output <path>             Save simplified graph to .gravel.meta
```

**Output:** JSON with `{ "original_nodes", "original_edges", "simplified_nodes", "simplified_edges", "node_reduction_pct", "edge_reduction_pct", "degradation": {...} }`.

### Validation

#### `validate`

Validate CH correctness against reference Dijkstra.

```
gravel validate --graph <.gravel.meta> --ch <.gravel.ch>
    [--mode sampled|exhaustive]   Default: sampled
    [--pairs <n>]                 Number of pairs for sampled mode (default: 10000)
```

**Output:** `{ "passed", "pairs_tested", "mismatches", "max_absolute_error", "failures": [...] }`.

---

## 16. Scale Limits and Constraints

### Node and Edge Limits

| Constraint | Limit | Reason |
|------------|-------|--------|
| Max nodes | 2^32 - 2 (4.29 billion) | `NodeID = uint32_t`, `INVALID_NODE` reserves max value. |
| Max edges | 2^32 - 1 (4.29 billion) | `EdgeID = uint32_t`. |
| Practical node limit | ~50 million | Memory and CH build time. |

### Memory Formulas

**ArrayGraph:**
```
offsets:  (V + 1) * 4 bytes
targets:  E * 4 bytes
weights:  E * 8 bytes
coords:   V * 16 bytes  (if present)
Total:    ~12E + 20V bytes
```

**ContractionResult (additional to graph):**
```
up/down graphs:   ~2 * (V_overlay + 1) * 4 + 2 * E_overlay * (4 + 8 + 4) bytes
node_levels:      V * 4 bytes
order:            V * 4 bytes
unpack_map:       ~E_overlay * 16 bytes (hash map overhead)
```

E_overlay is typically 3-5x the original edge count.

**ShortcutIndex:**
```
~E_overlay * 24 bytes (reverse map entries + vectors)
```

**LandmarkData:**
```
2 * num_landmarks * V * 8 bytes
Example: 16 landmarks, 1M nodes = 256 MB
```

### Algorithm Complexity

| Algorithm | Time | Space | Scale Suitability |
|-----------|------|-------|------------------|
| CH build | O(V log V * witness_limit) | O(V + E_overlay) | Continental |
| CH query | O(k), k ~ 1000 | O(V) workspace | Continental |
| CH distance matrix | O(\|O\| * \|D\| * k) | O(V) per thread | Continental |
| Route fragility | O(path_len * k) | O(V + E_overlay) | Continental |
| Batch fragility | O(pairs * path_len * k) | O(V + E_overlay) per thread | Continental |
| Hershberger-Suri | O(m + n log n) | O(V + E) | County/state |
| Bernstein approx | O((m + n log n) * log n / eps) | O(V + E) | County/state |
| Bridges (Tarjan) | O(V + E) | O(V + E) | Any |
| Algebraic connectivity | O(V^2) eigendecomposition | O(V^2) | County only |
| Edge betweenness (exact) | O(V * (V + E)) | O(V + E) | County only |
| Edge betweenness (sampled) | O(samples * (V + E)) | O(V + E) | State/national |
| Kirchhoff index | O(probes * solver) | O(V^2) for direct, O(V) for stochastic | County/state |
| Natural connectivity | O(probes * steps * E) | O(V * steps) | State |
| Landmarks precompute | O(L * (V + E log V)) | O(L * V) | Continental |
| Snap (single) | O(log E) R-tree + O(k) projection | O(E) for index | Continental |
| Simplification | O(V + E) per stage | O(V + E) | Continental |

### Spectral Metric Limits

The spectral metrics (algebraic connectivity, Kirchhoff index, natural connectivity) use Eigen/Spectra for dense eigendecomposition or Lanczos iteration. Practical limits:

| Metric | Direct computation | Stochastic approximation |
|--------|--------------------|--------------------------|
| Algebraic connectivity | < ~50,000 nodes | Not available (uses Spectra) |
| Kirchhoff index | < 1,000 nodes (direct) | Any size (Hutchinson's) |
| Natural connectivity | N/A | Any size (Lanczos quadrature) |

For county-level analysis (typically 5,000-50,000 nodes after subgraph extraction), all spectral metrics are feasible. For state-scale or larger, only the stochastic approximations (Kirchhoff, natural connectivity) and sampled betweenness are practical.

---

## 17. Further County and Location Analysis

### 17.1 Fragility Distribution Statistics

Defined in `gravel/analysis/county_fragility.h`. Fields on `CountyFragilityResult`.

**Why:** The composite index reduces a county's fragility to a single number, but the *shape* of the fragility distribution matters. A county where the median bottleneck ratio is 1.1 but the 99th percentile is 15.0 has a few catastrophically fragile routes hidden inside an otherwise resilient network. These tail routes are precisely the ones that fail during disasters. Percentile fields expose the distribution so researchers can distinguish "uniformly moderate fragility" from "mostly fine with a few catastrophic routes."

#### New Result Fields

| Field | Type | Description |
|-------|------|-------------|
| `fragility_p25` | `double` | 25th percentile bottleneck ratio across sampled O-D pairs. |
| `fragility_p50` | `double` | Median bottleneck ratio. The "typical" route fragility. |
| `fragility_p75` | `double` | 75th percentile. |
| `fragility_p90` | `double` | 90th percentile -- the "bad day" routes. |
| `fragility_p99` | `double` | 99th percentile -- worst-case routes in the sample. |

These are computed from the `sampled_fragilities` vector and populated automatically by `county_fragility_index()`.

For each route, every road on it is closed in turn (one at a time, with any `blocked_edges` closed throughout), and the bottleneck ratio is the longest detour divided by the intact length. Only roads inside the boundary are used for detours. A parallel road stays open when its twin closes.

**Dead-end access is set aside.** The roads from the origin up to the first one that has a way around it are not closed, and likewise back from the destination. Most trips start or end on such a stretch (`dead_end_fraction`), and closing those roads would put nearly every route at infinity. A trip made up entirely of them counts as having no way around. Dead ends are judged on the intact network, so one that `blocked_edges` creates still counts as damage.

**Infinite values are still common.** `no_detour_fraction` is the share of routes that one closure severs, and any percentile past that share is infinite. With 1,000 sampled pairs per area:

| Area | Dead-end access | No way around | p25 / p50 / p75 |
|---|---|---|---|
| Asheville core, NC | 66% | 24% | 1.21 / 1.42 / 2.87 |
| Black Mountain, NC | 83% | 57% | 1.47 / inf / inf |
| Bryson City, NC | 78% | 60% | 1.88 / inf / inf |
| Cherokee, NC | 92% | 73% | 3.07 / inf / inf |

#### Interpretation Guide

- **p50 near 1.0:** Most routes have good alternatives. The network is resilient for typical travel.
- **p90 >> p50:** A meaningful fraction of routes become much longer when their bottleneck fails. Indicates pockets of vulnerability.
- **p99 = INF:** At least 1% of sampled routes cross a bridge with no alternative. These routes become impossible if the bridge fails.
- **p90 close to p50:** Fragility is evenly distributed. No hidden tail risk.

#### Example

```cpp
auto result = county_fragility_index(graph, ch, idx, config);

// Distribution reveals hidden structure
std::cout << "Median bottleneck ratio: " << result.fragility_p50 << "\n";
std::cout << "90th percentile: " << result.fragility_p90 << "\n";
std::cout << "99th percentile: " << result.fragility_p99 << "\n";

// Flag counties with hidden tail risk
if (result.fragility_p99 > 5.0 * result.fragility_p50) {
    std::cout << "WARNING: tail routes are dramatically more fragile than typical\n";
}
```

---

### 17.2 Directional Asymmetry

Defined in `gravel/analysis/location_fragility.h`. Fields on `LocationFragilityResult`.

**Why:** A location with isolation_risk=0.4 might be equally fragile in all directions (uniform risk) or extremely fragile northward but resilient southward (asymmetric risk). For evacuation planning, the difference is critical: asymmetric fragility means some escape directions are far more vulnerable than others. The Herfindahl-Hirschman Index (HHI) of fragility concentration across compass bins quantifies this asymmetry in a single number.

#### New Result Fields

| Field | Type | Description |
|-------|------|-------------|
| `directional_fragility` | `vector<double>` | Per-bin average bottleneck fragility ratio. One entry per `angular_bins` (default 8). Reveals which compass directions have the most fragile routes. |
| `directional_asymmetry` | `double` | HHI of fragility concentration across directions. Range: [1/angular_bins, 1.0]. |

#### Interpretation Guide

With the default 8 angular bins:

| HHI Value | Meaning |
|-----------|---------|
| ~0.125 (= 1/8) | Perfectly uniform fragility across all directions. No directional bias. |
| 0.15 - 0.25 | Mild asymmetry. Some directions slightly more fragile. |
| 0.25 - 0.40 | Significant asymmetry. Fragility is concentrated in a few directions. Worth investigating which compass sectors drive the risk. |
| > 0.40 | Severe asymmetry. Fragility dominated by one or two directions. This is common for coastal or mountain-pass locations where one direction has no alternative routes. |

**Evacuation relevance:** An HHI of 0.4 with the high-fragility bin pointing east means the eastward evacuation corridor is much more vulnerable than other directions. Emergency planners should prioritize alternative routing or pre-positioned resources along that corridor.

#### Example

```cpp
auto result = location_fragility(graph, ch, idx, config);

// Per-direction fragility (one per compass bin)
for (size_t i = 0; i < result.directional_fragility.size(); ++i) {
    double bearing = i * (360.0 / result.directional_fragility.size());
    std::cout << "Bearing " << bearing << "deg: ratio=" << result.directional_fragility[i] << "\n";
}

// Asymmetry summary
std::cout << "Directional asymmetry (HHI): " << result.directional_asymmetry << "\n";
if (result.directional_asymmetry > 0.3) {
    std::cout << "Significant directional concentration of fragility\n";
}
```

---

### 17.3 Bridge Replacement Cost

Defined in `gravel/simplify/bridges.h`. A field on `BridgeResult` and the function `compute_bridge_costs()`.

**Why:** A bridge with a 30-second detour around a park is not the same threat as a bridge over a river gorge with no alternative. Replacement cost (the shortest detour when the bridge is removed) bridges the gap between binary bridge detection and actual criticality. A bridge with `replacement_cost = INF` truly disconnects the graph; one with `replacement_cost = 45.0` seconds has a minor detour.

#### New Result Field

| Field | Type | Description |
|-------|------|-------------|
| `replacement_costs` | `vector<Weight>` | Parallel to `bridges`. Shortest detour time (seconds) when this bridge is removed. `INF_WEIGHT` if the bridge disconnects the graph. Empty after `find_bridges()` alone -- populated by `compute_bridge_costs()`. |

#### Function

```cpp
void compute_bridge_costs(
    BridgeResult& bridges,
    const ArrayGraph& graph,
    const ContractionResult& ch,
    const ShortcutIndex& idx);
```

For each bridge {u, v}, runs a blocked CH query from u to v with {u,v} removed. The result populates `bridges.replacement_costs` in parallel with `bridges.bridges`.

| Parameter | Type | Description |
|-----------|------|-------------|
| `bridges` | `BridgeResult&` | In/out. Must have `bridges.bridges` populated (from `find_bridges()`). `replacement_costs` is populated on return. |
| `graph` | `const ArrayGraph&` | The graph. |
| `ch` | `const ContractionResult&` | Pre-built contraction hierarchy. |
| `idx` | `const ShortcutIndex&` | Shortcut index for blocked queries. |

#### Example

```cpp
auto bridges = find_bridges(graph);
compute_bridge_costs(bridges, graph, ch, idx);

for (size_t i = 0; i < bridges.bridges.size(); ++i) {
    auto [u, v] = bridges.bridges[i];
    auto cost = bridges.replacement_costs[i];
    if (cost == INF_WEIGHT) {
        std::cout << "Bridge " << u << "-" << v << ": DISCONNECTS graph\n";
    } else {
        std::cout << "Bridge " << u << "-" << v << ": detour=" << cost << "s\n";
    }
}
```

---

### 17.4 Bridge Classification

Defined in `gravel/simplify/bridge_classification.h`.

**Why:** When edges are filtered (e.g., keeping only tertiary+ roads), some edges that are NOT bridges in the full graph become bridges in the filtered subgraph. These "filter-induced bridges" are artifacts of the filtering decision, not genuine structural vulnerabilities. Reporting "county X has 12 bridges" when 8 of them are artifacts of dropping residential roads is misleading. This classification distinguishes real structural bridges from filter artifacts, which matters for both data quality reporting and research validity.

#### BridgeType

| Value | Description |
|-------|-------------|
| `STRUCTURAL` (0) | Bridge in both the full and filtered graph. A real structural vulnerability. |
| `FILTER_INDUCED` (1) | Bridge only in the filtered graph. An artifact: alternative paths exist via lower-class roads that were removed by filtering. |

#### BridgeClassification

| Field | Type | Description |
|-------|------|-------------|
| `bridges` | `vector<pair<NodeID, NodeID>>` | All bridges found in the filtered graph. |
| `types` | `vector<BridgeType>` | Parallel to `bridges`. Classification of each bridge. |
| `structural_count` | `uint32_t` | Count of `STRUCTURAL` bridges. |
| `filter_induced_count` | `uint32_t` | Count of `FILTER_INDUCED` bridges. |

#### Function

```cpp
// Python: gravel.classify_bridges(graph, filter), where filter is the result of
// gravel.make_category_filter or any function edge_index -> bool.
BridgeClassification classify_bridges(
    const ArrayGraph& graph,
    const std::function<bool(uint32_t)>& edge_filter);
```

| Parameter | Type | Description |
|-----------|------|-------------|
| `graph` | `const ArrayGraph&` | The full (unfiltered) graph. |
| `edge_filter` | `function<bool(uint32_t)>` | Predicate: CSR edge index -> true to keep. Same predicate used for graph simplification edge filtering. |

**Algorithm:** Runs `find_bridges()` on both the full graph and a filtered subgraph, then classifies each filtered bridge by checking whether it also appears in the full graph's bridge set.

#### Example

```cpp
auto labels = EdgeCategoryLabels::from_strings(highway_tags, EdgeCategoryLabels::osm_road_ranks());
auto filter = make_category_filter(labels, 4);  // keep tertiary+

auto classification = classify_bridges(graph, filter);
std::cout << "Structural bridges: " << classification.structural_count << "\n";
std::cout << "Filter-induced (artifacts): " << classification.filter_induced_count << "\n";
std::cout << "Total in filtered graph: " << classification.bridges.size() << "\n";
```

**Methodology note:** Always report both counts when publishing bridge statistics on filtered graphs. The ratio `filter_induced_count / total` serves as a data-quality indicator: a high ratio suggests the filtering threshold is aggressive enough to create false bridge signals.

---

### 17.5 Population-Weighted OD Sampling

Defined in `gravel/analysis/od_sampling.h`. A field on `SamplingConfig` and on `CountyFragilityConfig`,
in C++ and Python. For isolation of a single
place, see `LocationFragilityConfig.node_weights`.

**Why:** Uniform node sampling treats every graph node equally, but road networks have far more nodes along residential cul-de-sacs than near hospitals, shelters, and highway interchanges. This over-represents low-traffic dead-end roads relative to their actual human significance. Population-weighted sampling (using any external importance measure — population density, facility locations, traffic counts) ensures that fragility is measured for the routes that matter most.

#### New Config Field

**On `SamplingConfig`:**

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `node_weights` | `vector<double>` | empty | Optional per-node importance weights. When non-empty, must have `graph.node_count()` finite, non-negative entries, at least two of them positive; anything else throws `std::invalid_argument`. Nodes are sampled proportionally to their weight. Higher weight = more likely to be selected as origin or destination. Empty = uniform sampling. |

**On `CountyFragilityConfig`:**

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `node_weights` | `vector<double>` | empty | Per-node importance weights indexed by ORIGINAL graph node IDs (before subgraph extraction). Weights for nodes outside the polygon boundary are ignored. Same validity rules, with two positive weights needed inside the boundary. With a simplified `AnalysisContext`, contracted nodes pass their weight on (`carry_node_weights`). Progressive elimination samples its O-D pairs by `base_config.node_weights` too. Empty = uniform sampling. |

**What the county weights change.** They decide which O-D pairs land in `sampled_fragilities` and hence
the `fragility_p*` percentiles and the route-fragility part of `composite_index`.

#### Example

```cpp
// Load importance weights (e.g., population density, facility locations, traffic counts)
std::vector<double> pop_weights(graph.node_count(), 0.0);
// ... populate from Census data ...

// Network-level sampling
SamplingConfig sconfig;
sconfig.total_samples = 1000;
sconfig.node_weights = pop_weights;
auto pairs = stratified_sample(graph, ch, sconfig);

// County-level analysis with population weighting
CountyFragilityConfig cconfig;
cconfig.boundary = county_polygon;
cconfig.node_weights = pop_weights;
auto result = county_fragility_index(graph, ch, idx, cconfig);
```

---

### 17.6 Scenario Fragility (Hazard Footprint)

Defined in `gravel/analysis/scenario_fragility.h`.

**Why:** Real-world disruptions don't happen to abstract networks — they happen to specific geographic regions. The question is not "how fragile is this network?" but "how fragile does this network become when a specific event removes edge set S?" This module computes county fragility on a degraded network (edges blocked by a hazard footprint polygon) and reports the delta versus baseline. Use cases include flood inundation zones, wildfire perimeters, landslide corridors, or any scenario where a set of edges becomes impassable.

#### Workflow

1. Define a hazard footprint (flood polygon, wildfire perimeter, etc.).
2. Convert the footprint to a set of blocked edges via `edges_in_polygon()`.
3. Run `scenario_fragility()` which computes baseline, removes edges, and recomputes.
4. Compare `delta_composite` and `relative_change` to measure the event's impact.

#### ScenarioConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `baseline` | `CountyFragilityConfig` | (required) | Baseline county fragility configuration (polygon, samples, weights). |
| `blocked_edges` | `vector<pair<NodeID, NodeID>>` | empty | Edges to treat as blocked in the scenario. Each pair is (u, v) in original graph node IDs. |
| `hazard_footprint` | `Polygon` | empty | Alternative: provide a hazard polygon and auto-detect blocked edges. If non-empty AND `blocked_edges` is empty, `edges_in_polygon()` is called automatically. |
| `hazard_rule` | `HazardRule` | `INTERSECTS` | Which edges `hazard_footprint` blocks (below). |
| `edge_geometry` | `EdgeGeometry` | empty | Optional road shapes for `HazardRule::INTERSECTS`, CSR-aligned to the graph. Empty = straight segments. |
| `elevated` | `vector<uint8_t>` | empty | Optional flags for roads `hazard_footprint` passes under (road bridges, below): one per edge, or one per point of `edge_geometry`. Empty = none. |

#### HazardRule

| Value | An edge is in the zone when… |
|-------|------------------------------|
| `BOTH_ENDPOINTS` | both endpoints lie inside it. Misses roads that cross the zone without ending in it. |
| `INTERSECTS` (default) | any part of the edge touches it, whether or not a node lies inside. Uses the stored `EdgeGeometry` polyline when one is passed, else the straight line between the endpoints. |

`BOTH_ENDPOINTS` under-counts narrow zones badly. On Swain County, NC with random 3 km strips it catches
about 48% of the crossed edges when the strip is 20 m wide and 89% at 150 m.

On a simplified graph, pass its `edge_geometry`. One edge there can stand for miles of bent road, and
without the shape the test uses a straight line between its ends.

**Bridges.** `INTERSECTS` works in plan view, so a road bridge over a flood zone counts as flooded unless you say
otherwise. **This can dominate the result.** On the full road map of central Asheville, with 90% closure in the 100-year
floodplain, flooding severs 77 to 84% of trips if bridges flood and 45 to 48% if they stay open (five random draws). To
keep them open, pass `elevated`:

```python
from gravel.datasets import nfhl, osm

g, md = osm.load_with_metadata("county.osm.pbf")
bridges = osm.elevated_edges(md)                         # one bool per edge, from the OSM `bridge` tag
probs = nfhl.edge_probabilities(g, flood, elevated=bridges)
```

On a simplified graph one edge can be part bridge and part ordinary road. Give the flags to `simplify_graph`, and only the
bridge part stays open:

```python
cfg = gravel.SimplificationConfig()
cfg.elevated_edges = bridges
s = gravel.simplify_graph(g, config=cfg)
shape = s.edge_geometry
probs = nfhl.edge_probabilities(s.graph, flood, geometry=shape, elevated=shape.elevated)
```

- `elevated` takes one flag per edge, or one per point of `geometry`. A flagged stretch is never in a zone. The approach
  roads at either end still are, if the zone reaches them. Any other length, or an empty array, is an error.
- Under `BOTH_ENDPOINTS` an edge is spared only when all of it is elevated.
- **It assumes every deck stays above the water.** Severe floods do overtop and wash out bridges, so compare both answers.
- `hazard_edge_probabilities`, `edges_in_polygon`, `ScenarioConfig` and the flood module take it. The earthquake, drought
  and risk-index modules do not: a bridge is no safer there.
- "Elevated" means a physical bridge. Elsewhere in Gravel a *bridge* is an edge whose loss splits the network
  (`find_bridges`), and most of those are ordinary roads.
- The share of trips severed depends on what counts as a place. On the simplified Asheville map only junctions count, not
  every bend in a road, and the same flood severs 78 to 87% with bridges flooded and 60 to 68% with them open. Compare
  results only between graphs built the same way.

#### ScenarioResult

| Field | Type | Description |
|-------|------|-------------|
| `baseline` | `CountyFragilityResult` | Full fragility result for the unmodified network. |
| `scenario` | `CountyFragilityResult` | Full fragility result with blocked edges removed. |
| `delta_composite` | `double` | `scenario.composite_index - baseline.composite_index`. Positive = fragility increased. |
| `relative_change` | `double` | `delta / baseline` (if baseline > 0). 0.25 means a 25% increase in fragility. |
| `edges_blocked` | `uint32_t` | Number of edges removed in the scenario. |
| `bridges_blocked` | `uint32_t` | Number of bridges among the blocked edges (critical failures). |

#### Functions

```cpp
ScenarioResult scenario_fragility(
    const ArrayGraph& graph,
    const ContractionResult& ch,
    const ShortcutIndex& idx,
    const ScenarioConfig& config);
```

Computes county fragility on the original network (baseline), then removes the blocked edges, rebuilds the CH, and recomputes fragility (scenario). Reports the delta between the two.

```cpp
std::vector<std::pair<NodeID, NodeID>> edges_in_polygon(
    const ArrayGraph& graph,
    const Polygon& polygon,
    HazardRule rule = HazardRule::INTERSECTS,
    const EdgeGeometry* geometry = nullptr,
    std::span<const uint8_t> elevated = {});
```

Finds all graph edges inside a polygon under `rule`, as (u, v) pairs in CSR order. Useful for converting a hazard footprint into a set of blocked edges. Node pairs cannot tell parallel edges apart, so blocking (u, v) closes every edge between u and v. A non-empty `geometry` whose edge count differs from the graph's throws `std::invalid_argument` (`ValueError` in Python), and so does an `elevated` that fits neither the edges nor the points of `geometry`.

#### Example

```cpp
// Define a flood polygon
Polygon flood_zone;
flood_zone.vertices = {{35.4, -83.5}, {35.4, -83.3}, {35.5, -83.3}, {35.5, -83.5}, {35.4, -83.5}};

// Find affected edges
auto blocked = edges_in_polygon(graph, flood_zone);

// Run scenario analysis
ScenarioConfig cfg;
cfg.baseline.boundary = county_polygon;
cfg.baseline.od_sample_count = 200;
cfg.blocked_edges = blocked;

auto result = scenario_fragility(graph, ch, idx, cfg);
std::cout << "Baseline composite: " << result.baseline.composite_index << "\n";
std::cout << "Scenario composite: " << result.scenario.composite_index << "\n";
std::cout << "Delta: +" << result.delta_composite << "\n";
std::cout << "Relative change: " << (result.relative_change * 100) << "%\n";
std::cout << "Edges blocked: " << result.edges_blocked << "\n";
std::cout << "Bridges blocked: " << result.bridges_blocked << "\n";
```

**Alternative:** Provide `hazard_footprint` instead of `blocked_edges` to have edges auto-detected:

```cpp
ScenarioConfig cfg;
cfg.baseline.boundary = county_polygon;
cfg.hazard_footprint = flood_zone;  // edges_in_polygon() called internally
auto result = scenario_fragility(graph, ch, idx, cfg);
```

---

### 17.7 Ensemble Fragility (Sampling Variance)

Defined in `gravel/analysis/uncertainty.h`.

**Why:** The O-D sampling in `county_fragility_index()` uses a finite number of pairs (default 100). Different random seeds select different pairs, producing different composite scores. If the score changes substantially across seeds, the sample count is too low for stable rankings. The ensemble approach runs N independent realizations and reports mean +/- standard deviation, providing a confidence interval on the score. This is a standard robustness check per the OECD Handbook on Constructing Composite Indicators (2008).

#### EnsembleConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `base_config` | `CountyFragilityConfig` | (required) | The county fragility configuration to run repeatedly. |
| `num_runs` | `uint32_t` | `20` | Number of independent realizations. |
| `base_seed` | `uint64_t` | `42` | Seeds are `base_seed`, `base_seed+1`, ..., `base_seed+num_runs-1`. |

#### UncertaintyResult

| Field | Type | Description |
|-------|------|-------------|
| `ensemble` | `vector<CountyFragilityResult>` | All N individual results for detailed inspection. |
| `mean_composite` | `double` | Mean composite_index across runs. |
| `std_composite` | `double` | Standard deviation of composite_index. |
| `min_composite` | `double` | Minimum composite_index observed. |
| `max_composite` | `double` | Maximum composite_index observed. |
| `composite_p25` | `double` | 25th percentile. |
| `composite_p50` | `double` | Median. |
| `composite_p75` | `double` | 75th percentile. |
| `coefficient_of_variation` | `double` | `std / mean`. Values > 0.1 suggest the sample count is too low for stable rankings. |

#### Function

```cpp
UncertaintyResult ensemble_fragility(
    const ArrayGraph& graph,
    const ContractionResult& ch,
    const ShortcutIndex& idx,
    const EnsembleConfig& config);
```

Runs `county_fragility_index()` N times with different random seeds. Measures sampling variance in the composite score.

#### Interpretation Guide

| CV Value | Interpretation |
|----------|---------------|
| < 0.05 | Highly stable. Rankings are robust to sampling noise. |
| 0.05 - 0.10 | Acceptable for most research. Report mean +/- SD. |
| > 0.10 | Unstable. Increase `od_sample_count` or `num_runs`. Rankings may change across random seeds. |

#### Example

```cpp
EnsembleConfig ecfg;
ecfg.base_config = county_config;
ecfg.num_runs = 20;
ecfg.base_seed = 42;

auto ens = ensemble_fragility(graph, ch, idx, ecfg);

std::cout << "Composite: " << ens.mean_composite << " +/- " << ens.std_composite << "\n";
std::cout << "CV: " << ens.coefficient_of_variation << "\n";
std::cout << "Range: [" << ens.min_composite << ", " << ens.max_composite << "]\n";

if (ens.coefficient_of_variation > 0.10) {
    std::cout << "WARNING: high sampling variance, increase od_sample_count\n";
}
```

---

### 17.8 Weight Sensitivity Analysis

Defined in `gravel/analysis/uncertainty.h`.

**Why:** The composite weights (bridge=0.30, connectivity=0.25, accessibility=0.25, fragility=0.20) are modeling choices, not physical constants. A county that ranks 10th under default weights but 3rd under slight perturbations has an unstable ranking. Weight sensitivity analysis perturbs each weight and measures how much the composite changes. This is a standard robustness check for composite indices (see OECD Handbook on Constructing Composite Indicators, 2008).

**Methodology:** One-at-a-time (OAT) perturbation. For each of the 4 composite weights, the weight is varied across a grid while the other 3 are held at base values and renormalized to sum to 1.0. The sensitivity is the approximate partial derivative of the composite score with respect to each weight.

#### WeightSensitivityConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `base_config` | `CountyFragilityConfig` | (required) | The county fragility configuration to perturb. |
| `perturbation_range` | `double` | `0.2` | Each weight varies by +/-this fraction. Default 0.2 means bridge_weight varies from 0.24 to 0.36 (+/-20% of 0.30). |
| `grid_points` | `uint32_t` | `5` | Evaluation points per weight dimension. 5 points means: -20%, -10%, 0%, +10%, +20%. |

#### WeightSensitivityResult

| Field | Type | Description |
|-------|------|-------------|
| `sensitivity_bridge` | `double` | Sensitivity of composite_index to bridge weight. Higher = score is more dependent on this weight choice. |
| `sensitivity_connectivity` | `double` | Sensitivity to connectivity weight. |
| `sensitivity_accessibility` | `double` | Sensitivity to accessibility weight. |
| `sensitivity_fragility` | `double` | Sensitivity to fragility weight. |
| `composite_min` | `double` | Minimum composite_index observed across all weight perturbations. |
| `composite_max` | `double` | Maximum composite_index observed across all perturbations. |
| `weight_grid` | `vector<CountyFragilityWeights>` | All evaluated weight configurations. |
| `composite_values` | `vector<double>` | Composite scores parallel to `weight_grid`. |

Sensitivity is computed as: `(composite_max - composite_min) / (2 * perturbation_range * base_weight)`.

#### Function

```cpp
WeightSensitivityResult weight_sensitivity(
    const ArrayGraph& graph,
    const ContractionResult& ch,
    const ShortcutIndex& idx,
    const WeightSensitivityConfig& config);
```

#### Example

```cpp
WeightSensitivityConfig wcfg;
wcfg.base_config = county_config;
wcfg.perturbation_range = 0.2;
wcfg.grid_points = 5;

auto ws = weight_sensitivity(graph, ch, idx, wcfg);

std::cout << "Sensitivity to bridge weight: " << ws.sensitivity_bridge << "\n";
std::cout << "Sensitivity to connectivity: " << ws.sensitivity_connectivity << "\n";
std::cout << "Sensitivity to accessibility: " << ws.sensitivity_accessibility << "\n";
std::cout << "Sensitivity to fragility: " << ws.sensitivity_fragility << "\n";
std::cout << "Composite range: [" << ws.composite_min << ", " << ws.composite_max << "]\n";
```

**Interpretation:** If `sensitivity_bridge` is much larger than the others, the composite ranking depends heavily on how much weight is given to bridges. Report sensitivity values alongside rankings so that consumers of the analysis can assess robustness.

---

### 17.9 Edge Confidence

Defined in `gravel/geo/edge_confidence.h`.

**Why:** OSM data quality varies: a road tagged in 2008 with no name is less reliable than a well-mapped motorway updated recently. If a bridge finding rests on a low-confidence edge, the finding itself is uncertain. Propagating confidence through fragility analysis lets you report "this county has 5 high-confidence bridges and 3 low-confidence bridges" rather than just "8 bridges." The confidence score is a heuristic, not ground truth, but it captures observable data quality signals.

#### EdgeConfidence

| Field | Type | Description |
|-------|------|-------------|
| `scores` | `vector<double>` | One per directed edge in CSR order. Range [0.0, 1.0]. Higher = more confident. |

**Method: `weight_multiplier(uint32_t edge_index)`**

Returns a travel-time penalty multiplier for low-confidence edges:

| Confidence | Multiplier | Effect |
|------------|------------|--------|
| 1.0 | 1.0 | No penalty. |
| 0.5 | 1.5 | 50% longer assumed travel time. |
| 0.0 | 2.0 | Double travel time (maximum uncertainty). |

Formula: `multiplier = 2.0 - confidence`.

#### Scoring Heuristic

`estimate_osm_confidence()` uses an additive heuristic, clamped to [0, 1]:

| Component | Points | Signal |
|-----------|--------|--------|
| Base | +0.20 | Every edge gets credit for existing in OSM. |
| Major road class (secondary or above) | +0.25 | Major roads receive more editing attention in OSM. |
| Has name tag | +0.20 | Named roads are more likely correct. |
| Has surface tag | +0.15 | Active maintenance signal -- someone cared enough to tag surface. |
| Has lane count | +0.10 | Additional detail suggests careful mapping. |
| Has maxspeed tag | +0.10 | Speed limit tags indicate active data curation. |

A well-tagged motorway scores 1.0. An unnamed, unclassified road with no tags scores 0.20.

#### Functions

```cpp
EdgeConfidence estimate_osm_confidence(
    const ArrayGraph& graph,
    const EdgeMetadata& metadata);
```

| Parameter | Type | Description |
|-----------|------|-------------|
| `graph` | `const ArrayGraph&` | The graph (for edge count). |
| `metadata` | `const EdgeMetadata&` | Edge metadata from `load_osm_graph_with_labels()`. |

```cpp
EdgeConfidence confidence_from_array(std::vector<double> values);
```

Create from a flat array for non-OSM data or external confidence sources.

#### Example

```cpp
auto osm = load_osm_graph_with_labels(osm_config);
auto confidence = estimate_osm_confidence(*osm.graph, osm.metadata);

// Use confidence to penalize low-quality edges in routing
for (uint32_t e = 0; e < osm.graph->edge_count(); ++e) {
    double penalty = confidence.weight_multiplier(e);
    // Apply penalty to edge weight for uncertainty-aware routing
}

// Report bridge confidence
auto bridges = find_bridges(*osm.graph);
for (size_t i = 0; i < bridges.bridges.size(); ++i) {
    auto [u, v] = bridges.bridges[i];
    // Find the CSR edge index for this bridge and check confidence
    std::cout << "Bridge " << u << "-" << v
              << " confidence=" << confidence.scores[/* edge_index */] << "\n";
}
```

---

### 17.10 Multi-Scale Tiled Fragility

Defined in `gravel/analysis/tiled_fragility.h`.

**Why:** County-level fragility is a single number, but "which part of the county drives the score?" matters for both analysis and policy. A county with composite_index=0.45 might have one corner with risk 0.8 (near a single-bridge mountain pass) and everywhere else at 0.2. The tiled decomposition reveals this spatial structure, which is invisible in the aggregate score. The output is directly mappable: each tile has a center coordinate and an isolation_risk value, suitable for GeoJSON heatmap visualization.

#### TileConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `min_lat` | `double` | (required) | Southern bound of the bounding box. |
| `max_lat` | `double` | (required) | Northern bound. |
| `min_lon` | `double` | (required) | Western bound. |
| `max_lon` | `double` | (required) | Eastern bound. |
| `tile_size_meters` | `double` | `16000.0` | Approximate tile side length (~10 miles). |
| `location_config` | `LocationFragilityConfig` | (defaults) | Base config for each tile. The `center` field is overridden per tile. |

#### TileResult

| Field | Type | Description |
|-------|------|-------------|
| `center` | `Coord` | Geographic center of this tile. |
| `fragility` | `LocationFragilityResult` | Full location fragility result at this tile center. |

#### TiledFragilityResult

| Field | Type | Description |
|-------|------|-------------|
| `tiles` | `vector<TileResult>` | All tile results. |
| `rows` | `uint32_t` | Number of tile rows in the grid. |
| `cols` | `uint32_t` | Number of tile columns in the grid. |
| `mean_isolation_risk` | `double` | Mean isolation_risk across all tiles. |
| `max_isolation_risk` | `double` | Maximum isolation_risk. |
| `min_isolation_risk` | `double` | Minimum isolation_risk. |
| `max_risk_location` | `Coord` | Tile center with the highest isolation risk. |

#### Function

```cpp
TiledFragilityResult tiled_fragility_analysis(
    const ArrayGraph& graph,
    const ContractionResult& ch,
    const TileConfig& config);
```

Runs `location_fragility()` at each tile center across a spatial grid. Parallelized with OpenMP when available.

| Parameter | Type | Description |
|-----------|------|-------------|
| `graph` | `const ArrayGraph&` | Full graph with coordinates. |
| `ch` | `const ContractionResult&` | Pre-built CH. |
| `config` | `const TileConfig&` | Tile grid configuration. |

#### Example

```cpp
TileConfig tcfg;
tcfg.min_lat = 35.0; tcfg.max_lat = 36.0;
tcfg.min_lon = -84.0; tcfg.max_lon = -83.0;
tcfg.tile_size_meters = 16000.0;  // ~10 mile tiles
tcfg.location_config.radius_meters = 40000.0;
tcfg.location_config.sample_count = 50;

auto tiled = tiled_fragility_analysis(graph, ch, tcfg);

std::cout << "Grid: " << tiled.rows << " x " << tiled.cols << " tiles\n";
std::cout << "Mean isolation risk: " << tiled.mean_isolation_risk << "\n";
std::cout << "Max risk at: " << tiled.max_risk_location.lat
          << ", " << tiled.max_risk_location.lon << "\n";

// Export to GeoJSON for visualization
for (const auto& tile : tiled.tiles) {
    // Each tile.center + tile.fragility.isolation_risk -> GeoJSON point feature
}
```

**GeoJSON visualization note:** Each tile maps directly to a GeoJSON Point feature with `isolation_risk` as a property. Use a graduated color scale (green=0.0 to red=1.0) for heatmap rendering in QGIS, Mapbox, or Leaflet.

---

### 17.11 Edge Metadata (Generic Tag Storage)

Defined in `gravel/datasets/osm_graph.h`.

**Why:** Edge weights and labels keep only part of what OSM records. This preserves the raw tags -- highway, name, surface, bridge, tunnel, maxspeed, lanes, ref -- as a generic key-value store. This enables downstream analyses (bridge identification, road surface quality, edge confidence scoring) without re-parsing the PBF file.

#### EdgeMetadata

A generic per-edge metadata store indexed by CSR edge position. Holds arbitrary string key-value pairs for each directed edge.

| Field | Type | Description |
|-------|------|-------------|
| `tag_keys` | `vector<string>` | Available tag keys (e.g., `{"highway", "name", "surface"}`). |
| `tag_values` | `vector<vector<string>>` | Per-edge tag values. `tag_values[key_index][edge_index]`. Each inner vector has `graph->edge_count()` entries. |

**Methods:**

| Method | Return | Description |
|--------|--------|-------------|
| `get(key)` | `const vector<string>&` | All values for a specific tag key. Empty vector if the key does not exist. |
| `has(key)` | `bool` | Whether a tag key exists in the metadata. |

#### OSMLoadResult

| Field | Type | Description |
|-------|------|-------------|
| `graph` | `unique_ptr<ArrayGraph>` | The loaded graph. |
| `metadata` | `EdgeMetadata` | Per-edge metadata in CSR order. Contains all captured OSM tags. |

#### Function

```cpp
OSMLoadResult load_osm_graph_with_labels(const OSMConfig& config);
```

Loads an OSM graph with all edge tags preserved. Captures highway, name, surface, bridge, tunnel, maxspeed, lanes, and ref tags for every edge in CSR order.

| Parameter | Type | Description |
|-----------|------|-------------|
| `config` | `const OSMConfig&` | Same config as `load_osm_graph()`: PBF path, speed profile, bidirectional flag. |

#### Example

```cpp
OSMConfig osm_config;
osm_config.pbf_path = "tennessee.osm.pbf";
osm_config.speed_profile = SpeedProfile::car();

auto result = load_osm_graph_with_labels(osm_config);

// Access highway tags for road-class filtering
const auto& highway = result.metadata.get("highway");
auto labels = EdgeCategoryLabels::from_strings(highway, EdgeCategoryLabels::osm_road_ranks());
auto filter = make_category_filter(labels, 4);  // keep tertiary+

// Access road names
const auto& names = result.metadata.get("name");
for (uint32_t e = 0; e < result.graph->edge_count(); ++e) {
    if (!names[e].empty()) {
        // Edge e has a name
    }
}

// Access surface tags for quality analysis
const auto& surfaces = result.metadata.get("surface");

// Check if a tag exists
if (result.metadata.has("bridge")) {
    const auto& bridge_tags = result.metadata.get("bridge");
    // "yes" means the edge is tagged as a bridge in OSM
}
```

**Available tags from OSM:** highway, name, surface, bridge, tunnel, maxspeed, lanes, ref. Non-OSM graphs can use `EdgeMetadata` for any custom edge categorization by populating `tag_keys` and `tag_values` directly.

---

## 18. Progressive Elimination Fragility

Defined in `gravel/analysis/progressive_fragility.h`.

**Why:** All fragility metrics in sections 1--17 are built on single-edge failure: what happens if exactly one road closes? Real-world disruption is progressive -- a storm closes one road, then a second, then a third. Two counties with identical composite fragility at k=1 can have fundamentally different resilience profiles at k=2 or k=3. Progressive elimination answers the structural question that matters for comparative research: **how quickly does this network fall apart under progressive stress?**

The output is a **degradation curve** -- composite fragility indexed by k (number of edges removed). The curve shape, not any single point, is the primary analytical product.

---

### 18.1 The Degradation Curve

The degradation curve is a sequence of composite fragility scores:

```
f(k) = composite_fragility_index(subgraph \ S_k)
```

where `S_k` is the set of k edges removed according to the selection strategy. The curve runs from k=0 (baseline, no removals) to k=K_max (maximum removals configured by the caller).

With `GREEDY_FRAGILITY`, `f(k)` is the full `composite_index` of §7, so `f(0)` is the intact county's own
score. The other strategies score only the damage done, so for them `f(0)` is 0. Do not compare curves
across that divide.

Four qualitatively distinct curve shapes arise in practice:

| Curve Shape | Interpretation | Research Significance |
|-------------|---------------|----------------------|
| Flat then sharp jump | Resilient until a critical combination fails. Hidden threshold. | Most dangerous -- appears robust but has a specific breaking point. |
| Gradual linear rise | Each removal adds proportional fragility. No hidden thresholds. | Predictable degradation; community has time to adapt. |
| Steep initial rise then plateau | First failure is catastrophic; additional failures matter less. | Single bottleneck dominates; k=1 analysis captures most of the story. |
| Irregular / non-monotone | Fragility score is sampling-sensitive at this edge count. | Diagnostic signal -- increase OD samples or MC runs. Not a valid finding. |

Non-monotone curves are technically possible because the composite index is sampled, not exact. Genuine non-monotonicity indicates insufficient sampling, not a structural property.

---

### 18.2 Edge Selection Strategies

Three selection strategies model different failure assumptions. The caller selects via `selection_strategy`.

#### GREEDY_FRAGILITY -- Worst-Case Adversarial

At each step k=1..K_max, evaluates every remaining candidate edge and removes the one that causes the greatest composite fragility increase. Models adversarial or maximally damaging failure sequences.

**Research application:** Answers "what is the maximum damage a worst-case failure sequence could inflict?" The `removal_sequence` output identifies the specific edges that are the network's Achilles heel. Useful for infrastructure investment prioritization within a single subgraph.

Two recomputation modes are supported (see `recompute_mode`):

| Mode | Behavior | Cost per Step | Accuracy |
|------|----------|---------------|----------|
| `FULL_RECOMPUTE` (default) | Full `county_fragility_index` per candidate evaluation. | O(candidates * analysis_cost) | Exact |
| `FAST_APPROXIMATE` | Recompute only affected route fragilities; skip spectral metrics. | O(affected_routes * k) | Approximate; suitable for large subgraphs |

For K_max <= 5, `FULL_RECOMPUTE` is preferred for methodological defensibility.

#### GREEDY_BETWEENNESS -- High-Traffic Corridor Failure

Removes edges in descending order of edge betweenness centrality (computed once at baseline, held fixed). Models failure concentrated on high-traffic corridors -- the edges most likely to experience wear, congestion-related closures, or prioritized repair delays.

**Research application:** Answers "what happens when the most-used roads fail first?" Static ordering makes results interpretable and reproducible: the same edges are always removed in the same order, enabling cross-subgraph comparison. If a `BetweennessResult` is already available from a prior `county_fragility_index` call, pass it via `precomputed_betweenness` to skip recomputation; make that call with `betweenness_samples = 0`, since the county default is a sample. The ranking itself is exact unless you assign `base_config.betweenness_samples`.

#### MONTE_CARLO -- Stochastic Random Failure (Recommended)

Samples k edges uniformly at random, computes composite fragility, and repeats N times per k level to produce a distribution of outcomes. Models failure as an undirected stochastic process with no assumed mechanism.

**When to use:** Monte Carlo is the recommended strategy for broad comparative analysis. It makes no failure-mechanism assumptions, produces distributional outputs suitable for statistical comparison across subgraphs, and is the most methodologically defensible approach for published research. The IQR (p75 - p25) at each k level directly operationalizes structural robustness independent of any specific failure scenario.

**Reported per-k statistics (Monte Carlo only):**

| Field | Description |
|-------|-------------|
| `mean_composite` | Mean composite fragility across all MC runs at this k. |
| `std_composite` | Standard deviation. High SD at low k indicates a mix of critical and non-critical edges. |
| `p25`, `p50`, `p75`, `p90` | Percentile distribution. The p25--p90 spread is the most informative robustness signal. |
| `iqr` | p75 - p25. Narrow = consistent response to random failure. Wide = some combinations are catastrophic. |
| `fraction_disconnected` | Fraction of MC runs where any OD pair returned `INF_WEIGHT`. Directly measures disconnection probability. |

**Recommendation for comparative research:** Report `mean_composite` and `std_composite` in tables, `p50` in visualizations, and `fraction_disconnected` as a secondary fragility indicator. Use `iqr` as a dependent variable in regression models.

---

### 18.3 Configuration

#### SelectionStrategy Enum

```cpp
enum class SelectionStrategy {
    GREEDY_FRAGILITY,     // worst-case adversarial removal
    GREEDY_BETWEENNESS,   // highest-betweenness-first removal
    MONTE_CARLO,          // uniform random removal with repetition
};
```

#### RecomputeMode Enum

Used by `GREEDY_FRAGILITY` only.

```cpp
enum class RecomputeMode {
    FULL_RECOMPUTE,       // exact: full county_fragility_index per candidate
    FAST_APPROXIMATE,     // skip spectral metrics per candidate (faster)
};
```

#### ProgressiveFragilityConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `base_config` | `CountyFragilityConfig` | (required) | Base county fragility configuration: polygon boundary, OD sample count, weights. Applied at every k level including baseline. |
| `selection_strategy` | `SelectionStrategy` | `MONTE_CARLO` | Edge selection strategy. |
| `k_max` | `uint32_t` | `5` | Maximum edges to remove (absolute count). Ignored when `k_max_fraction > 0`. Silently capped at `subgraph_edges - 1`. |
| `k_max_fraction` | `float` | `0.0` | When > 0, sets k_max as a fraction of subgraph edges (e.g. `0.001` = 0.1%). Overrides `k_max`. Enables cross-network comparison on equal proportional terms. |
| `monte_carlo_runs` | `uint32_t` | `50` | Independent trials per k level (Monte Carlo only). |
| `base_seed` | `uint64_t` | `42` | Random seed. Trial i uses seed `base_seed + i`. |
| `edge_pool_filter` | `function<bool(uint32_t)>` | `nullptr` | Optional predicate restricting the random edge pool (Monte Carlo only). `nullptr` = all subgraph edges are candidates. Use to limit sampling to bridges, a road class, etc. |
| `sampler_config` | `optional<SamplerConfig>` | unset | Draw candidate edges with an `EdgeSampler` (§22) instead of using all of them. `edge_pool_filter` still applies first. |
| `recompute_mode` | `RecomputeMode` | `FULL_RECOMPUTE` | Greedy fragility only. Controls whether spectral metrics are recomputed per candidate evaluation. |
| `precomputed_betweenness` | `const BetweennessResult*` | `nullptr` | Greedy betweenness only. If non-null, skips betweenness recomputation and uses these scores. |
| `critical_k_threshold` | `double` | `0.7` | Fragility level that defines "critical" for `critical_k` detection. |
| `jump_detection_delta` | `double` | `0.15` | Minimum step increase (as fraction of f(0)) to flag as a discontinuous jump. |

#### K_max Guidance

Two ways to specify k_max:

**Absolute count (`k_max`):** Fixed number of edges to remove. Simple, but results are not directly comparable across networks of different sizes.

**Fractional (`k_max_fraction`):** Proportion of subgraph edges. Enables apples-to-apples comparison across networks:

```cpp
cfg.k_max_fraction = 0.001f;  // remove 0.1% of edges regardless of network size
```

| Context | Recommended k_max | k_max_fraction equivalent |
|---------|-------------------|--------------------------|
| Small rural subgraph (< 500 edges) | 3–5 | 0.006–0.010 |
| Typical county (500–5,000 edges) | 5–10 | 0.001–0.003 |
| Large urban subgraph (> 5,000 edges) | 10–20 | 0.001–0.005 |
| National comparative analysis | same fraction for all | **0.001 recommended** |

**Recommendation:** For cross-county or cross-region regression, use `k_max_fraction = 0.001`. This removes ~0.1% of each network's edges, keeping the structural impact proportional regardless of network density. A dense urban county (50K edges) and a sparse rural county (500 edges) are then both tested at the same proportional stress level.

For single-network analysis or infrastructure prioritization within one area, absolute `k_max` is more intuitive.

---

### 18.4 Result Structures

#### KLevelResult

Per-k-level statistics on the degradation curve.

| Field | Type | Populated For | Description |
|-------|------|---------------|-------------|
| `k` | `uint32_t` | all | Number of edges removed. |
| `mean_composite` | `double` | all | Mean composite fragility. Single value for greedy; mean across MC runs for Monte Carlo. |
| `std_composite` | `double` | MC only | Standard deviation across MC runs. |
| `p25`, `p50`, `p75`, `p90` | `double` | MC only | Percentile distribution of composite scores. |
| `iqr` | `double` | MC only | Interquartile range (p75 - p25). |
| `fraction_disconnected` | `double` | MC only | Fraction of MC runs with disconnected graph (any OD pair = `INF_WEIGHT`). |
| `run_values` | `vector<double>` | MC only | Full ensemble: all N composite values. |
| `removed_edge` | `pair<NodeID, NodeID>` | greedy only | Edge removed at this step. `{INVALID_NODE, INVALID_NODE}` at k=0. |

#### ProgressiveFragilityResult

| Field | Type | Description |
|-------|------|-------------|
| `curve` | `vector<KLevelResult>` | Degradation curve. `curve[0]` = baseline (k=0), `curve[k]` = result after k removals. Length = `k_max_used + 1`. |
| `auc_raw` | `double` | Raw area under the degradation curve. See [AUC Metrics](#185-auc-metrics). |
| `auc_normalized` | `double` | Scale-invariant degradation rate. |
| `auc_excess` | `double` | Excess degradation above baseline per removal step. |
| `critical_k` | `int32_t` | Smallest k where `mean_composite` exceeds `critical_k_threshold`. `-1` if never exceeded. |
| `jump_detected` | `bool` | Whether a discontinuous jump was detected in the curve. |
| `jump_at_k` | `int32_t` | k where jump occurred. `-1` if none. |
| `jump_magnitude` | `double` | Size of the jump (delta in composite index). |
| `removal_sequence` | `vector<pair<NodeID, NodeID>>` | Ordered edge removals (greedy strategies only). `removal_sequence[i]` = edge removed at k=i+1. Empty for Monte Carlo. |
| `strategy_used` | `SelectionStrategy` | Strategy that produced this result. |
| `subgraph_nodes` | `uint32_t` | Node count of extracted subgraph. |
| `subgraph_edges` | `uint32_t` | Edge count available for removal. |
| `k_max_used` | `uint32_t` | Actual K_max (may differ from config if subgraph is very small). |

---

### 18.5 AUC Metrics

The degradation curve is summarized as a scalar via area under the curve, with two normalizations for cross-subgraph comparison.

| Metric | Formula | Use Case |
|--------|---------|----------|
| `auc_raw` | `sum of f(k) for k=0..K_max` | Absolute degradation magnitude. Sensitive to both baseline and K_max. |
| `auc_normalized` | `auc_raw / (K_max + 1)` | Scale-invariant degradation rate. Comparable across subgraphs regardless of K_max. |
| `auc_excess` | `(auc_raw - f(0) * (K_max + 1)) / K_max` | Excess degradation above baseline per removal step. Controls for starting fragility. **Best for cross-subgraph regression.** |

`auc_excess` is the recommended primary dependent variable for comparative research. It captures degradation sensitivity independent of baseline fragility, allowing comparison between a high-fragility rural county and a low-fragility urban county on equal terms. A county with `auc_excess = 0.08` degrades 0.08 composite-index-units per edge removal on average above its baseline, regardless of whether that baseline is 0.2 or 0.6.

---

### 18.6 Critical K and Jump Detection

**Critical K:** The smallest k at which the fragility curve exceeds `critical_k_threshold`. Operationalizes a network's "breaking point" as a discrete value suitable for regression or clustering.

- `critical_k = 1` -- brittle. A single additional failure pushes past the threshold.
- `critical_k = 5` or `critical_k = -1` (never exceeded) -- structurally robust within the tested range.

**Jump detection:** Identifies discontinuous increases in the curve -- a delta between consecutive k values that exceeds `jump_detection_delta * f(0)`. A jump at k=2 is a qualitatively different finding from gradual linear increase, even if the final score at K_max is the same.

When `jump_detected = true`, `jump_at_k` identifies the step and `jump_magnitude` reports the delta. This directly supports research into "hidden thresholds" -- networks that appear robust until a critical combination fails.

---

### 18.7 CLI Reference

Command: `progressive-fragility`

```
gravel progressive-fragility --graph <.gravel.meta> --ch <.gravel.ch>
                              --polygon <geojson>
    --strategy <greedy-fragility|greedy-betweenness|monte-carlo>
    [--k-max <n>]                   Default: 5
    [--mc-runs <n>]                 Monte Carlo runs (default: 50)
    [--seed <n>]                    Base random seed (default: 42)
    [--recompute-mode <full|fast>]  Greedy fragility only (default: full)
    [--samples <n>]                 OD pairs per evaluation (default: 100)
    [--critical-threshold <f>]      Critical_k threshold (default: 0.7)
    [--jump-delta <f>]              Jump detection threshold (default: 0.15)
    [--output <path>]               Save JSON result to file
```

| Flag | Description | Default |
|------|-------------|---------|
| `--graph` | Path to `.gravel.meta` graph file. | (required) |
| `--ch` | Path to `.gravel.ch` contraction hierarchy file. | (required) |
| `--polygon` | GeoJSON polygon defining the analysis boundary. | (required) |
| `--strategy` | Selection strategy: `greedy-fragility`, `greedy-betweenness`, or `monte-carlo`. | (required) |
| `--k-max` | Maximum edges to remove. The fractional `k_max_fraction` is available from C++ and Python only. | 5 |
| `--mc-runs` | Independent MC trials per k level. | 50 |
| `--seed` | Base random seed. Trial i uses seed + i. | 42 |
| `--recompute-mode` | `full` or `fast`. Greedy fragility only. | `full` |
| `--samples` | OD pairs per fragility evaluation. | 100 |
| `--critical-threshold` | Fragility level defining "critical" for `critical_k`. | 0.7 |
| `--jump-delta` | Minimum step increase (fraction of f(0)) to flag as jump. | 0.15 |
| `--output` | Write JSON result to this path instead of stdout. | stdout |

**Example -- all three strategies on the same county:**

```bash
# Monte Carlo (comparative research default)
gravel progressive-fragility --graph nc.gravel.meta --ch nc.gravel.ch \
    --polygon jackson_county.geojson --strategy monte-carlo \
    --k-max 5 --mc-runs 50 --samples 200

# Greedy betweenness (high-traffic corridor failure)
gravel progressive-fragility --graph nc.gravel.meta --ch nc.gravel.ch \
    --polygon jackson_county.geojson --strategy greedy-betweenness \
    --k-max 5

# Greedy fragility (worst-case adversarial)
gravel progressive-fragility --graph nc.gravel.meta --ch nc.gravel.ch \
    --polygon jackson_county.geojson --strategy greedy-fragility \
    --k-max 5 --recompute-mode full
```

---

### 18.8 Code Example

Monte Carlo progressive elimination (recommended for comparative research):

```cpp
#include "gravel/analysis/progressive_fragility.h"

ProgressiveFragilityConfig cfg;
cfg.base_config.boundary        = county_polygon;
cfg.base_config.od_sample_count = 50;
cfg.base_config.seed            = 42;

cfg.selection_strategy = SelectionStrategy::MONTE_CARLO;
cfg.k_max_fraction     = 0.001f;   // remove 0.1% of subgraph edges
cfg.monte_carlo_runs   = 30;
cfg.base_seed          = 42;

auto result = progressive_fragility(graph, ch, idx, cfg);

// Degradation curve: composite score 0=intact, 1=fully degraded
// composite = 0.6*(1-reachability) + 0.4*min(1, (avg_stretch-1)/5)
for (const auto& level : result.curve) {
    printf("k=%d  mean=%.4f  p50=%.4f  disconn=%.1f%%\n",
           level.k, level.mean_composite, level.p50,
           level.fraction_disconnected * 100.0);
}

// Summary metrics for cross-network regression
printf("k_max resolved: %d edges (%.3f%% of subgraph)\n",
       result.k_max_used,
       100.0 * result.k_max_used / result.subgraph_edges);
printf("AUC excess:     %.4f\n", result.auc_excess);
printf("Critical k:     %d\n",   result.critical_k);
if (result.jump_detected)
    printf("Jump at k=%d  magnitude=%.3f\n",
           result.jump_at_k, result.jump_magnitude);
```

---

### 18.9 Interpretation Guide

Recommended metrics by research question:

| Research Question | Primary Metric | Secondary Metric | Strategy |
|-------------------|---------------|-----------------|----------|
| How robust is this county to random disruption? | `auc_excess` | `iqr[k=3]` | MONTE_CARLO |
| Which specific edges are critical infrastructure? | `removal_sequence` | curve shape | GREEDY_FRAGILITY |
| How does the county handle high-traffic corridor failure? | curve shape | `critical_k` | GREEDY_BETWEENNESS |
| Does this county have a structural breaking point? | `jump_detected` + `jump_at_k` | `critical_k` | MONTE_CARLO or GREEDY_FRAGILITY |
| Cross-county regression: fragility as dependent variable | `auc_excess` | `fraction_disconnected[k=3]` | MONTE_CARLO |
| Ranking counties by resilience | `auc_excess` rank | `critical_k` | MONTE_CARLO |

**Interpreting `fraction_disconnected`:** This is the most direct measure of isolation risk. It answers "if k random roads close, what is the probability that some OD pair becomes completely unreachable?" A county can have high `auc_excess` (detours get long) but low `fraction_disconnected` (the graph stays connected). The reverse -- modest `auc_excess` but high `fraction_disconnected` -- indicates edges whose removal severs the graph entirely, which is the more severe failure mode. For populations dependent on single-road access (mountain communities, island connectors), `fraction_disconnected` at k=1 or k=2 is the most policy-relevant output.

---

### 18.10 Methodology Notes

#### How Edge Removal is Simulated

**Monte Carlo and Greedy Betweenness** use a reverse incremental SSSP approach operating directly on a compact local adjacency list built from the subgraph. The algorithm has two phases: an initial full Dijkstra establishing worst-case distances, followed by a sequence of incremental updates as edges are restored one at a time.

---

**Phase 1 — Initial Full SSSP (all k edges blocked)**

A compact local graph `adj[u]` is built from the subgraph's adjacency list with weights. Node IDs are compacted to a contiguous `[0, N_local)` range. OD pairs `(s, t)` are sampled from within this local graph.

For each unique source node `s`:

```
dist[s][v] = ∞  for all v ≠ s
dist[s][s] = 0

priority_queue pq  (min-heap of (distance, node))
pq.push( (0, s) )

while pq not empty:
    (d, u) = pq.pop()
    if d > dist[s][u]: continue          // stale entry, skip

    for each (v, w) in adj[u]:
        if edge_key(u,v) ∈ blocked_set: continue   // edge is removed
        if dist[s][u] + w < dist[s][v]:
            dist[s][v] = dist[s][u] + w
            pq.push( (dist[s][v], v) )
```

`blocked_set` holds the `edge_key` of every removed edge. `edge_key(u,v) = (min(u,v) << 32) | max(u,v)` — undirected, so one key covers both directions. The result is the exact shortest-distance tree from `s` in the graph with all k edges absent.

A parallel full SSSP is also run with an **empty** blocked set to produce `dist_full[s][v]` — the unblocked (baseline) distance from `s` to every node. This array serves as a strict lower bound throughout the incremental phase.

---

**Phase 2 — Incremental Restoration (add edges back one at a time)**

Edges are restored in reverse removal order: the last-removed edge is restored first, working back toward k=1. After each restoration the composite score is recorded, producing the degradation curve from k=k_max down to k=1.

For each restored edge `(u, v, w)` and each source `s`:

**Step A — Source skip check:**

```
if dist[s][u] == dist_full[s][u]  AND
   dist[s][v] == dist_full[s][v]:
       skip this source entirely
```

If both endpoints of the restored edge are already at their unblocked optimum, no path through this edge can improve any other node's distance from `s`. This is a strict condition — one endpoint being suboptimal is enough to require propagation.

**Step B — Seed check (is there an improvement at the edge itself?):**

```
can_improve_v = (dist[s][u] + w  <  dist[s][v])
can_improve_u = (dist[s][v] + w  <  dist[s][u])

if NOT can_improve_v AND NOT can_improve_u:
    skip (the restored edge is not on any improving path from s)
```

**Step C — Incremental Dijkstra propagation:**

If an improvement exists at either endpoint, seed the propagation queue with the improved node(s) and run a bounded Dijkstra:

```
if can_improve_v:
    dist[s][v] = dist[s][u] + w
    pq.push( (dist[s][v], v) )

if can_improve_u:
    dist[s][u] = dist[s][v] + w
    pq.push( (dist[s][u], u) )

while pq not empty:
    (d, node) = pq.pop()
    if d > dist[s][node]: continue         // stale entry

    for each (neighbor, edge_w) in adj[node]:
        if edge_key(node, neighbor) ∈ blocked_set: continue  // still blocked

        candidate = dist[s][node] + edge_w
        if candidate < dist[s][neighbor]:
            dist[s][neighbor] = candidate
            pq.push( (candidate, neighbor) )
```

---

**Stopping logic — why propagation is self-limiting**

The propagation stops at any node for two reasons:

1. **Stale entry:** When a node is popped from the queue, its tentative distance is compared against `dist[s][node]`. If `d > dist[s][node]`, a better path was already found and settled by an earlier pop — this entry is stale and discarded immediately. This is standard Dijkstra lazy deletion.

2. **No improvement:** When examining a neighbor, the condition `candidate < dist[s][neighbor]` must hold to enqueue it. If the restored edge's benefit does not cascade to a given neighbor (because that neighbor's current distance is already at least as good via another path), propagation simply does not continue through it.

The **key invariant** is that `dist[s][v] ≥ dist_full[s][v]` always holds — the blocked-graph distance can only equal or exceed the unblocked distance, never improve on it. As edges are restored, `dist[s][v]` can only decrease, never increase. This means:

- As more edges are restored across the k levels, `dist[s][v]` converges toward `dist_full[s][v]` for all v.
- Any node `v` where `dist[s][v] == dist_full[s][v]` is already optimal and **cannot be improved by any future restoration**. Propagation passing through such a node will fail the `candidate < dist[s][neighbor]` check against already-optimal neighbors and terminate.
- The propagation "footprint" — the set of nodes that actually get updated — shrinks naturally as more edges are restored. The algorithm does the least work in the final restoration steps, when most of the graph is already at its unblocked optimum.

---

**Composite score formula**

After each restoration step, OD pair distances are read directly from `dist[src_idx][target]`:

```
pair_dist[p] = dist[source_index_of(p)][target_of(p)]

reachable     = count of pairs where pair_dist[p] < ∞
reach_frac    = reachable / total_pairs
avg_ratio     = mean of (pair_dist[p] / primary_dist[p])  over reachable pairs

composite = 0.6 * (1 - reach_frac)
          + 0.4 * min(1.0,  (avg_ratio - 1.0) / 5.0)
```

- `reach_frac = 1.0` (all pairs connected) and `avg_ratio = 1.0` (no detour) both contribute 0, so composite = 0.0 at k=0 by construction.
- The 5.0 denominator in the stretch term normalises a 6× detour (avg_ratio = 6) to a full score of 1.0.
- The 0.6 / 0.4 weighting prioritises connectivity loss over stretch increase, reflecting that disconnection is the more severe failure mode.

---

**Complexity summary**

| Phase | Cost per run |
|-------|-------------|
| Full SSSP × sources (blocked) | O(sources × (N + E) log N) |
| Full SSSP × sources (unblocked, computed once, shared) | O(sources × (N + E) log N) |
| Incremental restore × k levels × sources | O(k × sources × Δ log N), where Δ = affected subgraph size per restoration |
| Read pair distances | O(k × pairs) |

Δ is typically a small fraction of N — often tens to hundreds of nodes — because most restorations only affect paths that specifically used the removed edge. As k decreases (more edges restored), Δ shrinks further as nodes converge to their unblocked optima.

**Greedy Fragility** uses `county_fragility_index` at each step, which includes the full spectral and accessibility pipeline. This is intentionally expensive — it produces the most methodologically rigorous worst-case sequence but is not recommended for large k_max or large subgraphs.

**No CH rebuilding is required** for any strategy. For K_max=50 with `monte_carlo_runs=30` on Swain County, NC (200K-node full graph, 392K-edge subgraph), total wall time is under 5 seconds.

#### Example Methodology Description

When documenting results that use progressive elimination, the following summarizes the approach:

> Progressive elimination fragility was computed for each subgraph using Monte Carlo random edge removal (N=50 trials per k level, K_max=5). At each trial, k edges were drawn uniformly at random from the subgraph edge set without replacement, and the composite fragility index was recomputed on the resulting degraded network. The normalized excess area under the degradation curve (`auc_excess`) was used as the primary comparison metric, as it captures degradation sensitivity independently of baseline fragility level. Weight sensitivity and sampling variance were assessed per OECD composite indicator guidelines (Nardo et al., 2008).

#### Reproducibility

All Monte Carlo runs are deterministic given a base seed. Trial `i` uses seed `base_seed + i`. To reproduce results exactly, specify the same `base_seed`, `k_max`, `monte_carlo_runs`, and `base_config` (including `od_sample_count` and `seed`).

---

## 19. AnalysisContext (Performance Cache)

Defined in `gravel/analysis/analysis_context.h`.

### Motivation

County fragility analysis involves several expensive setup steps: subgraph extraction, degree-2 simplification, bridge detection, and entry-point identification. When computing a degradation curve with many k levels (or running Monte Carlo with many trials), repeating these steps each time is wasteful — the underlying subgraph does not change between levels.

`AnalysisContext` caches these results once and makes them available across all calls in a batch.

---

### AnalysisContextConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `boundary` | `Polygon` | (required) | Analysis polygon. Same as `CountyFragilityConfig::boundary`. |
| `simplify` | `bool` | `true` | Apply degree-2 contraction before analysis. Reduces node count by ~70–90% with zero loss of junction-to-junction routing accuracy (isolated cycles/lollipops, which carry no such route, are dropped). |
| `build_local_ch` | `bool` | `false` | Also build a contraction hierarchy on the (simplified) subgraph, for local route queries. |

---

### AnalysisContext

| Field | Type | Description |
|-------|------|-------------|
| `raw_subgraph` | `SubgraphResult` | Extracted subgraph (pre-simplification). |
| `analysis_graph` | `shared_ptr<ArrayGraph>` | The graph used for metric computation. Simplified if `config.simplify = true`. |
| `analysis_to_original` | `vector<NodeID>` | Maps analysis graph node IDs → original full-graph node IDs. |
| `bridges` | `BridgeResult` | Precomputed bridge detection result. |
| `entry_points` | `vector<EntryPoint>` | Precomputed entry points for accessibility analysis. |
| `stats` | `AnalysisContextStats` | Build timing and node reduction statistics. |
| `simplified` | `bool` | Whether degree-2 simplification was applied. |

```cpp
bool valid() const;  // true if build succeeded and analysis_graph is non-null
```

---

### Build Function

```cpp
AnalysisContext build_analysis_context(
    const ArrayGraph& graph,
    const ContractionResult& ch,
    const ShortcutIndex& idx,
    const AnalysisContextConfig& config);
```

Executes the full setup pipeline: extract subgraph → degree-2 simplify → detect bridges → identify entry points. Results are cached in the returned `AnalysisContext`.

---

### AnalysisContextStats

| Field | Type | Description |
|-------|------|-------------|
| `original_subgraph_nodes`, `original_subgraph_edges` | `uint32_t` | Subgraph size before simplification. |
| `analysis_nodes`, `analysis_edges` | `uint32_t` | Size after simplification. |
| `simplification_ratio` | `double` | `analysis_nodes / original_subgraph_nodes`. E.g. `0.073` = 92.7% fewer nodes. |
| `subgraph_extract_seconds`, `simplification_seconds`, `bridge_detection_seconds`, `entry_point_seconds` | `double` | Time per setup step. |
| `total_seconds` | `double` | Total context build time. |

---

### Performance Characteristics

Measured on Swain County, NC (200K full-graph nodes, ~6K subgraph nodes):

| Step | Time | Notes |
|------|------|-------|
| Subgraph extraction | ~5 ms | Polygon-point-in-polygon test for all nodes |
| Degree-2 simplification | ~58 ms | 195K → 14K nodes (92.7% reduction) |
| Bridge detection (Tarjan) | ~1 ms | On simplified graph |
| Entry point identification | ~1 ms | On simplified graph |
| **Total context build** | **~63 ms** | One-time cost, amortised across all analyses |

---

### Usage Pattern

```cpp
// Build once for a given region
AnalysisContextConfig ctx_cfg;
ctx_cfg.boundary = county_polygon;
ctx_cfg.simplify = true;

auto ctx = build_analysis_context(graph, ch, idx, ctx_cfg);
printf("Built: %d → %d nodes (%.1f%% reduction) in %.1fms\n",
       ctx.stats.original_subgraph_nodes,
       ctx.stats.analysis_nodes,
       (1.0 - ctx.stats.simplification_ratio) * 100.0,
       ctx.stats.total_seconds * 1000.0);

// Reuse for multiple analyses
CountyFragilityConfig cfg;
cfg.boundary = county_polygon;
// ... configure weights, OD samples, etc.

// Pass context to skip rebuild
auto result = county_fragility_index(graph, ch, idx, cfg, &ctx);
```

---

## 20. Performance Optimizations

This section documents the key performance properties of the major analysis paths, based on profiling against Swain County, NC (200K nodes, 400K edges).

### Algebraic Connectivity — Connected-Component Early Exit

A connectivity check (BFS) runs before any eigensolve. For disconnected graphs, returns 0.0 immediately (correct: a disconnected graph has λ₂ = 0 by definition). For graphs with > 50K nodes, uses a degree-based heuristic rather than the full eigensolve.

| Case | Time |
|------|------|
| Disconnected subgraph | 0.000017 s |
| Connected, < 50K nodes | ~0.5–2 s |
| Connected, > 50K nodes | heuristic, < 1 ms |

### Accessibility Analysis — Fast Mode for Large Subgraphs

For subgraphs with > 5,000 nodes, accessibility analysis switches from full `route_fragility` per entry-point pair (expensive: one blocked-CH query per path edge per pair) to direct CH distance queries (one query per pair). Reachability fraction is computed exactly; per-edge fragility is omitted in fast mode.

| Case | Time |
|------|------|
| Large subgraph (5K+ nodes) | 0.002 s |
| Small subgraph (< 5K nodes) | < 1 s |

### Progressive Elimination — Reverse Incremental SSSP

Monte Carlo and greedy betweenness score every k level with one incremental SSSP pass over the subgraph (3.6 s at k = 50 for
greedy betweenness). Greedy fragility recomputes `county_fragility_index` for each candidate at each k and is far slower. See
[Section 18.10](#1810-methodology-notes).

---

## 21. Sub-Library Architecture

Gravel is organized into sub-libraries with a strict one-directional dependency graph. The CLI and Python bindings link all libraries; consumers building custom pipelines can link only what they need.

### 21.1 Sub-Library Definitions

| Library | Purpose | Dependencies |
|---------|---------|--------------|
| `gravel-core` | Graph representation, basic routing, utilities, edge sampling, incremental SSSP, dataset-catalog types (§36) | C++ stdlib, OpenMP |
| `gravel-ch` | Contraction hierarchy construction and query | gravel-core |
| `gravel-simplify` | Graph simplification, bridge detection | gravel-core, gravel-ch |
| `gravel-fragility` | All fragility/analysis, spectral metrics, progressive elimination, hazard point-in-polygon kernel (`edges_in_polygon` / `hazard_edge_probabilities`) | gravel-core, gravel-ch, gravel-simplify, Eigen, Spectra, nlohmann_json |
| `gravel-geo` | Geographic operations, region assignment, GeoJSON loading | gravel-core, gravel-simplify, nlohmann_json |
| `gravel-datasets` | Dataset onboarding: OSM loading (`load_osm_graph`), TIGER loading (`load_tiger_*`), dataset catalog (`dataset_catalog`) | gravel-core, gravel-simplify, gravel-geo (PUBLIC), optional osmium |
| `gravel-us` | US-specific specializations (FIPS conventions, county/CBSA assignment) | gravel-geo, gravel-datasets |

### 21.2 Dependency Rules

Any include that crosses a boundary in the wrong direction is a link error.

- `gravel-core` → nothing
- `gravel-ch` → gravel-core only
- `gravel-simplify` → gravel-core, gravel-ch
- `gravel-fragility` → gravel-core, gravel-ch, gravel-simplify (NOT gravel-geo, gravel-datasets, gravel-us)
- `gravel-geo` → gravel-core, gravel-simplify (NOT gravel-fragility, gravel-datasets, gravel-us)
- `gravel-datasets` → gravel-core, gravel-simplify, gravel-geo (NOT gravel-fragility, gravel-us)
- `gravel-us` → gravel-geo, gravel-datasets (NOT gravel-fragility)

### 21.3 External Dependency Isolation

| External Dependency | Confined To | Build Flag |
|---------------------|-------------|------------|
| osmium (OSM parsing) | gravel-datasets | `GRAVEL_USE_OSMIUM=ON` |
| Eigen + Spectra | gravel-fragility | Always on |
| nlohmann/json | gravel-geo, gravel-datasets, gravel-fragility | Always on |
| OpenMP | gravel-core (propagates) | Auto-detected |

---

## 22. EdgeSampler (`gravel/core/edge_sampler.h`)

General-purpose edge sampling for graph analysis. Used by progressive fragility, betweenness approximation, and border edge characterization.

### Sampling Strategies

| Strategy | Description |
|----------|-------------|
| `UNIFORM_RANDOM` | Baseline: sample edges uniformly at random |
| `STRATIFIED_BY_CLASS` | Proportional (or equal) representation per road class |
| `IMPORTANCE_WEIGHTED` | Sample proportional to a weight vector (e.g., betweenness scores) |
| `SPATIALLY_STRATIFIED` | Grid-based geographic coverage |
| `CLUSTER_DISPERSED` | Greedy farthest-point: maximize spatial spread between sampled edges |

### Usage

```cpp
EdgeSampler sampler(graph);

SamplerConfig cfg;
cfg.strategy = SamplingStrategy::IMPORTANCE_WEIGHTED;
cfg.weights = betweenness_scores;
cfg.target_count = 100;
cfg.seed = 42;

auto indices = sampler.sample(cfg);           // CSR edge indices
auto pairs = sampler.sample_pairs(cfg);       // (source, target) pairs
```

### SamplerConfig

| Field | Used by | Default | Description |
|-------|---------|---------|-------------|
| `strategy` | all | `UNIFORM_RANDOM` | One of the strategies above. |
| `target_count` | all | `100` | Edges to sample. |
| `seed` | all | `42` | Random seed. |
| `edge_filter` | all | none | Only consider edges for which this returns true. |
| `weights` | `IMPORTANCE_WEIGHTED` | empty | One weight per edge in CSR order; empty falls back to uniform. |
| `labels`, `proportional` | `STRATIFIED_BY_CLASS` | none, `true` | Road classes, and whether to sample each in proportion to its size. |
| `grid_rows`, `grid_cols` | `SPATIALLY_STRATIFIED` | `10`, `10` | Grid dimensions. |
| `min_spacing_m` | `CLUSTER_DISPERSED` | `500.0` | Minimum distance between sampled edges, in meters. |

### Integration with Progressive Fragility

Set `ProgressiveFragilityConfig::sampler_config` to use EdgeSampler for candidate edge selection instead of using all subgraph edges.

---

## 23. IncrementalSSSP (`gravel/core/incremental_sssp.h`)

Reusable reverse incremental SSSP engine for progressive edge removal analysis. Manages a multi-source distance matrix with efficient incremental updates.

### Usage

```cpp
auto lg = build_local_graph(subgraph);
std::unordered_set<uint64_t> blocked;
for (auto& e : removal_set)
    blocked.insert(IncrementalSSSP::edge_key(e.u, e.v));

IncrementalSSSP engine(lg, sources, blocked);

// Initial state: all edges blocked, full Dijkstra computed
Weight d = engine.dist(src_idx, target);

// Restore edges one at a time (reverse of removal order). Reopens every edge between u and v, in the
// directions and at the weights the graph has; the weight argument is unused.
engine.restore_edge(u, v, weight);

// Distances updated incrementally — propagation stops when no improvement
```

### Complexity

| Phase | Cost | Notes |
|-------|------|-------|
| Construction (blocked SSSP) | O(sources × (N+E) log N) | One Dijkstra per source |
| Construction (unblocked SSSP) | O(sources × (N+E) log N) | Lower bounds, computed once |
| `restore_edge()` per source | O(Δ log N) | Δ = affected nodes, typically tens |

---

## 24. RegionAssignment (`gravel/geo/region_assignment.h`)

Assigns graph nodes to geographic boundary regions using point-in-polygon containment.

### Pipeline

```cpp
// 1. Load boundary polygons from GeoJSON
auto regions = load_regions_geojson("counties.geojson", {
    .region_id_property = "GEOID",
    .label_property = "NAMELSAD"
});

// 2. Assign nodes to regions
auto assignment = assign_nodes_to_regions(graph, regions);

// 3. Get boundary nodes for simplification protection
auto protection = boundary_nodes(graph, assignment);

// 4. Simplify with boundary protection
auto simplified = contract_degree2(graph, bridge_eps, protection);
```

### Types and caching

| Type | Fields |
|------|--------|
| `RegionSpec` | `region_id`, `label`, `boundary` (a `Polygon`) |
| `GeoJSONLoadConfig` | `region_id_property` (default `"GEOID"`), `label_property` (default `"NAMELSAD"`): which GeoJSON properties to read. |
| `AssignmentConfig` | `seed`: reserved, currently unused. |
| `RegionAssignment` | `region_index` (per node, -1 = unassigned), `regions`, `region_node_counts`, `unassigned_count`, and `region_id_of(node)` |

`load_regions_geojson_string` reads GeoJSON from memory (C++ only). `save_region_assignment(assignment, path)` and
`load_region_assignment(path)` cache a finished assignment, which takes several seconds to compute for thousands of
counties. The polygons are not saved, so a loaded assignment has empty boundaries.

### GeoJSON Coordinate Order

GeoJSON coordinates are `[longitude, latitude]` (x, y). Gravel `Coord` is `{lat, lon}`. The GeoJSON loader performs the swap internally — callers always receive Gravel conventions.

### TIGER Loaders (`gravel/datasets/tiger_loader.h`)

| Function | TIGER Layer | region_id Property | label Property |
|----------|-------------|-------------------|----------------|
| `load_tiger_counties()` | Counties | GEOID (5-digit FIPS) | NAMELSAD |
| `load_tiger_states()` | States | STATEFP | NAME |
| `load_tiger_cbsas()` | CBSAs (MSAs) | CBSAFP | NAME |
| `load_tiger_places()` | Places (cities/CDPs) | GEOID (7-digit) | NAMELSAD |
| `load_tiger_urban_areas()` | Urban Areas | UACE10 | NAME10 |

---

## 25. Boundary-Aware Degree-2 Contraction

The `contract_degree2()` function accepts an optional `boundary_protection` parameter. Nodes in this set are never contracted, preserving inter-regional connectivity.

### Correct Pipeline Order

1. Load graph
2. Assign regions (`assign_nodes_to_regions`)
3. Filter edges by road class (`filter_edges`)
4. Compute `boundary_nodes()` on the **filtered** graph (not the full graph)
5. `contract_degree2(graph, bridge_endpoints, boundary_protection)`
6. Optional: CH-level pruning

Step 4 must use the filtered graph. Computing boundary_nodes on the full graph may protect nodes that become isolated after filtering.

---

## 26. Border Edge Summarization (`gravel/geo/border_edges.h`)

Summarizes edges crossing region boundaries. For each pair of regions, counts directed edges, sums weights, and records min/max weight.

```cpp
BorderEdgeResult summarize_border_edges(const ArrayGraph& graph, const RegionAssignment& assignment);
```

### BorderEdgeResult

| Field | Type | Description |
|-------|------|-------------|
| `pair_summaries` | `unordered_map<RegionPair, BorderEdgeSummary>` | Per-region-pair statistics. |
| `total_border_edges` | `uint32_t` | Total border edges across all pairs. |
| `connected_pairs` | `uint32_t` | Distinct region pairs connected by edges. |
| `unassigned_edges` | `uint32_t` | Edges touching unassigned nodes. |

### BorderEdgeSummary

| Field | Type | Description |
|-------|------|-------------|
| `regions` | `RegionPair` | The two regions, as `region_a` < `region_b` indices. |
| `edge_count` | `uint32_t` | Directed edges crossing this boundary, so a two-way road counts twice. |
| `total_weight` | `double` | Sum of edge weights. |
| `min_weight` | `double` | Lightest crossing edge. |
| `max_weight` | `double` | Heaviest crossing edge. |
| `shortest_path` | `Weight` | Shortest path between border nodes; 0 = not computed. |

**Complexity:** O(V + E) — single pass over all edges.

---

## 27. Geographic Graph Coarsening (`gravel/geo/graph_coarsening.h`)

Collapses each region to a single node, producing a compact meta-graph where edges represent inter-regional connections. Edge weights are the minimum border crossing weight.

```cpp
CoarseningResult coarsen_graph(
    const ArrayGraph& graph,
    const RegionAssignment& assignment,
    const BorderEdgeResult& border_edges,
    const CoarseningConfig& config = {});
```

### CoarseningConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `weight_mode` | `EdgeWeightMode` | `MIN_BORDER_WEIGHT` | How edges between regions are weighted. |
| `compute_centroids` | `bool` | `true` | Compute centroid coordinates for region nodes. |
| `min_border_edges` | `uint32_t` | `1` | Minimum edges between regions to create a coarsened edge. |

### CoarseningResult

| Field | Type | Description |
|-------|------|-------------|
| `graph` | `unique_ptr<ArrayGraph>` | Coarsened graph (node i = region i). |
| `region_ids` | `vector<string>` | Region ID per coarsened node. |
| `region_labels` | `vector<string>` | Region label per coarsened node. |
| `region_indices` | `vector<int32_t>` | Region index per coarsened node (node i = region i). |
| `node_counts` | `vector<uint32_t>` | Original nodes per region. |
| `internal_edge_counts` | `vector<uint32_t>` | Internal edges per region. |

### Pipeline

```cpp
auto regions = load_tiger_counties("counties.geojson");
auto assignment = assign_nodes_to_regions(graph, regions);
auto border = summarize_border_edges(graph, assignment);
auto coarsened = coarsen_graph(graph, assignment, border);
// coarsened.graph has ~3200 nodes (one per county) instead of millions
```

---

## 28. FIPS Crosswalk and Typed Wrappers (`gravel/us/`)

### CountyAssignment (`gravel/us/county_assignment.h`)

Typed wrapper around `RegionAssignment` for US FIPS counties.

```cpp
CountyAssignment ca = assign_counties(graph, "tiger_counties.geojson");
ca.fips_code(node);     // "37173"
ca.county_name(node);   // "Swain County"
ca.state_fips(node);    // "37"
```

### CBSAAssignment (`gravel/us/cbsa_assignment.h`)

Typed wrapper for CBSA (Metropolitan/Micropolitan Statistical Area) regions.

```cpp
CBSAAssignment ca = assign_cbsas(graph, "tiger_cbsas.geojson");
ca.cbsa_code(node);     // "11700"
ca.cbsa_name(node);     // "Asheville, NC"
```

### FIPSCrosswalk (`gravel/us/fips_crosswalk.h`)

County-to-CBSA-to-state lookup table built from overlapping region assignments.

```cpp
auto xwalk = build_fips_crosswalk(county_assignment, &cbsa_assignment);
xwalk.county_to_state("37173");       // "37"
xwalk.county_to_cbsa("37173");        // "11700" or ""
xwalk.counties_in_state("37");        // ["37001", "37003", ..., "37199"]
xwalk.counties_in_cbsa("11700");      // ["37021", "37087", "37089", "37115"]
```

---

## 29. Reduced Graph (`gravel/simplify/reduced_graph.h`)

Reduces a partitioned graph into a compact representation preserving inter-regional structure:
- One **central node** per region (selected by geometric centroid, degree, or caller-provided)
- All **border nodes** (nodes with edges crossing region boundaries)
- **Intra-region edges**: central → each border node and back, each direction weighted by its own CH distance on the original graph
- **Inter-region edges**: original border-crossing edges, preserved unchanged

The reduced graph has 10–1000× fewer nodes than the original, making inter-regional analysis fast even at national scale.

**Region-agnostic.** The core function `build_reduced_graph()` takes a plain `std::vector<int32_t>` region index and works with any partition scheme — US counties, European NUTS codes, or custom clusters. The `build_reduced_geography_graph()` in `gravel/geo/geography_skeleton.h` is a thin adapter for `RegionAssignment`.

### ReducedGraphConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `method` | `Centrality` | `GEOMETRIC_CENTROID` | How to pick central nodes. |
| `precomputed_centrals` | `vector<NodeID>` | `{}` | For `PROVIDED` method: caller's choice (1 per region). |
| `seed` | `uint64_t` | `42` | Random seed (reserved for future methods). |

`Centrality` enum:
- `GEOMETRIC_CENTROID` — node closest to polygon centroid (fast, deterministic; requires `RegionInfo::boundary`)
- `HIGHEST_DEGREE` — node with most outgoing edges in the region
- `PROVIDED` — caller-supplied list (e.g., highest-betweenness nodes computed externally)

### ReducedGraph

| Field | Type | Description |
|-------|------|-------------|
| `graph` | `unique_ptr<ArrayGraph>` | The reduced graph. |
| `node_region` | `vector<string>` | Region ID per reduced node (empty if unassigned). |
| `is_central` | `vector<bool>` | True for central nodes, false for border nodes. |
| `central_of` | `unordered_map<string, NodeID>` | Region ID → central node ID in reduced graph. |
| `reduced_to_original` | `vector<NodeID>` | Reduced ID → original node ID. |
| `original_to_reduced` | `unordered_map<NodeID, NodeID>` | Original ID → reduced ID. |
| `inter_region_edges` | `unordered_map<RegionPair, vector<pair<NodeID, NodeID>>>` | Per-pair list of inter-region directed edges (in reduced node IDs). |

### Functions

```cpp
// Generic (gravel-simplify) — works with any region partition
ReducedGraph build_reduced_graph(
    const ArrayGraph& graph,
    const ContractionResult& ch,
    const std::vector<int32_t>& node_region,    // -1 for unassigned, else region index
    const std::vector<RegionInfo>& regions,     // {region_id, optional boundary}
    const ReducedGraphConfig& config = {});

// Geography adapter (gravel-geo) — wraps with RegionAssignment
ReducedGraph build_reduced_geography_graph(
    const ArrayGraph& graph,
    const ContractionResult& ch,
    const RegionAssignment& assignment,
    const BorderEdgeResult& border,
    const ReducedGraphConfig& config = {});
```

### Pipeline (Python)

```python
# Pick high-betweenness central per county (PROVIDED method)
bet = gravel.edge_betweenness(graph, gravel.BetweennessConfig())
import numpy as np
node_scores = np.array(bet.node_scores)
region_index = np.array(assignment.region_index)
centrals = []
for ridx in range(len(assignment.regions)):
    candidates = np.where(region_index == ridx)[0]
    centrals.append(int(candidates[np.argmax(node_scores[candidates])]))

cfg = gravel.ReducedGraphConfig()
cfg.method = gravel.ReducedGraphConfig.Centrality.PROVIDED
cfg.precomputed_centrals = centrals
reduced = gravel.build_reduced_geography_graph(graph, ch, assignment, border, cfg)
```

---

## 30. Inter-Region Fragility (`gravel/fragility/inter_region_fragility.h`)

Progressive edge-removal fragility analysis on the reduced geography graph. For each adjacent pair (A, B):

1. Baseline = CH distance from `central_A` to `central_B` on intact reduced graph
2. For each Monte Carlo trial:
   - Pick `k_max` random inter-region edges from shared(A, B)
   - Block all `k_max`, run IncrementalSSSP from `central_A`
   - Record dist[`central_B`] at k = k_max (worst case)
   - Restore edges one at a time, record at each k
3. Aggregate: per-k mean travel time, std, disconnection fraction; AUC of inflation and disconnection

### InterRegionFragilityConfig

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `k_max` | `uint32_t` | `20` | Max inter-region edges to block per pair (capped by shared edges). |
| `monte_carlo_runs` | `uint32_t` | `10` | MC trials per pair. |
| `seed` | `uint64_t` | `42` | Random seed. |

### InterRegionPairResult

| Field | Type | Description |
|-------|------|-------------|
| `source_region`, `target_region` | `string` | Region IDs (e.g., FIPS codes). |
| `baseline_seconds` | `Weight` | Intact-network central-to-central travel time. |
| `curve` | `vector<InterRegionLevel>` | Degradation curve. `curve[0]` = all blocked, `curve[k_max]` = restored. |
| `auc_inflation` | `double` | Mean travel-time inflation (ratio − 1) over the curve. |
| `auc_disconnection` | `double` | Mean disconnection fraction over the curve. ∈ [0, 1]. |
| `shared_border_edges` | `uint32_t` | Total inter-region edges between this pair. |
| `k_used` | `uint32_t` | `min(k_max, shared_border_edges)`. |

Each `InterRegionLevel` has `k` (edges still blocked), `mean_seconds`, `std_seconds`, `disconnected_frac` (share of trials with
no route) and `run_values`.

### Function

```cpp
InterRegionFragilityResult inter_region_fragility(
    const ReducedGraph& reduced,
    const InterRegionFragilityConfig& config = {});
```

### Performance

| Operation | Time |
|-----------|------|
| Build reduced graph (Delaware, 709K nodes → 245 reduced) | <0.1s |
| Inter-region fragility (2 pairs, MC=5, k=10) | <0.1s |
| Full state pipeline (download + CH + skeleton + fragility) | ~30–40s |
| National (50+ states, 8,551 adjacent pairs incl. 1,084 cross-state) | about 7 hours measured |

### Actual national results

- 3,221 counties analyzed for per-county isolation fragility in about 2.5 hours (December 2026, 60 Monte Carlo runs each)
- 8,551 adjacent county pairs analyzed for inter-county fragility in about 7 hours (December 2026)
- 1,084 cross-state pairs correctly captured via adjacency-driven pipeline with `osmium merge`
- Full results in `data/sample-results/`

---

## 31. Python Interop & Export

The Python surface has coordinate/COO accessors, per-edge OSM
metadata, GeoJSON/JSONL export, and adapters to the geo-Python ecosystem. These let you
build or clean networks in NetworkX, hand the heavy loops to Gravel's C++ core, and
visualize results through GeoPandas (Folium, kepler.gl, matplotlib).

Anywhere Gravel takes a file or folder path, you can pass text or a `pathlib.Path`.

### 31.1 Graph accessors (coordinates, COO)

New methods on the Python `Graph` (all return NumPy arrays):

| Member | Returns | Notes |
|--------|---------|-------|
| `Graph.from_csv(path, source_col="source", target_col="target", weight_col="weight", bidirectional=False)` | `Graph` | Load a CSV edge list with a header row. |
| `Graph.from_edges(num_nodes, edges)` | `Graph` | Build from a list of `(source, target, weight)` tuples. |
| `has_coordinates` | `bool` | True when per-node `(lat, lon)` are present (e.g. from OSM). |
| `node_coordinates()` | `ndarray (N, 2)` float64 | `[lat, lon]` per node; `(0, 2)` when absent. |
| `to_coo()` | `(sources, targets, weights)` | `uint32, uint32, float64`, length `edge_count`, in CSR edge order. |
| `Graph.from_coo(num_nodes, sources, targets, weights, coords=None)` | `Graph` | From your own list. Each row is one direction, so list a two-way road twice. `coords` is an optional `(N, 2)` `[lat, lon]` array. Edges are regrouped by source, so per-edge arrays follow `to_coo()`, not your list. |

The CSR edge order of `to_coo()` is shared with `EdgeMetadata`, so the i-th metadata value
aligns with the i-th COO edge.

```python
import gravel
g, md = gravel.datasets.osm.load_with_metadata("county.osm.pbf")
s, t, w = g.to_coo()              # parallel edge arrays
coords = g.node_coordinates()     # (N, 2) lat/lon
g2 = gravel.Graph.from_coo(g.node_count, s, t, w, coords)  # round-trips exactly
```

### 31.2 OSM edge metadata

```python
graph, metadata = gravel.datasets.osm.load_with_metadata(
    pbf_path, speed_profile=gravel.SpeedProfile.car(), bidirectional=True)
```

Returns `(Graph, EdgeMetadata)`. Available only on OSM-enabled builds (`gravel.HAS_OSM`).
`EdgeMetadata` preserves per-edge OSM tags in CSR edge order:

| Member | Returns | Notes |
|--------|---------|-------|
| `keys` | `list[str]` | Tag keys present, e.g. `['bridge', 'highway', 'lanes', 'maxspeed', 'name', 'ref', 'surface', 'tunnel']`. |
| `get(key)` | `list[str]` | Per-edge values (`''` where absent on an edge); empty list if no edge carries `key`. |
| `has(key)` / `key in md` | `bool` | Key presence. |
| `md[key]` | `list[str]` | Same as `get`, raises `KeyError` if absent. |

### 31.3 GeoJSON / tabular export

| Function | Returns | Notes |
|----------|---------|-------|
| `route_to_geojson(graph, path, fragility=None)` | `str` | GeoJSON `LineString` Feature; attaches bottleneck/distance if a `FragilityResult` is given. |
| `location_fragility_to_geojson(result, center)` | `str` | GeoJSON `FeatureCollection`. |
| `write_fragility_jsonl(results, od_pairs, path)` | — | JSON Lines; always available (no Arrow). |
| `write_fragility_parquet` / `write_county_fragility_parquet` / `write_betweenness_parquet` | — | Present only when `gravel.HAS_ARROW` (Arrow-enabled build). |

`gravel.HAS_ARROW: bool` is the supported runtime check for Parquet support, mirroring
`gravel.HAS_OSM`.

### 31.4 NetworkX & GeoPandas adapters (`gravel.interop`)

Adapters for the heavier graph/geo libraries. NumPy is a core dependency (always present);
the rest come with the `interop` extra (`pip install gravel-fragility[interop]`: NetworkX,
GeoPandas, Shapely, pyproj). The submodule imports without those packages — each is
lazy-imported inside the function that needs it.

| Function | Signature | Notes |
|----------|-----------|-------|
| `to_networkx` | `(graph, *, metadata=None, directed=True, include_coordinates=True)` | `DiGraph`/`Graph` with `weight` edge attrs; metadata tags become edge attrs; coords become `lat`/`lon`/`x`/`y` node attrs. |
| `from_networkx` | `(graph, *, weight="weight")` | Dense-relabels nodes; preserves `lat`/`lon` node attrs as coordinates; undirected graphs become bidirectional. |
| `to_geodataframe` | `(graph, *, metadata=None, edge_values=None, edge_geometry=None, crs="EPSG:4326")` | Edge `GeoDataFrame` of `LineString`s; `edge_values` attaches arbitrary per-edge arrays (e.g. betweenness); `edge_geometry` (an `EdgeGeometry`) draws real road polylines instead of straight chords. Requires coordinates. |
| `from_geodataframe` | `(gdf, *, weight=None, directed=False, precision=7)` | Snaps `LineString` endpoints to nodes (coordinate rounding); `weight=None` uses great-circle meters. |

> **Geometry.** By default `to_geodataframe` draws each edge as a straight node-to-node
> segment. Pass `edge_geometry` — an `EdgeGeometry` from `simplify_graph` with
> `emit_geometry` set on its `SimplificationConfig` (§35) — to draw each edge along its real
> OSM way polyline.

```python
from gravel import interop
g, md = gravel.datasets.osm.load_with_metadata("county.osm.pbf")

G = interop.to_networkx(g, metadata=md)        # NetworkX DiGraph with highway/lanes/... attrs
gdf = interop.to_geodataframe(g, metadata=md)  # GeoDataFrame; gdf.explore() -> interactive map
g2 = interop.from_geodataframe(gdf, weight="weight")
```

### 31.5 Results as DataFrames (`to_frame()`)

Needs pandas (`pip install gravel-fragility[interop]`), imported only when one of these is called.

| Method | One row per | Columns |
|--------|-------------|---------|
| `LocationFragilityResult.to_frame()` | edges removed, `k` from 0 up (the reverse of `curve`) | `k`, `mean_isolation_risk`, `std_isolation_risk`, `p50`, `p90`, `runs`, `removed_source`, `removed_target` |
| `ProgressiveFragilityResult.to_frame()` | edges removed, `k` from 0 up | `k`, `mean_composite`, `std_composite`, `p25`, `p50`, `p75`, `p90`, `iqr`, `fraction_disconnected`, `removed_source`, `removed_target` |
| `CountyFragilityResult.to_frame()` | result (a single row, to `pd.concat` across counties) | the scores, `fragility_p*`, `bridge_count`, `entry_point_count`, subgraph size |
| `EdgeFragilityResult.to_frame(graph)` | directed edge | `source`, `target`, `weight`, `fragility_ratio`, `replacement_distance`, `is_bridge`, `stranded_count` |
| `StochasticFragilityResult.to_frame()` | Monte Carlo run | `run`, `mean_inflation`, `disconnected_fraction` |
| `StochasticFragilityResult.edge_frame(graph)` | directed edge | `source`, `target`, `weight`, `failure_frequency` |
| `TiledFragilityResult.to_frame()` | tile | `row` (south to north), `col` (west to east), `lat`, `lon`, and each tile's location scores |

- Edge frames follow `Graph.to_coo()` order. Pass the graph the analysis ran on; a different edge count
  raises `ValueError`.
- Infinite values are kept: a bridge's `fragility_ratio`, or the inflation of a run that cut off every
  pair.
- What a strategy does not produce is missing, not zero: spreads for the greedy strategies, removed edges
  for Monte Carlo.

---

## 32. Parallelism & Reproducibility

Gravel's compute kernels (fragility, betweenness, distance matrices,
`route_fragility` over path edges, Monte Carlo runs) are OpenMP-parallel over their natural
work axis. CH construction additionally uses `std::thread`. This section covers how to tell
whether parallelism is active, how to control it, and how to get reproducible numbers.

### 32.1 Is OpenMP active?

OpenMP is **optional and detected** (`cmake/OpenMPDetect.cmake`). Without it, every kernel
runs serial — so *check, don't assume*:

| Symbol | Meaning |
|--------|---------|
| `gravel.HAS_OPENMP: bool` | True when the build has a working OpenMP runtime. `GRAVEL_HAS_OPENMP` is the C++ define. |
| `gravel.max_threads() -> int` | Threads the parallel kernels may use (1 when serial). |
| `gravel.set_max_threads(n)` | Cap the threads (>=1). Used for reproducibility and to avoid oversubscription. |

> **macOS note.** Apple Clang ships no OpenMP runtime; Gravel's CMake locates Homebrew
> `libomp` (`brew install libomp`). Without it the build is silently serial. If
> `gravel.HAS_OPENMP` is `False` on macOS, install `libomp` and rebuild.

### 32.2 Avoiding oversubscription under a process pool

Gravel's kernels do not release the GIL *and* fan out — they release the GIL (heavy calls)
so a single county runs its OpenMP threads freely. When you run many analyses in parallel
**processes** (e.g. `scripts/national_fragility.py --jobs N`), cap each worker so the box
isn't oversubscribed:

```python
import os, gravel
workers = 8
gravel.set_max_threads(max(1, (os.cpu_count() or 1) // workers))  # call inside each worker
```

The national pipeline does this automatically: `--jobs N` runs a process pool over counties
with each worker's OpenMP threads set to `cores // N`.

### 32.3 Reproducible results

- **Monte Carlo fragility** (`location_fragility`, `progressive_fragility`) — the reported
  statistics (isolation risk, AUC, percentiles, mean/std) are **already thread-count
  deterministic**: the per-run values are sorted before aggregation. Only the raw
  `run_values` array is stored in completion order.
- **Edge betweenness** — the default parallel reduction sums per-thread partials in
  nondeterministic completion order, so results can differ in low-order bits (~1e-9) by
  thread count. Set `BetweennessConfig.deterministic = True` to accumulate serially in a
  fixed order — **bit-identical across runs and thread counts** (slower; single-threaded).
  Use it when betweenness feeds a published or covariate value.

```python
cfg = gravel.BetweennessConfig()
cfg.sample_sources = 256
cfg.deterministic = True          # reproducible, thread-count invariant
bc = gravel.edge_betweenness(g, cfg)
```

### 32.4 GIL release

The heavy compute bindings (`build_ch`, `route_fragility`, `batch_fragility`,
`edge_betweenness`, `kirchhoff_index`, `algebraic_connectivity`, `natural_connectivity`,
`county_fragility_index`, `location_fragility`, `progressive_fragility`, `scenario_fragility`,
`inter_region_fragility`, the OSM loaders) release the GIL for the duration of the C++ work.
A long call does not block the interpreter (Ctrl-C stays responsive), and you can drive
several from a Python `ThreadPoolExecutor`. Note that `set_max_threads` follows OpenMP's
per-thread semantics, so set it in the same thread that invokes the kernel.

---

## 33. Research Depth: Capacity, Stochastic & Cascade

Modeling depth on top of the topological core. **Design invariant:** capacity
and failure-probability are **inputs** to `gravel-fragility` (plain arrays); their derivation lives
in `gravel-geo`/Python. Every constant (PCE, probability, tolerance α) is disclosed and sweepable —
report covariates as curves/distributions, not single numbers.

### 33.1 Capacity model (`gravel/geo/capacity.h`)

| Symbol | Signature | Notes |
|--------|-----------|-------|
| `CapacityConfig` | `per_lane_capacity`, `default_lanes` (by highway class), `fallback_capacity`; static `hcm()` | HCM-style defaults; all overridable / sweepable. |
| `estimate_capacity` | `(EdgeMetadata, CapacityConfig=hcm()) → vector<double>` | Per-edge PCE/hour = `lanes × per_lane(class)`; class-default lanes when the `lanes` tag is absent; CSR edge order. OSM builds. |

### 33.2 Capacity-aware betweenness (`gravel/analysis/betweenness.h`)

- `BetweennessConfig.edge_capacity` (optional, length `edge_count`) → populates
  `BetweennessResult.criticality[e] = betweenness[e] / capacity[e]` (**saturation**).
- `capacity_weighted_importance(betweenness, capacity) → vector<double>` = `betweenness × capacity`
  (**consequence** — high-throughput corridors rank above low-capacity streets). Throws on length
  mismatch.

### 33.3 Stochastic fragility (`gravel/analysis/stochastic_fragility.h`)

`stochastic_fragility(graph, ch, shortcut_index, edge_probabilities, config) → StochasticFragilityResult`.
Each of `monte_carlo_runs` realizations fails edge `e` with probability `edge_probabilities[e]`
(CSR order), then measures distance inflation + disconnection over probe O-D pairs.

| `StochasticTarget` | Probe pairs |
|--------------------|-------------|
| `OD_DISTANCE_INFLATION` (default) | Random reachable pairs (`od_sample_count`). |
| `LOCATION_ISOLATION` | `center` → sampled targets. |
| `INTER_REGION` | Explicit `od_pairs` (e.g. region centroids). |

Result: `mean`, `std_dev`, `p50`/`p90`/`p99` of per-run mean inflation, `mean_disconnected_fraction`,
`exceedance` (aligned with `config.exceedance_thresholds`), `probe_pairs` (origin-destination pairs tested per run), raw
`run_values` / `run_disconnected`, and
`edge_failure_frequency` (per-edge empirical P(fail), CSR order — thread-count invariant; feeds §34).
A run that disconnects every probe pair has **infinite** inflation: `severed_run_fraction` reports how
often that happens, the percentiles and `exceedance` count those runs, and `mean` / `std_dev` cover only
the runs with a surviving pair (`mean` is infinite if there are none). Pairs cut within a run do not
contribute to its inflation, so read `mean` alongside `mean_disconnected_fraction`.

**Failing both directions of a road together** — `config.pair_directions` (default `true`):

- Each edge is paired with at most one reverse twin, and the pair fails as a unit in 30% of runs. If the
  twins' probabilities differ, the road uses the **larger**.
- Pairing is edge by edge: equal weight and probability first, then equal weight, then whatever is left
  in weight order. Two parallel roads between the same nodes remain two roads that fail independently,
  and a failed one closes only itself.
- An edge without a reverse twin is a one-way road and fails on its own. Two separate one-way roads running opposite ways between the same two nodes look like one
  two-way road and are paired.

With the flag off, every directed edge fails on its own: at p = 0.3 a two-way road closes completely in only
9% of runs and loses exactly one direction in 42%, and a failed edge closes every parallel edge in its
direction. That suits networks whose two directions are separate things, such as flights.

Uses `BlockedCHQuery` (no CH rebuild); parallel over runs; seeded + ordered reduction
(thread-count invariant). The per-edge probability array is the hazard hook: derive it however you
like (§33.5 turns a FEMA floodplain into one).

**Drawing the failures yourself** — `FailureSampler(graph, edge_probabilities, pair_directions=True)`
(`gravel/analysis/failure_sampler.h`). Use it to run your own analysis on the same failures. Build it once, then draw
once per run:

```python
sampler = gravel.FailureSampler(g, probs)
closed = sampler.draw(seed=1)      # one bool per edge, CSR order
```

| Member | Meaning |
|---|---|
| `draw(seed)` | The edges that fail. The same seed always gives the same edges. Run `r` of `stochastic_fragility`, from 0, is `draw(config.seed + r + 1)`. In C++ it returns edge indices instead of flags. |
| `twins` | Per edge, the reverse edge of the same road, or `-1` for a one-way road (`NO_TWIN` in C++). Empty when `pair_directions` is off. |
| `edge_count` | Edges in the graph. |

Probabilities are clamped to 0–1, and NaN never fails. With `pair_directions` off it reports only the edge that was drawn,
where `stochastic_fragility` also closes every parallel edge in the same direction.

### 33.4 Cascading failure — Motter–Lai (`gravel/analysis/cascade_fragility.h`, experimental)

`cascade_fragility(graph, config) → CascadeFragilityResult` and
`cascade_vs_alpha(graph, config, alphas) → [CascadeAlphaPoint]`.

An **experimental, purely topological** overload stress test — not a physical or traffic model.

- Load = edge betweenness; `capacity = (1+α)·initial_load`.
- `CascadeFragilityConfig`: `alpha` (0.2), `trigger_edges`, `betweenness_config`, `max_iterations` (50).
- Trigger via `trigger_edges` (or the highest-load edge if empty); recompute betweenness on the
  degraded graph each round (failed edges masked with ∞ weight — edge indexing preserved); fail edges
  whose load exceeds capacity; iterate to a fixed point. Zero-initial-load edges never overload.
- Result: `cascade_size`, `cascade_fraction`, `largest_component_fraction` (nodes in the largest
  surviving connected component / node_count — 1.0 = still fully connected, small = shattered),
  `trigger_size` (edges in the initial trigger), `iterations`, `failed_edges`.
- **Experimental & costly** (betweenness per round): use sampled betweenness on large graphs, set
  `BetweennessConfig.deterministic` for reproducibility, and report `cascade_vs_alpha` (which can be
  non-monotone near the transition — a genuine property of the model), not a single α.
- **Validation — this is a topological model, not a physical one.** Validated against solved
  AC-OPF power flows ([`scripts/validate_cascade_powerflow.py`](https://github.com/rhoekstr/gravel/blob/main/scripts/validate_cascade_powerflow.py),
  [`docs/PRD.md`](docs/PRD.md) "Cascade validation"), edge betweenness — the model's "load" — tracks real per-line
  power flow only weakly (Spearman ρ ≲ 0.35, often ≈ 0; critical-line overlap at/below chance),
  reproducing Hines et al. (*Chaos* 2010). It therefore does **not** predict real grid contingencies
  and stays experimental; a faithful grid model would need a power-flow solve, out of scope by design
  (DD-6). Read the output as a structural what-if, not a forecast.
- For demand-driven congestion cascades (probabilistic rerouting under capacity, with real
  slow-down delay rather than binary blockage), see the separate flow layer,
  [`docs/FLOW_LAYER.md`](docs/FLOW_LAYER.md).

### 33.5 Floodplain / hazard ingestion (`gravel.datasets.nfhl`, Python)

Turns a spatial hazard footprint into the per-edge probability array §33.3 consumes. Pure Python —
the DAG keeps `gravel-fragility` hazard-agnostic, so derivation lives here; the spatial predicate
reuses the shipped `edges_in_polygon`. Two layers:

| Function | Input | Notes |
|----------|-------|-------|
| `gravel.hazard_edge_probabilities(graph, zones, *, baseline=0.0, rule=HazardRule.INTERSECTS, geometry=None, elevated=None)` | `zones`: iterable of `(gravel.Polygon, prob)` | geopandas-free core; any polygonal hazard. Edge gets a zone's prob when `rule` places it inside (§17.6, matches `edges_in_polygon`); overlaps take the **max**; edges outside every zone, and `elevated` road bridges, get `baseline`, which is also the least any edge gets. Returns `float64[edge_count]` in CSR order. **Engine-backed** (C++): 101,760 edges × 250 irregular zones on an Apple Silicon laptop take roughly 20–70 ms under either rule (12 to 1,000 vertices per zone). |
| `nfhl.edge_probabilities(graph, gdf, *, zone_field="FLD_ZONE", zone_probabilities=EVENT_CLOSURE, baseline=0.0, default_probability=None, rule=HazardRule.INTERSECTS, geometry=None, elevated=None)` | FEMA NFHL `GeoDataFrame` | Reprojects to WGS84, maps flood-zone codes → prob, explodes MultiPolygons, delegates to the core. Needs `[datasets]`. |
| `nfhl.fetch(bbox, *, endpoint=ENDPOINT, layer=28, timeout=60, page_size=100)` | `(min_lon, min_lat, max_lon, max_lat)` | Fetches real FEMA NFHL flood polygons (paginated ArcGIS query, stdlib HTTP) → `(GeoDataFrame, Provenance)`, the frame carrying `FLD_ZONE` (EPSG:4326). Needs `[datasets]`. |

**Configuring the endpoint.** `nfhl.ENDPOINT` defaults to FEMA's public service
(`…/arcgis/rest/services/public/NFHL/MapServer`); override with the `GRAVEL_NFHL_ENDPOINT`
environment variable or the `endpoint=` argument (mirror / self-hosted copy). NFHL rejects large
GeoJSON pages with HTTP 500, so `nfhl.fetch` pages small and halves on a 500.
`nfhl.zone_color(zone)` gives an RGBA severity ramp for drawing the risk layer.
`nfhl.zone_codes(gdf)` returns each polygon's code with 500-year areas labeled as such: FEMA codes them
`X`, like minimal-hazard areas, and tells them apart only in `ZONE_SUBTY`.

**Probability semantics (pick deliberately).** `prob[e]` is the chance edge `e` fails in one Monte
Carlo run, so what a "run" means is your choice:
- `nfhl.EVENT_CLOSURE` (default) — `P(road impassable | the design flood occurs)`; a run is one
  design-flood realization. **Illustrative** closure rates (SFHA ≈ 0.9, V ≈ 0.95), not FEMA-published — sweep them.
- `nfhl.ANNUAL_PROBABILITY` — the zone's annual exceedance (SFHA = 0.01, 0.2%-zone = 0.002); a run is
  one "year." **Grounded** in the zone definitions.

**Caveats:** bridges over a zone count as flooded unless you pass `elevated` (§17.6); interior rings/holes
are ignored (slightly over-inclusive).

```python
import geopandas as gpd, gravel
from gravel.datasets import nfhl
g, _ = gravel.datasets.osm.load_with_metadata("county.osm.pbf")
ch = gravel.build_ch(g); idx = gravel.ShortcutIndex(ch)
flood, _ = nfhl.fetch((-82.60, 35.55, -82.52, 35.64))  # live FEMA NFHL
probs = nfhl.edge_probabilities(g, flood)        # design-flood scenario
res = gravel.stochastic_fragility(g, ch, idx, probs, gravel.StochasticFragilityConfig())
```

---

## 34. Visualizing Results (data bridge)

`gravel.viz` turns a fragility
result into a per-edge column (**Tier 0, the data bridge**) and renders it as a static map
(**Tier 1**). Interactive/animated maps (Tier 2) arrive later. Pure Python; the GeoDataFrame path
needs `[interop]`, static rendering also needs `[viz]` (matplotlib), the array helpers need only numpy.

**Tier 0 — data bridge**

| Function | Result type | Column / return | Meaning |
|----------|-------------|-----------------|---------|
| `edge_failure_round(graph, result)` | `ProgressiveFragilityResult` (greedy) | `float64[edge_count]` | 1-based **removal step** per edge; `NaN` = survived. Animate by scrubbing rounds. |
| `edge_failure_frequency(result)` | `StochasticFragilityResult` | `float64[edge_count]` | Empirical **P(fail)** per edge across MC runs. A *static* choropleth — draws have no order. |
| `failure_geoframe(graph, result, *, metadata=None, edge_geometry=None, crs="EPSG:4326")` | either | `GeoDataFrame` | Adds `failure_round` (progressive) or `failure_frequency` (stochastic); pass `edge_geometry` (§35) for real road shape. Ready for `.plot()`. |

**Tier 1 — static map**

`plot_fragility(graph, result, *, edge_geometry=None, hazard=None, hazard_column=None, ax=None,
cmap="viridis", linewidth=0.8, legend=True, title=None, missing_color="lightgray", metadata=None,
crs="EPSG:4326") → matplotlib.axes.Axes`. The researcher's *accurate* artifact: a quantitative,
colorblind-safe choropleth of the per-edge failure trace. Progressive survivors (`NaN` round) are
greyed, not painted "failed first". `hazard` draws risk geometry (e.g. a floodplain) as the base
"why" layer; `edge_geometry` follows the real road.

```python
import gravel
from gravel import viz
from gravel.datasets import nfhl

g, _ = gravel.datasets.osm.load_with_metadata("county.osm.pbf")
ch = gravel.build_ch(g); idx = gravel.ShortcutIndex(ch)
probs = nfhl.edge_probabilities(g, flood_gdf)
res = gravel.stochastic_fragility(g, ch, idx, probs, gravel.StochasticFragilityConfig())

# Tier 1: one call to a publication-ready static map, roads over the floodplain.
ax = viz.plot_fragility(g, res, hazard=flood_gdf, title="Flood fragility — P(edge fails)")
ax.figure.savefig("fragility.png", dpi=200, bbox_inches="tight")

# Tier 0: or just the frame, to drive your own renderer.
gdf = viz.failure_geoframe(g, res)                       # 'failure_frequency' column
gdf.plot(column="failure_frequency", cmap="viridis", legend=True)  # colorblind-safe
```

**Tier 2 — interactive map**

`interactive_map(graph, result, *, edge_geometry=None, hazard=None, cmap="viridis",
width_min_pixels=1.5, missing_color=(200,200,200), metadata=None, crs="EPSG:4326") → lonboard.Map`.
A GPU-rendered (WebGL) pan/zoom map of the per-edge failure trace that scales to county-size networks
via GeoArrow transport — for exploration and public sharing. Display it in a notebook or export a
standalone file with `m.to_html("map.html")`. `hazard` draws risk geometry as a translucent base
layer; `edge_geometry` follows the real road. Needs the `[viz]` extra (lonboard). Backend selected by
spike (lonboard over pydeck: ~2× smaller HTML and ~25× faster build at 40K edges; one-line
GeoDataFrame ingestion; token-free basemap). Animated failure playback builds on this next.

```python
m = viz.interactive_map(g, res, hazard=flood_gdf)   # lonboard Map
m.to_html("flood_fragility.html")                    # shareable, no server
```

`animate_failure(graph, result, *, edge_geometry=None, hazard=None, active_color=(31,119,180),
failed_color=(232,27,27), stranded_color=(240,190,20), show_stranded=True, width_min_pixels=1.5,
interval_ms=400, metadata=None, crs="EPSG:4326") → ipywidgets.VBox`. Play/slider **animation** of the
progressive removal order: at round *k*, directly-blocked edges turn `failed_color` (red), edges cut
off from the main network turn `stranded_color` (yellow, when `show_stranded`), and the still-active
network stays `active_color` (blue). Only the color array updates per frame (data sent once via
GeoArrow), so it stays smooth at scale. Requires a **greedy** `ProgressiveFragilityResult` (stochastic
has no failure order — use `interactive_map`). Notebook-interactive; ipywidgets ships with lonboard.
For a shareable file with no kernel, see `animate_failure_html` below.

```python
prog = gravel.progressive_fragility(g, ch, idx, cfg)  # greedy strategy
viz.animate_failure(g, prog)                           # display in a notebook, press play
```

`animate_failure_html(graph, result, path, *, edge_geometry=None, hazard=None,
active_color=(31,119,180), failed_color=(232,27,27), stranded_color=(240,190,20), show_stranded=True,
width_min_pixels=1.5, interval_ms=400, geometry_tolerance=0.0, deckgl_version="9", metadata=None,
crs="EPSG:4326") → str`. Writes a **self-contained animated HTML** file — deck.gl (from a CDN)
plays/scrubs the removal sequence entirely client-side, no kernel or server. Same three-state coloring
as `animate_failure`. Geometry is embedded once and each frame only re-evaluates the color accessor
(`updateTriggers` keyed to the round). Same progressive-only requirement and `edge_geometry` / `hazard`
support. `geometry_tolerance` > 0 downscales the embedded polylines in the engine (Douglas–Peucker,
degrees) to shrink the file — `~0.0001–0.0002` trims a county map from tens of MB to a few. Needs only
geopandas (`[interop]`). Geometry is embedded as JSON, so a full-resolution county-scale network makes
a large file — a deliberate share/export artifact, not a live analysis view.

```python
viz.animate_failure_html(g, prog, "failure.html")   # open in any browser, press play
```

**Hazard-driven scenarios & the dashboard.** A removal *order* need not come from a greedy
run — `failure_sequence_from_probabilities(probs, *, limit=None, stages=None, seed=0,
exposure_order=False)` turns a per-edge hazard probability (e.g. `flood_edge_probabilities`) into a
`failure_round` array: a seeded stochastic realization by default (worst-exposure ordered), or
deterministic exposure order. Every renderer above (`failure_geoframe`, `plot_fragility`,
`interactive_map`, `animate_failure`, `animate_failure_html`) accepts that array wherever it accepts a
progressive result. `dashboard_html(graph, result_or_failure_round, path, *, edge_geometry=None,
hazard=None, hazard_zone_field=None, geometry_tolerance=0.0, …)` (same `geometry_tolerance` downscale
knob as `animate_failure_html`) writes a self-contained **two-panel** file — a deck.gl map
(optionally a severity-colored hazard base layer via `hazard_zone_field="FLD_ZONE"`) above a synced
chart of **% of trips severed vs stage** — driven by one play/slider. `connectivity_curve(graph,
failure_round)` is that metric (`1 − Σ(component_size²)/n²` by union-find per stage).

**Three-state coloring (default).** The animated renderers color each edge **red** when directly
blocked (`FAILED_COLOR`), **yellow** when intact but cut off from the main network
(`STRANDED_COLOR`), else **blue** (`ACTIVE_COLOR`). `disconnection_rounds(graph, failure_round)`
computes the per-edge stranded round; disable with `show_stranded=False`, or override any of the three
colors. This makes the network amplification visible — few blocked crossings can strand a large dry
area (which the severed-% curve already counts).

```python
from gravel import viz
from gravel.datasets import nfhl
flood, _ = nfhl.fetch(bbox)              # real FEMA NFHL
probs = nfhl.edge_probabilities(sg, flood)
order = viz.failure_sequence_from_probabilities(probs, seed=1, limit=1000, stages=50)
viz.dashboard_html(sg, order, "flood_dashboard.html",
                   edge_geometry=sres.edge_geometry, hazard=flood, hazard_zone_field="FLD_ZONE")
```

**Two audiences, two modes** (design principle for the full viz layer): the **static** artifact is the
researcher's *accurate* snapshot — quantitative choropleth, colorblind-safe sequential colormap
(avoid red→green), honest about uncertainty; the **dynamic/interactive** artifact is for comprehension
and public reach — watch isolation propagate, WebGL scale, texture (dots/lines/grid) as an ordinal
encoding. **Geometry:** by default edges draw as straight node-to-node segments; pass real per-edge
polylines (see §35) to `to_geodataframe` for a faithful map that follows the road — important over a
floodplain, where a straight chord can misrepresent which roads sit in the hazard.

## 35. Edge geometry — real road shape (`gravel/core/edge_geometry.h`)

OSM loads one graph edge per way segment, so a raw graph already carries full road
shape as chains of degree-2 nodes. Simplification collapses those chains for speed;
with `emit_geometry` the shape is preserved, so a *simplified* graph can still be drawn
along the real road.

| Symbol | What |
|--------|------|
| `SimplificationConfig.emit_geometry` (**default `True`**) | Record each edge's coordinate chain during degree-2 contraction; set `False` to skip. Auto-skipped without coordinates. |
| `SimplificationResult.edge_geometry` → `EdgeGeometry` | Ragged-CSR polylines, index-aligned to the simplified graph's edges (empty unless emitted). |
| `EdgeGeometry.offsets` / `.points` (`(M,2)` [lat,lon]) / `.polyline(e)` / `.edge_count` / `.empty` | Access one edge's run or the whole buffer. |
| `EdgeGeometry.elevated` | One bool per point: is the road from here to the next point a bridge? Empty unless `SimplificationConfig.elevated_edges` was set (§17.6). |
| `interop.to_geodataframe(graph, edge_geometry=…)` | Draw true `LineString`s; omit for straight chords. |

Merged (contracted) edges carry the full chain; kept edges carry a 2-point segment. Requires graph
coordinates. **Honored for the filter + degree-2 pipeline;** if CH-level pruning also runs the geometry
is left empty (the pruned edge set would misalign) — threading it through pruning is a later follow-up.

```python
import gravel
g, _ = gravel.datasets.osm.load_with_metadata("county.osm.pbf")
cfg = gravel.SimplificationConfig(); cfg.emit_geometry = True
res = gravel.simplify_graph(g, None, None, cfg)
gdf = gravel.interop.to_geodataframe(res.graph, edge_geometry=res.edge_geometry)
gdf.plot()  # edges follow the real road, not straight lines
```

## 36. gravel.datasets — dataset catalog & fetchers

`gravel.datasets` is the single front door to every natively-supported dataset: an
**info-pull** catalog that says what each source *is* (and what it provides, and how to cite it), plus
per-dataset submodules with a consistent load/fetch interface. The catalog metadata is authoritative in
the C++ core (`gravel-core`); the Python layer annotates runtime availability and renders it. The hazard
fetchers need the `gravel[datasets]` extra (`pip install gravel-fragility[datasets]`: geopandas +
shapely + pyproj); `osm.load` needs an OSM-enabled build (`gravel.HAS_OSM`); `tiger.*` needs only the
core wheel.

**Where the code lives.** The loaders and the catalog are in the `gravel-datasets` library (§21), in the flat `gravel::`
namespace. The hazard point-in-polygon kernel (`edges_in_polygon` / `hazard_edge_probabilities`, §17.6) is in
`gravel-fragility`.

### 36.1 Info-pull (catalog)

Top-level functions on `gravel.datasets`:

| Function | Returns | Description |
|----------|---------|-------------|
| `list()` | `list[Dataset]` | Every dataset in the catalog, as `Dataset` objects. |
| `info(id)` | `Dataset` | The catalog entry for `id`. Raises `KeyError` (with the known ids) if unknown. |
| `summary(file=None)` | `str` | **Prints** and **returns** a compact feature-matrix string (one row per dataset; columns id, kind, domain, geometry, temporal, access, availability, features). |

```python
import gravel.datasets as ds
ds.summary()                       # prints the feature matrix, also returns it
entry = ds.info("shakemap")        # one Dataset (KeyError if unknown)
[d.id for d in ds.list()]          # ['osm', 'tiger', 'nfhl', 'shakemap', 'usdm', 'nri',
                                   #  'gridsfm', 'opfdata', 'caida', 'openflights', 'gtfs', 't100']
```

The catalog has **twelve** datasets: `osm` (network / road), `tiger` (boundary /
administrative), the four hazard overlays `nfhl` / `shakemap` / `usdm` / `nri`, the five network
substrates `gridsfm` / `opfdata` / `caida` / `openflights` / `gtfs` (§36.8), and the `t100` capacity
overlay.

### 36.2 Dataset (catalog-entry wrapper)

A thin wrapper over the C++ `DatasetInfo` that adds runtime availability and rendering. Descriptive
facets are the bound enums (§36.3); `features` and `temporal` are bitmasks.

**Passthrough attributes** (from `DatasetInfo`):

| Attribute | Type | Description |
|-----------|------|-------------|
| `id` | `str` | Stable slug used to fetch / resolve (e.g. `"nfhl"`, `"osm"`). |
| `name` | `str` | Human-readable name (e.g. `"USGS ShakeMap / ComCat"`). |
| `kind` | `DatasetKind` | Role in the pipeline. |
| `domain` | `Domain` | Domain described. |
| `geometry` | `Geometry` | Footprint / coordinate geometry. |
| `temporal` | `Temporal` | Relationship to time (bitmask). |
| `coverage` | `Coverage` | Spatial extent. |
| `features` | `Feature` | Per-edge/per-node features contributed (bitmask). |
| `versioning` | `str` | Free-form label for the resolver's version axis (e.g. `"event_id+version"`, `"vintage_year"`). |
| `source_url` | `str` | Landing page for the source. |
| `field_docs_url` | `str` | Authoritative data dictionary — a *pointer*, never ingested content. |
| `license` | `str` | e.g. `"public domain (US federal)"`. |
| `access` | `Access` | How the dataset is obtained. |

**Derived members:**

| Member | Returns | Description |
|--------|---------|-------------|
| `available` | `bool` | True when the dependencies to actually use this dataset are installed (`osm` → `gravel.HAS_OSM`; fetchers → geopandas present; else always True). |
| `feature_names()` | `list[str]` | Names of the features this dataset provides. |
| `temporal_names()` | `list[str]` | Temporal classifications that apply (e.g. `['SNAPSHOT', 'HISTORICAL']`). |
| `has_feature(feature)` | `bool` | Whether this dataset provides `feature` (a `Feature` flag). |
| `to_dict()` | `dict` | Plain-dict record (enums rendered as names; `temporal`/`features` as name lists) plus `available`. Suitable for JSON or a methods section. |
| `to_json(**kwargs)` | `str` | `to_dict()` as a JSON string (`**kwargs` forwarded to `json.dumps`). |

```python
d = gravel.datasets.info("nri")
d.has_feature(gravel.Feature.HAZARD_PROB)   # True
d.temporal_names()                          # ['ANNUALIZED']
print(d.to_json(indent=2))
```

### 36.3 Enums & DatasetInfo (`gravel/core/dataset_info.h`)

The catalog types live in `gravel-core` and are re-exported at the **top level** of the package
(`gravel.DatasetKind`, `gravel.Domain`, `gravel.Geometry`, `gravel.Temporal`, `gravel.Coverage`,
`gravel.Access`, `gravel.Feature`, `gravel.DatasetInfo`, `gravel.dataset_catalog`) as well as under
`gravel.datasets`. Descriptive facets are enums — a closed, compile-checked vocabulary; only genuinely
free-form fields (id, name, URLs, license, version axis) are strings.

| Enum | Kind | Values |
|------|------|--------|
| `DatasetKind` | plain | `NETWORK`, `BOUNDARY`, `HAZARD_OVERLAY`, `ATTRIBUTE_OVERLAY` |
| `Domain` | plain | `GENERIC`, `ADMINISTRATIVE`, `ROAD`, `POWER`, `INTERNET`, `AIR`, `TRANSIT`, `FLOOD`, `WILDFIRE`, `EARTHQUAKE`, `HURRICANE`, `TORNADO`, `DROUGHT`, `MULTI_HAZARD` |
| `Geometry` | plain | `NONE`, `POINT`, `LINE`, `POLYGON`, `RASTER` |
| `Temporal` | **bitmask** | `NONE`, `SNAPSHOT`, `HISTORICAL`, `ANNUALIZED` |
| `Coverage` | plain | `NONE`, `US`, `GLOBAL` |
| `Access` | plain | `FETCHER` (auto-fetcher exists), `BYO` (bring-your-own file), `BUNDLED` (ships as a fixture) |
| `Feature` | **bitmask** | `NONE`, `NODE_COORDS`, `EDGE_GEOMETRY`, `CAPACITY`, `LANES`, `SPEED`, `ROAD_CLASS`, `ONEWAY`, `SEVERITY`, `HAZARD_PROB` |

`DatasetInfo` is the pure-data record behind each catalog entry, with no dependency on the graph or any
serialization library (JSON/rendering live in Python). Fields: `id`, `name`, `kind`, `domain`,
`features`, `geometry`, `temporal`, `coverage`, `versioning`, `source_url`, `field_docs_url`, `license`,
`access`. `gravel.dataset_catalog()` (implemented in `gravel-datasets`, `src/datasets/catalog.cpp`)
returns the twelve supported entries as `list[DatasetInfo]`.

The `Temporal` and `Feature` bitmasks support `|`/`&` and an `has_temporal(set, query)` / `has_feature(set, query)`
containment test in C++ (`dataset_info.h`); in Python, `Dataset.has_feature()` / `.feature_names()` /
`.temporal_names()` decode them.

### 36.4 OSM — road network (`gravel.datasets.osm`)

Bring-your-own `.pbf` extract (e.g. from Geofabrik). Requires an OSM-enabled build (`gravel.HAS_OSM`);
both functions raise `RuntimeError` otherwise.

| Function | Returns | Description |
|----------|---------|-------------|
| `load(pbf_path, speed_profile=None)` | `Graph` | Road network from an OSM `.pbf`. `speed_profile` maps highway class → km/h (defaults to `SpeedProfile.car()`). Edge weight is travel time (s); node coordinates populated. |
| `load_with_metadata(pbf_path, speed_profile=None, bidirectional=True)` | `(Graph, EdgeMetadata)` | Same, plus per-edge OSM tags (highway/name/surface/bridge/tunnel/maxspeed/lanes/ref) in CSR edge order (§31.2). |
| `elevated_edges(metadata)` | `bool[edge_count]` | True on road bridges, from the `bridge` tag (`no` and `low_water_crossing` do not count). Keeps bridges open over flood zones (§17.6). |

### 36.5 TIGER — US Census boundaries (`gravel.datasets.tiger`)

Each function loads a TIGER/Line GeoJSON layer into a list of region specs for node assignment (§24).
Bring-your-own file (download from the Census TIGER/Line site — see `datasets.info("tiger").source_url`).

| Function | TIGER Layer | region_id | label |
|----------|-------------|-----------|-------|
| `counties(geojson_path)` | Counties | GEOID (5-digit FIPS) | NAMELSAD |
| `states(geojson_path)` | States | STATEFP | NAME |
| `cbsas(geojson_path)` | CBSAs (metro/micro) | CBSAFP | NAME |
| `places(geojson_path)` | Places (cities/CDPs) | GEOID (7-digit) | NAMELSAD |
| `urban_areas(geojson_path)` | Urban Areas | UACE10 | NAME10 |

### 36.6 Hazard overlays (`gravel.datasets.{nfhl, shakemap, usdm, nri}`)

The four hazard overlays share a **consistent two-function interface** — `fetch(...)` (retrieve a
footprint + a citable stamp) and `edge_probabilities(graph, footprint, ...)` (join it to a per-edge
failure probability that feeds `gravel.stochastic_fragility`, §33.3). Each ships a **disclosed,
sweepable** severity→probability table; these are **illustrative defaults, NOT authoritative or
source-published rates** — pass your own table or sweep the shipped one. All need the `gravel[datasets]`
extra (geopandas).

| Fetcher | `fetch(...)` first arg | Source / version axis | Default probability table |
|---------|------------------------|-----------------------|---------------------------|
| `nfhl` | `bbox=(min_lon, min_lat, max_lon, max_lat)` | FEMA National Flood Hazard Layer (ArcGIS); `effective_date`. | `EVENT_CLOSURE` (design-flood), or `ANNUAL_PROBABILITY` (annual exceedance) keyed on `FLD_ZONE`. |
| `shakemap` | `event_id` (or a `bbox`/time search) with `version=`/`source=` | USGS ShakeMap via ComCat; `event_id+version`. | `MMI_CLOSURE` keyed on the MMI band (floor 1..10). `shakemap.available_versions(event_id)` lists the versions to choose from. |
| `usdm` | `date` (snapped to the USDM valid **Tuesday**) | US Drought Monitor (NDMC ArcGIS, current week only); `weekly_date`. | `DROUGHT_FAILURE` keyed on `DM` (0..4). Weak, secondary hazard — defaults deliberately tiny. |
| `nri` | `geography="county"` (or `"tract"`) | FEMA National Risk Index (ArcGIS); annualized baseline (`release_version`). | `RISK_CLOSURE` keyed on the composite `RISK_RATNG` rating. `nri.risk_color(rating)` gives a fill color for maps. |

**`fetch(...) → (GeoDataFrame, Provenance)`.** Every fetcher returns the footprint as a WGS84
(EPSG:4326) `GeoDataFrame` — ready for `edge_probabilities` or a map risk layer — plus a `Provenance`
stamp (§36.7). Endpoints default to each source's public service and are overridable via an `endpoint=`
argument or a `GRAVEL_{NFHL,SHAKEMAP,USDM,NRI}_ENDPOINT` environment variable. `shakemap.fetch` in
search mode returns `(dict[event_id → GeoDataFrame], Provenance)` and skips events with no usable
ShakeMap. Each module also exposes a `*_color(...)` helper (`nfhl.zone_color`, `shakemap.mmi_color`,
`usdm.dm_color`, `nri` `RISK_COLORS`) giving an illustrative RGBA severity ramp for drawing the risk
layer.

**`edge_probabilities(graph, footprint, *, baseline=0.0, default_probability=None, rule=HazardRule.INTERSECTS, geometry=None, …) → np.ndarray`.**
`nfhl` also takes `elevated=` to keep road bridges open (§17.6).
Maps each footprint polygon's severity code to a probability (via the module's default table, or a
caller-supplied one), then marks the graph edges inside it — an edge takes a zone's probability when
`rule` places it inside (by default, when any part of it touches the polygon — §17.6), overlaps take the **max**, edges outside every zone get `baseline`. Returns a `float64[edge_count]` array in CSR edge order. Delegates to the
shared `gravel.datasets._hazard.edge_probabilities_from_frame` core (which reuses the C++
`hazard_edge_probabilities` PIP kernel, §33.5). Each fetcher's per-code field/table keyword mirrors its
source: `nfhl` (`zone_field="FLD_ZONE"`, `zone_probabilities=`), `shakemap` (`mmi_field="mmi"`,
`mmi_probabilities=`), `usdm` (`category_field="DM"`, `category_probabilities=`), `nri`
(`rating_field="RISK_RATNG"`, `rating_probabilities=`).

```python
import gravel
from gravel import datasets as ds

g, _ = ds.osm.load_with_metadata("county.osm.pbf")
ch = gravel.build_ch(g); idx = gravel.ShortcutIndex(ch)

flood, prov = ds.nfhl.fetch((-82.60, 35.55, -82.52, 35.64))   # (GeoDataFrame, Provenance)
probs = ds.nfhl.edge_probabilities(g, flood)                  # float64[edge_count], CSR order
res = gravel.stochastic_fragility(g, ch, idx, probs, gravel.StochasticFragilityConfig())
print(prov.summary())                                         # cite the pull
```

### 36.7 Provenance

The second element of every `fetch()` — a lean, citable stamp of what was pulled, from where, and when.
Deliberately **not** full lineage: just enough to cite the pull in a methods section and re-request it.

| Attribute | Type | Description |
|-----------|------|-------------|
| `dataset_id` | `str` | The catalog id (`"nfhl"`, `"shakemap"`, …). |
| `endpoint` | `str` | The exact endpoint queried. |
| `resolved_version` | `str` | The resolved version on the source's axis (flood effective date, `event_id/source/vN`, USDM valid Tuesday, NRI release). |
| `pulled_at` | `str` | ISO-8601 UTC pull time (second precision). |

| Member | Returns | Description |
|--------|---------|-------------|
| `to_dict()` | `dict` | Plain-dict record. |
| `to_json(**kwargs)` | `str` | Record as JSON (`**kwargs` forwarded to `json.dumps`). |
| `summary()` | `str` | One-line human-readable citation (`"{id}: {version} from {endpoint} @ {pulled_at}"`; also `str(prov)`). |

### 36.8 Network substrates

Gravel's fragility and cascade analyses are not road-specific — any graph with an
optional per-edge capacity works. There are five **alternative network substrates** plus an airline capacity overlay, all under
`gravel.datasets`. Each substrate loads to the same `(Graph, capacity)` shape a road graph does, so it
drops straight into `build_ch` / fragility / `stochastic_fragility` / cascade. The network loaders need
only numpy; the fetchers use stdlib `urllib` (`gridsfm` optionally `huggingface_hub`; `gtfs` needs a
free Transitland API key). In the catalog these carry `geometry=POINT` (or `NONE` for `opfdata`, which
ships no coordinates) and `access=FETCHER` for `gridsfm` / `opfdata` / `openflights` / `gtfs`, `BYO`
for `caida` and `t100`.

**C++ type — `NetworkGraph` (`gravel/datasets/network_graph.h`, in `gravel-datasets`).** The shared return
of every native parser: an infrastructure-network graph plus an optional CSR-aligned per-edge capacity.

```cpp
struct NetworkGraph {
    std::unique_ptr<ArrayGraph> graph;
    std::vector<double> capacity;  // CSR edge order; empty when the source carries no capacity
};
```

Five parsers each return a `NetworkGraph` and are bound to Python, where each returns `(Graph, capacity)`
with `capacity` as a per-edge numpy array (empty/`float64[0]` when the source has none):
`load_gridsfm_network(path)`, `load_opfdata_graph(path)`, `load_openflights_network(airports, routes,
collapse_parallel, drop_codeshare, node_iata*)`, `load_caida_itdk(ItdkConfig)`,
`load_gtfs_network(GtfsConfig)`. The `ItdkConfig` and `GtfsConfig` (+ `GtfsCapacityModel`) structs below
are bound too.

#### 36.8.1 Loaders (`gravel.datasets.{gridsfm, opfdata, caida, openflights, gtfs}`)

Every submodule exposes `load(...) -> (Graph, capacity)` — `Graph` is the usual `ArrayGraph`, `capacity`
a `float64[edge_count]` numpy array in CSR edge order (empty when the substrate has no native capacity).
The four fetch-backed substrates also expose `fetch(...)`; `caida` is bring-your-own only (CAIDA
Acceptable Use Agreement forbids a redistributing fetcher).

| Submodule | Domain | `load(...)` capacity | Node coords | `fetch(...)` | License |
|-----------|--------|----------------------|-------------|--------------|---------|
| `gridsfm` | power grid | thermal limits (MVA) | yes | `fetch(dest, name, hour)` — pulls a case JSON from the Hugging Face dataset `microsoft/GridSFM_US_power_grid` (prefers `huggingface_hub`, stdlib fallback). | MIT |
| `opfdata` | synthetic AC-OPF power | branch limits (MVA) | **none** | `fetch(dest, case_name, group, n_minus_one)` — downloads + extracts a tar group from the public `gridopt-dataset` GCS bucket. | CC BY 4.0 |
| `caida` | internet router topology | none | via optional `nodes_geo_path` | — (BYO only) | CAIDA AUA |
| `openflights` | air network | none (native) | yes | `fetch(dest)` — downloads `airports.dat` + `routes.dat`. | ODbL |
| `gtfs` | transit | schedule-derived persons/hour | yes | `fetch(dest, onestop_id, apikey \| feed_url)` — downloads + extracts a Transitland feed (needs a free Transitland key via `apikey=` or `GRAVEL_TRANSITLAND_APIKEY`, or a keyless direct `feed_url`). | per-feed |

`openflights.load(...)` takes an optional `with_codes=True`: it then returns a **third** element, the
node → IATA code list, alongside `(Graph, capacity)`.

```python
from gravel import datasets as ds

apts = ds.openflights.fetch("data/")                     # airports.dat + routes.dat
g, cap, iata = ds.openflights.load(*apts, with_codes=True)   # (Graph, capacity, node->IATA)
```

**GTFS major-city presets.** `gtfs.cities()` lists built-in city feeds; `gtfs.fetch_city(city, dest)`
pulls one by name — `"nyc"` (MTA subway), `"chicago"` (CTA), `"bart"` (SF Bay Area), and `"boston"`
(MBTA) are keyless direct pulls, `"dc"` (WMATA Metrorail) needs a free `api_key` (pass `apikey=` or set
`GRAVEL_WMATA_APIKEY`, sent as WMATA's `api_key` header). Names are case-insensitive with aliases
(`"new york"`, `"wmata"`, `"sf"`, …). It is a
thin preset over `fetch(feed_url=…)`; `fetch` also gained an `extra_headers=` argument for
authenticated agency ZIP endpoints.

```python
feed, prov = ds.gtfs.fetch_city("nyc", "data/nyc")   # keyless
g, cap = ds.gtfs.load(feed)                            # stops -> nodes, hops -> edges (persons/hr)
```

#### 36.8.2 Config structs (`ItdkConfig`, `GtfsConfig`, `GtfsCapacityModel`)

Bound alongside the loaders. `caida.load` / `load_caida_itdk` take an `ItdkConfig`; `gtfs.load` /
`load_gtfs_network` take a `GtfsConfig`.

**`ItdkConfig`** (CAIDA Internet Topology Data Kit):

| Field | Type | Description |
|-------|------|-------------|
| `nodes_path` | `str` | ITDK `.nodes` file. |
| `links_path` | `str` | ITDK `.links` file. |
| `nodes_geo_path` | `str` | Optional `.nodes.geo` file; populates node coordinates when present. |
| `expansion` | enum `CLIQUE` / `STAR` | How a multi-access link (a hyperedge over its interfaces) is expanded into node-to-node edges. |
| `drop_placeholder_nodes` | `bool` | Drop ITDK placeholder / no-address nodes. |

**`GtfsConfig`** (GTFS transit feed):

| Field | Type | Description |
|-------|------|-------------|
| `dir` | `str` | Directory of the unzipped GTFS feed. |
| `capacity_model` | `GtfsCapacityModel` | Per-mode nominal vehicle capacity used to turn scheduled trips into a persons/hour edge capacity. |
| `window_hours` | `double` | Service window (hours) over which scheduled trips are counted to derive the hourly capacity. |

`GtfsCapacityModel` is the per-mode nominal-capacity table (persons per vehicle by GTFS route type)
that, combined with `window_hours`, yields the schedule-derived persons/hour capacity on each edge.

#### 36.8.3 T-100 airline capacity overlay (`gravel.datasets.t100`)

An `ATTRIBUTE_OVERLAY` (catalog kind), **not** a graph source: it carries seat/passenger capacity for the
`openflights` air network. Bring-your-own CSV — a BTS T-100 Segment export from BTS TranStats (US
public domain); there is no fetcher.

| Function | Returns | Description |
|----------|---------|-------------|
| `load(csv, value_field='SEATS')` | `dict[(origin, dest), value]` | Parse a T-100 Segment CSV into a per-airport-pair table keyed on the `(origin, dest)` IATA pair. `value_field` selects the column (e.g. `'SEATS'`, `'PASSENGERS'`). |
| `edge_capacity(graph, node_iata, table)` | `np.ndarray` | Per-edge capacity for an OpenFlights graph, key-joined on the ordered IATA pair. `node_iata` is the node → IATA list from `openflights.load(..., with_codes=True)`; returns `float64[edge_count]` in CSR edge order. |

```python
from gravel import datasets as ds

g, cap, iata = ds.openflights.load(*ds.openflights.fetch("data/"), with_codes=True)
t100 = ds.t100.load("T_T100_SEGMENT.csv", value_field="SEATS")   # {(origin, dest): seats}
seat_cap = ds.t100.edge_capacity(g, iata, t100)                  # float64[edge_count], CSR order
```

### 36.9 Chicago Traffic Tracker (`gravel.datasets.chicago_traffic`)

Open bus-probe arterial congestion for Chicago (City of Chicago Traffic Tracker). Speed is of vehicles
*moving through* a segment, not a volume; the no-data sentinel is **`-1`** (no probe that interval),
distinct from `0` (stopped). A road **closure reads as a sustained run of `-1`** (the segment goes
dark), not speed 0. Coverage is bus-served arterials only. Stdlib `urllib`; no key for light use.

| Function | Returns | Description |
|----------|---------|-------------|
| `load_segments(bbox=None)` | `(Graph, list[Segment], Provenance)` | Segments → routable graph (edge weight = free-flow seconds); `Segment` metadata is re-aligned to CSR edge order. `bbox=(min_lat,min_lon,max_lat,max_lon)` restricts to a corridor. |
| `free_flow_speeds(ids, hours=(1..5))` | `dict[str, float]` | Per-segment free-flow mph = mean overnight speed. |
| `congestion_profile(ids, start, end, weekdays_only=True)` | `dict[str, dict[int, float]]` | Mean speed by hour over `[start, end)` (ISO dates; bounded so the multi-year history doesn't time out). |
| `detect_closures(start, end, min_days=3, ...)` | `list[ClosureEvent]` | Closures as natural experiments: a segment goes dark **while a neighbor slows** (the go-dark alone is ambiguous — coverage gaps also read `-1`). |

`ATTRIBUTION` names the required City-of-Chicago credit. `GRAVEL_CHICAGO_ENDPOINT` overrides the host.
See `examples/python/10_flow_calibration_chicago.py` for the end-to-end calibration study.

## 37. Flow layer — traffic assignment (`gravel.flow`, **experimental**)

A demand-driven traffic-assignment layer *on top of* the topological core (outside DD-6): it consumes
any `(Graph, capacity)` — road, transit (`gtfs.load`), or synthetic — plus an O-D `demand` dict and
solves for equilibrium flows. **Experimental:** the solver is exact (reproduces the Sioux Falls
User-Equilibrium benchmark) and recovers a known θ on synthetic data, but real θ does **not** identify
from open corridor data (see the verdict and the regional-ODME path in
[`docs/FLOW_LAYER.md`](docs/FLOW_LAYER.md)). Solver needs only numpy; the `[sue]` extra reserves the
calibration tooling.

| Function / type | Returns | Description |
|-----------------|---------|-------------|
| `assign(graph, capacity, demand, config=FlowConfig())` | `FlowResult` | User Equilibrium (`theta=None`, Frank-Wolfe) or stochastic UE (finite `theta`, Dial STOCH logit + MSA). `FlowResult` carries `edge_flows`, `edge_times`, `total_travel_time`, `relative_gap`, `iterations`. |
| `flow_fragility(graph, capacity, demand, scenario_edges, config=None)` | `FlowFragilityResult` | Region-wide cost of failing `scenario_edges` after demand re-equilibrates: **ΔTSTT** (+ fraction) and **stranded demand** (trips whose O-D the closure disconnects). |
| `calibrate_theta(graph, capacity, demand, observations, ...)` | `CalibrationResult` | Fit the logit dispersion θ to observed diversion (`observable="congestion"` speed slowdown, primary; `"flow"` volume, secondary). Returns best-fit θ + the full error-vs-θ curve. |
| `diversion_flows(...)`, `bpr(...)`, `load_tntp(...)` | — | Predicted post-closure flows; the BPR volume-delay function; TNTP benchmark loader. |
| `FlowConfig`, `FlowResult`, `FlowFragilityResult`, `ClosureObservation`, `CalibrationResult` | — | `FlowConfig(alpha=0.15, beta=4.0, theta=None, max_iterations=..., gap_tol=...)`. |

Transit (F4, scaffold): `gtfs.load` returns `(Graph, capacity)`, so `assign` / `flow_fragility` apply to
GTFS transit graphs unchanged (rider-reroute ΔTSTT + stranded riders). Live GTFS-Realtime integration is
deferred (research-track).

---

## 38. Synthetic graphs, validation and serialization

### Synthetic graphs (`gravel/validation/synthetic_graphs.h`)

Small graphs for tests and examples. None has coordinates.

| Function | Returns |
|----------|---------|
| `make_grid_graph(rows, cols)` | Two-way grid, every weight 1.0. |
| `make_random_graph(n, m, min_w=1.0, max_w=100.0, seed=42)` | Random connected graph with `n` nodes and `m` edges. |
| `make_tree_with_bridges(n, extra_edges, seed=42)` | Random spanning tree plus `extra_edges` shortcuts, so most edges are bridges. |

### Validation (`gravel/validation/`)

| Function | Checks |
|----------|--------|
| `validate_ch` (Python: `validate`) | Hierarchy distances against plain Dijkstra, on every pair or a sample. |
| `validate_fragility(ch, shortcut_index, graph, sample_count=100, tolerance=1e-6)` | `route_fragility` against removing each edge and rerunning Dijkstra. |
| `validate_shortcut_interaction(ch, shortcut_index, graph, sample_count=100, tolerance=1e-6)` | `BlockedCHQuery` against Dijkstra with the same edges removed. |

`validate_ch` returns a `ValidationReport` (`passed`, `pairs_tested`, `mismatches`, `max_absolute_error`, `failures`); the
others return a `FragilityValidationReport` (the same without `failures`, plus `edges_tested`).

### Saving and loading (C++)

| Function | Header |
|----------|--------|
| `save_graph`, `load_graph`, `load_graph_mmap` | `gravel/core/graph_serialization.h` (`.gravel.meta`) |
| `save_ch`, `load_ch`, `load_ch_mmap` | `gravel/ch/ch_serialization.h` (`.gravel.ch`) |

The `_mmap` variants read through a memory map, which avoids buffering large files twice.

### Other helpers

| Function | Description |
|----------|-------------|
| `build_ch_with_config(graph, config)` (Python) | `build_ch` with a `CHBuildConfig` (§3). |
| `outgoing_edges(graph, node)` (Python) | List of `(target, weight)` for one node. |
| `graph_from_endpoints` (C++, `gravel/core/graph_build.h`) | Build a graph from edge endpoint coordinates, merging endpoints that round to the same place. Used by `interop.from_geodataframe`. |
| `simplify_edge_geometry` (C++, `gravel/core/edge_geometry.h`) | Thin out road shapes (Douglas–Peucker) before drawing them. |
| `network_disruption` (C++, `gravel/analysis/network_disruption.h`) | Connectivity-loss curve and the stage at which each edge is stranded. Used by `viz.connectivity_curve` and `viz.disconnection_rounds`. |

---

## 39. Access to services (`gravel.services`)

Who can still reach a hospital, fire station or other service. A Python layer on the public API that needs pandas
(`pip install gravel-fragility[datasets]`).

### 39.1 Facilities

`Facilities` is a list of places in which **every location has a source and a date**.

```python
from gravel import services

places = services.Facilities.from_csv(
    "pharmacies.csv",
    service="pharmacy", source="State pharmacy board", date="2026-11-01",
    columns={"Latitude": "lat", "Longitude": "lon"},
)
print(places.summary())
```

| Column | Required | Meaning |
|---|---|---|
| `lat`, `lon` | yes | WGS 84 degrees. A GeoDataFrame's points supply them. |
| `service` | yes | The type of service. Any name you like. |
| `source` | yes | Where the location came from. |
| `date` | yes | When the source last updated the record. Not proof that the place is still open. |
| `id` | no | Must be unique. Without this column, rows are numbered `row 1`, `row 2`, … |
| `name`, `address`, `originator` | no | `originator` is who recorded the location; the source, if not given. |

`service`, `source`, `date` and `originator` can also be given once as arguments, which fill only the rows that have none.

Write dates as `YYYY-MM-DD`. A date like `03/12/2021` is read month first, unless another date in the column can only be day first.
Column names match in any case. Renaming a column that is not there is an error.

| Member | Description |
|---|---|
| `from_records(records, *, service, source, date, originator, columns)` | From a DataFrame, a GeoDataFrame of points, or a list of dicts. |
| `from_csv(path, ...)` | The same from a file. Text stays text, so ids keep leading zeros. |
| `table` | The usable facilities, one row each. |
| `rejected` | Rows set aside, as they arrived, with a `reason`: no source, no date, date in the future, location out of range and so on. |
| `corrections` | Every correction, beside everything the original record said. |
| `correct(id, lat, lon, *, source, date, address, note)` | Move a facility. The old address is dropped, so give the new one if you will match it to Medicare. |
| `close(id, *, source, date, note)` | Remove one that no longer operates. |
| `add(service, name, lat, lon, *, source, date, id, address, note)` | Add one that is missing. |
| `without(*ids)` | Leave facilities out as a what-if. Not recorded as a correction. |
| `only(*services)` | Keep these types. |
| `since(date)` | Set aside records last updated before `date`. |
| `possible_duplicates(within_m=100)` | Pairs of the same type that are close together. Nothing is merged. |
| `summary()` | Counts, sources, record ages, corrections and rows set aside, as text. |
| `services`, `provenance` | The types present; the download stamps, for fetched lists. |

`services.combine(a, b, ...)` joins lists and raises if an id repeats. No method changes a list in place. A list in which no
row is usable raises an error rather than returning nothing.

### 39.2 Population

`Population` holds where people live: a `table` of `id`, `lat`, `lon` and `population`, with one `source` and `date` for the
whole list. Build it with `from_records(records, *, source, date, columns)` or `from_csv(path, ...)`. `rejected`, `total`,
`provenance` and `summary()` work as above.

### 39.3 US sources (`gravel.services.us`)

```python
from gravel.services import us

area = (-84.4, 35.0, -82.7, 35.8)              # west, south, east, north
places = us.facilities(area, services=["hospital", "fire_station"])
people = us.population(area)
```

| Function | Source |
|---|---|
| `us.facilities(bbox, services=("hospital",), *, endpoint, timeout=60)` | USGS National Structures Dataset. Types: `hospital`, `ambulance`, `fire_station` (fire and EMS), `police`, `school`; `us.SERVICES` gives the USGS name of each. |
| `us.population(bbox, *, endpoint, timeout=60)` | 2020 Census block groups, each placed at its center of population. 50 states, DC and Puerto Rico. |

- **Ask for an area larger than the one you are studying.** The nearest hospital is often in the next county.
- `date` is when USGS last edited a record. It does not show that the place is still open, or still there. Use `correct`,
  `close` and `add` where you know better.
- Hospitals are *listed* hospitals. USGS does not say which have an emergency department; the next part does.
- **Some locations are out of date, mostly in older records.** We looked up the current address of 108 USGS records in western
  North Carolina and nearby (December 2026):

  | Type | Checked | Wrong | Could not settle |
  |---|---|---|---|
  | Hospitals (all 8 in the westernmost NC counties) | 8 | 1 | 0 |
  | Ambulance services | 25 | 2 | 6 |
  | Fire stations | 25 | 2 | 1 |
  | Police stations | 25 | 4 | 1 |
  | Schools | 25 | 1 | 1 |

  "Wrong" means closed, or operating more than 300 m from where USGS has it. All 10 were among the 66 records last edited in 2021
  or earlier; none were among the 42 edited since. The wrong hospital, Angel Medical Center in Franklin, moved about 2 km in 2022.
  This is one rural region, so do not read it as a national rate.
- **Errors like these matter less for totals than for single towns.** Correcting the hospital list for the eight westernmost NC
  counties moved the average trip by 0.1 minutes. The share cut off in a flood went from 52% to 48%, because so few hospitals
  serve that area. Look up the facilities that a whole valley depends on. Every record and its source:
  [`usgs_facility_check.csv`](https://github.com/rhoekstr/gravel/blob/main/data/sample-results/usgs_facility_check.csv).
- A type with none in the area gives a warning. If USGS cannot be reached, or sends fewer records than it says it has, you get
  an error rather than a short list. The same goes if USGS moves a type of service to another layer.

**Only hospitals with an emergency department**

```python
hospitals = us.facilities(area, services="hospital")
found = us.emergency_departments(
    hospitals,
    "Hospital_General_Information.csv", released="2026-10-26",
    visits="Timely_and_Effective_Care-Hospital.csv",
)
print(found.summary())
emergency_rooms = found.facilities             # use these in services.access
```

You download the two files from Medicare, because its site turns programs away:
[Hospital General Information](https://data.cms.gov/provider-data/dataset/xubh-q36u), whose page gives the release date, and
[Timely and Effective Care - Hospital](https://data.cms.gov/provider-data/dataset/yv7e-xc69). The second is optional, and worth having.

A hospital counts if Medicare says it has emergency services, if it reported emergency visits, or if it is a critical access or rural
emergency hospital, which must provide emergency care.

| Option | Meaning |
|---|---|
| `medicare`, `released` | The hospital list, as a path or DataFrame, and its release date. Use the whole national file. |
| `visits` | The second file. Without it, no "no" can be checked, and you get a warning. |
| `same_as` | `{"your id": "medicare id"}` where you know better, or `None` for a hospital that is not on the list. Name each site if several have a department. |
| `leave_out` | Medicare hospital types that never count. `("Psychiatric",)` by default; `()` counts every type. |

| Result | Contents |
|---|---|
| `facilities` | The hospitals that have one, as service type `emergency_department`. The rest are in its `rejected`, with the reason. |
| `possible` | Those plus the hospitals Medicare's records cannot settle: unlisted ones, other sites of listed ones, and a "no" that could not be checked. Not every one has a department, so try both lists. |
| `matches` | One row per hospital: `decision`, `matched_by` (`address`, `name` or `you`), `evidence`, `name_agreement`, and the Medicare record it was matched to, or the closest one if none was good enough |
| `missing` | Hospitals with emergency care that only Medicare lists, in the ZIP code areas your list covers |
| `summary()`, `released` | Counts by reason, as text; the release date |

- **Medicare's "no" is often wrong.** Of 276 general hospitals with a "no" in October 2026, 123 had reported their emergency
  department's volume to Medicare. Always pass `visits`.
- **Children's and veterans' hospitals cannot be checked**, because Medicare publishes no emergency figures for them. A "no" from one is
  unsettled, so some large children's hospitals are only in `possible`.
- **Medicare does not define its yes or no**, and nothing here says whether a department is open now or can treat every emergency.
- **Matching is by address, then by name** within the same city or ZIP code, because Medicare gives no coordinates. If the address
  agrees only in part, such as the same street in the next town, the names must agree somewhat too. Your own list needs addresses written
  as `street, city, ST 12345`; you are told how many could not be read.
- **Second campuses are the main gap.** Medicare lists a hospital once, even if it has several sites, so the others go to `possible`.
- **If a hospital is in your list twice, over 1 km apart**, the one nearest the other hospitals in its city counts, and a warning names it
  so you can check. Six hospitals nationwide are like this. Settle one with `same_as`.
- **Checked against 72 hospitals nationwide** (December 2026), looked up without seeing Gravel's answer:

  | Gravel's decision | Checked | Has one | Does not | Unclear |
  |---|---|---|---|---|
  | Counted | 27 | 26 | 1 | 0 |
  | Unsettled, so only in `possible` | 26 | 13 | 13 | 0 |
  | Medicare says no, and no visits reported | 11 | 1 | 8 | 2 |
  | Not on the list, with a specialty in the name | 8 | 0 | 8 | 0 |

  So trust what is counted, and expect `facilities` to be missing some, mostly in cities. The sample is small and drew more from the
  harder cases on purpose. The rules were refined afterwards, partly from what it showed, which moved five of these from "no" to
  unsettled. Every record and its source:
  [`emergency_department_check.csv`](https://github.com/rhoekstr/gravel/blob/main/data/sample-results/emergency_department_check.csv).
- **Nationally**, 4,299 of the 6,575 hospitals USGS lists are counted, and 1,226 more are unsettled.

### 39.4 Access before and after (`services.access`)

```python
from gravel import services
from gravel.datasets import osm
from gravel.services import us

graph = osm.load("region.osm.pbf")             # the full road map, with travel times
area = (-84.4, 35.0, -82.7, 35.8)

result = services.access(
    graph,
    us.facilities(area, services=["hospital", "fire_station"]),
    us.population(area),
    edge_probabilities=chance_of_closing,      # 0 to 1
    slowdown=times_longer,                     # 1 = normal, 3 = takes three times as long
    time_limits=[15, 30, 60],                  # minutes
    runs=200, seed=1,
)
print(result.summary())
```

Each type of service is analyzed on its own. Trips start or end partway along a road, exactly where the place meets it. If that road
closes, the place is cut off. A place exactly at a junction is cut off only if every road there closes. People at the same point as
a facility are already there, so they are cut off from it only if it stops operating.

**Two ways to say which roads.** Name them by the junctions at their ends: a list of pairs for `closed`, and a dict for the other two.
A pair covers both directions, unless `pair_directions` is off, and every road that joins those two points directly. A pair with no
road is an error.

```python
closed = [(0, 1), (2, 3)]
chance_of_closing = {(0, 1): 0.5}              # every other road stays open
times_longer = {(0, 1): 3}
```

Or give an array with one value per directed edge. Arrays follow `graph.to_coo()`, not the order in which you listed the roads.

**To check a result:** no trip gets shorter when a road closes or slows, a place is cut off only when every route to every open
facility is closed, and with nothing changed, before and after are the same.

| Option | Meaning |
|---|---|
| `closed` | Roads closed in every run: `[(10, 12)]`, or True/False per edge |
| `edge_probabilities` | Chance that each edge closes: `{(10, 12): 0.5}`, or one value per edge. Drawn once per road in each run; see below. |
| `slowdown` | How many times longer each road takes, 1 or more: `{(10, 12): 3}`, or one value per edge. The road stays open. |
| `closed_facilities` | Id or ids of facilities that stop operating |
| `runs`, `seed` | 100 and 42 by default. Used only when `edge_probabilities` leaves something to chance; otherwise there is one run. The same seed gives each road the same random numbers in every scenario. |
| `time_limits` | Minutes, for the "within 30 minutes" shares. 15, 30 and 60 by default. Exactly 30 minutes counts as within 30. |
| `direction` | `"to"`: people travel to the service. `"from"`: it travels to them. One value, or `{service: direction}`. Ambulances, fire stations and police default to `"from"`, everything else to `"to"`. `Fire Station` counts as `fire_station`. |
| `max_snap_m` | How far people may be from a road, 2,000 m by default. A rural block group's center is often well off the road. |
| `max_facility_snap_m` | How far a facility may be from a road, 500 m by default |
| `pair_directions` | Both directions of a road close together, at the larger of their two probabilities. On by default. |
| `whole_roads` | For `edge_probabilities`: whether everything from one junction to the next is one road. By default yes for an array, and no for roads named by their ends, which each close on their own. |

| Result | Contents |
|---|---|
| `summary()` | What was changed, people cut off, how often anyone is, extra minutes, and who is within each time limit or beyond it, then the sources and their ages |
| `to_frame()` | One row per place and service |
| `runs_frame()` | One row per run and service, in people |
| `facility_frame()` | One row per facility |
| `facilities`, `origins` | What went in |
| `runs`, `seed`, `time_limits`, `direction` | The settings used |
| `scenario` | How many road links were closed, at risk or slowed, and which facilities closed. A link joins two points of the graph directly, and its two directions count once. |
| `minutes_before`, `minutes_after` | The minutes themselves, by service: places, and runs × places. Infinite means cut off. |
| `notes` | Anything that could make the numbers misleading |

| `to_frame()` column | Meaning |
|---|---|
| `id`, `lat`, `lon`, `population` | The place |
| `status` | `counted`; `already unreachable`: no route even with every road open; `off the map`: too far from any road, not counting small separate pieces of the map |
| `snap_m` | Meters from the place to the road it was attached to |
| `facility_id`, `facility` | The nearest one with every road open |
| `minutes_before` | Travel time with every road open |
| `cut_off` | Share of runs, 0 to 1, in which no facility could be reached |
| `minutes_after`, `minutes_added` | Averages over the runs in which one could |
| `switched` | Share of runs in which a different facility was nearest. If two are exactly as near, either may be named. |
| `within_30_before`, `within_30_after` | Share of runs within the limit, one pair for each limit |

| `runs_frame()` column | Meaning |
|---|---|
| `people` | People with a route when every road is open. The other counts are out of them. |
| `cut_off`, `switched` | People cut off, and people whose nearest facility changed |
| `added_median`, `added_p90`, `added_max` | Minutes added, over the people not cut off |
| `time_ratio` | Their total travel time, as a multiple of what it was |
| `within_30_before`, `within_30_after` | People within the limit |

`facility_frame()` is the facility table plus `snap_m` and the number of people each facility is nearest to: `people_before`,
and `people_after` averaged over runs. `snap_m` is missing for a facility that was too far from a road to be used.

**How roads close**

A map draws one road as many short edges, about 6 to 13 on the maps we tried. Drawing each edge separately would make a road likelier
to close just because it is drawn in more pieces. So with one value per edge, each run draws one random number per *road*, meaning
everything between two junctions, and an edge closes when that number is below the edge's own probability. Roads you name by their
ends are different: each is a road of its own, with its own number. `whole_roads` chooses either way.

- Every edge still closes as often as its probability says. If the two directions of a road differ, both use the larger.
- Stretches of one road at equal risk close together. A stretch at higher risk can close while the rest stays open, and a
  bridge at zero never closes.
- Different roads are independent, which understates how a real flood closes many nearby roads at once.
- Roads you give no probability, or that lie outside the hazard data you fetched, never close.
- `stochastic_fragility` draws per edge, so its runs differ from these on a full map. On a simplified graph an edge already is
  a road.
- Averages settle slowly on large maps, because a few closures can decide access for many people. Compare two seeds before
  quoting a number; if they disagree, raise `runs`.
- With the same seed, raising a probability only ever closes more roads, so differences between two scenarios come from the
  scenarios and not from luck. Name the roads in both scenarios or in neither, because the two draw their numbers differently.

**Reading the numbers**

- **"Cut off" means no open route to any listed facility of that type on this map.** People with no route even before, or too far
  from a road, are reported separately and left out of the shares.
- **A place depends on the one road it is attached to.** The Census gives one point per block group, so when that road closes,
  everyone in the block group counts as cut off. Real households are spread over many roads. Treat results for a single block
  group as rough.
- **An average can describe something that never happens.** If a bridge that serves 270 people closes in 31% of runs, 84 are cut off
  on average, but it is always 270 or nobody. `summary()` says how often anyone is cut off, and `cut_off` in `to_frame()` gives the
  chance for each place.
- **Extra minutes are averages over people who can still get there.** Read them with the number cut off: closing more roads can
  lower the average by removing the longest trips.
- **Travel times come from the road map's assumed speeds**, with no traffic, turn delays, dispatch time or time to leave the house.
- **Use a map larger than the area you are studying.** You get a warning if a facility that is off the map is closer, in a
  straight line, than the one someone was matched with. `notes` always counts the facilities that were not used.
- **The road map must be weighted in seconds**, as `osm.load` gives. You get a warning if the speeds that implies are not
  believable.
- **Separate pieces of the map.** On a large map, a piece that joins nothing else is never used to attach a place if it has fewer
  than 100 map points, about a dozen roads: it is usually an unconnected parking lot. The bar is lower on smaller maps, 1% of the
  largest piece, so a small network you list yourself keeps every piece. One-way dead ends are never used either.
- Do not use a simplified graph: removing or merging roads changes which ones a trip depends on.

### 39.5 Ranking roads (`services.rank_roads`)

Closes every road, one at a time, and ranks them by the people who lose access to a service.

```python
ranking = services.rank_roads(
    graph,
    us.facilities(area, services=["hospital"]),
    us.population(area),
    whole_roads=True,                          # for a map; leave it out for a network you listed yourself
)
print(ranking.summary())
roads = ranking.to_frame()
```

Roads that cut people off come first, by how many. The rest follow by the total time they add. Each type of service gets its own
ranking. `edge_fragility` answers a different question, about the network alone, and may put other roads first.

Every other road stays open at its normal speed. To choose which icy road to plow first, or which closed road to repair first, run
`services.access` once per road with that road cleared:
[an example](https://github.com/rhoekstr/gravel/blob/main/docs/ACCESS_GUIDE.md#7-choose-which-road-to-plow-or-repair-first).

| Option | Meaning |
|---|---|
| `whole_roads` | Off: each link between two points of the graph is a road, in both directions. On: everything from one junction to the next is one road, as in `services.access`. |
| `direction`, `max_snap_m`, `max_facility_snap_m` | As in `services.access` |

| Result | Contents |
|---|---|
| `summary(most=5)` | For each service, the top roads that cut people off and the top roads by total time added, then the sources and their ages |
| `to_frame()` | One row per service and road that affects anyone, most important first |
| `closed(road)` | The edges of that road, ready for `services.access(closed=...)` |
| `roads`, `people` | How many roads were compared, and how many people can reach each service with every road open |
| `facilities`, `origins`, `direction`, `notes` | As in `services.access` |

| `to_frame()` column | Meaning |
|---|---|
| `road` | Its number, for `closed(road)` |
| `source`, `target` | The points at its ends. With `whole_roads`, the ends of its most central piece. |
| `cut_off`, `places_cut_off` | People who can no longer reach the service, and how many places they live in |
| `delayed`, `minutes_added` | How many others take longer, and by how much on average |
| `person_minutes` | The total time added |
| `lat`, `lon` | Halfway between `source` and `target` |
| `edge` | That piece's place in `graph.to_coo()`, for looking up its name in the map's tags |

Each row gives the same numbers as `services.access` with that road closed. Only roads on somebody's quickest route can matter, and
closing one only changes trips beyond it, so ranking all 330,000 roads of a western North Carolina map takes about 10 seconds. The
C++ routine underneath is `removal_distances`.

**On a map with US Census data, look at the time added too.** The Census puts about 1,000 people or more at one point, so roads that cut
people off are often just the small street that point falls on. In eight western North Carolina counties, all 722 roads that cut
anyone off from a hospital cut off a single point. Roads that many places share usually have a way around, and `person_minutes`
shows those: `roads.nlargest(10, "person_minutes")`.

With `whole_roads`, several roads in a row often tie, because a long road with side streets is many roads from junction to junction.
