# Quick Start

## 1. Load a road network

Gravel supports three graph sources:

### From an OSM PBF file

Included when you install with `pip`. Only a build from source needs libosmium.

```python
import gravel

# Download Swain County NC from Geofabrik first:
#   https://download.geofabrik.de/north-america/us/north-carolina.html
graph = gravel.datasets.osm.load("swain_county.osm.pbf")
print(f"{graph.node_count:,} nodes, {graph.edge_count:,} edges")
```

### From a CSV edge list

```python
# CSV with a header row: source,target,weight
graph = gravel.Graph.from_csv("edges.csv")
```

### Programmatically

```python
# A 10x10 grid
grid = gravel.make_grid_graph(10, 10)

# Or your own edges: (source, target, weight)
triangle = gravel.Graph.from_edges(3, [(0, 1, 5.0), (1, 2, 3.0), (2, 0, 4.0)])
```

For junctions with coordinates, use `Graph.from_coo`, as in the
[README example](https://github.com/rhoekstr/gravel#gravel).

The rest of this page uses the Swain County graph.

## 2. Build a contraction hierarchy

One-time cost that makes subsequent queries orders of magnitude faster:

```python
ch = gravel.build_ch(graph)
q = gravel.CHQuery(ch)

# Find the nearest road to two places, then route between them
snapper = gravel.Snapper(graph)
bryson_city = snapper.snap(gravel.Coord(35.431, -83.447)).edge_source
cherokee = snapper.snap(gravel.Coord(35.474, -83.315)).edge_source

result = q.route(bryson_city, cherokee)
print(f"{result.distance / 60:.0f} minutes, {len(result.path)} nodes")
```

## 3. Compute isolation fragility

Location fragility measures how vulnerable a specific point is to road failures:

```python
cfg = gravel.LocationFragilityConfig()
cfg.center = gravel.Coord(35.43, -83.45)  # lat/lon
cfg.radius_meters = 30000                   # 30km search radius
cfg.removal_fraction = 0.10                 # remove 10% of SP edges
cfg.seed = 42                                # reproducibility

result = gravel.location_fragility(graph, ch, cfg)

print(f"Isolation risk: {result.isolation_risk:.3f}")  # 0 = perfect, 1 = maximum risk
print(f"Reachable nodes: {result.reachable_nodes:,}")
print(f"Directional coverage: {result.directional_coverage:.2f}")
print(f"Directional asymmetry: {result.directional_asymmetry:.3f}")
```

### Interpret the result

- **`isolation_risk`** ∈ [0, 1]: composite score combining disconnection, distance inflation, coverage
- **`curve`**: degradation curve as edges are progressively restored
- **`directional_coverage`**: fraction of compass sectors reachable under max removal
- **`directional_asymmetry`**: HHI concentration of per-sector fragility

## 4. Assign regions and analyze counties

If you have boundary polygons (e.g., US Census TIGER files):

```python
# Load county boundaries
counties = gravel.load_regions_geojson("counties.geojson")

# Assign every graph node to a county
assignment = gravel.assign_nodes_to_regions(graph, counties)

# Summarize edges that cross county boundaries
borders = gravel.summarize_border_edges(graph, assignment)
print(f"{borders.total_border_edges} border edges across {borders.connected_pairs} county pairs")

# Collapse into a meta-graph (one node per county)
coarsened = gravel.coarsen_graph(graph, assignment, borders)
print(f"Coarsened: {coarsened.graph.node_count} regions, {coarsened.graph.edge_count} edges")
```

## 5. Scenario analysis

Simulate a hazard footprint (flood, wildfire, landslide):

```python
# Define hazard polygon
hazard = gravel.Polygon()
# ... populate with vertices ...

cfg = gravel.ScenarioConfig()
cfg.baseline.boundary = county_boundary
cfg.hazard_footprint = hazard  # automatically finds affected edges

idx = gravel.ShortcutIndex(ch)
result = gravel.scenario_fragility(graph, ch, idx, cfg)

print(f"Baseline composite: {result.baseline.composite_index:.3f}")
print(f"Scenario composite: {result.scenario.composite_index:.3f}")
print(f"Delta: +{result.delta_composite:.3f} ({result.relative_change*100:.1f}% increase)")
print(f"Edges blocked: {result.edges_blocked}")
print(f"Bridges blocked: {result.bridges_blocked}")
```

## 6. Progressive elimination

Build a full degradation curve:

```python
cfg = gravel.ProgressiveFragilityConfig()
cfg.base_config.boundary = county_boundary
cfg.k_max = 50  # remove up to 50 edges
cfg.selection_strategy = gravel.SelectionStrategy.GREEDY_BETWEENNESS

result = gravel.progressive_fragility(graph, ch, idx, cfg)

for level in result.curve[::5]:  # every 5th level
    print(f"k={level.k:3d}: composite={level.mean_composite:.3f}")
```

## Next Steps

- **[Road closures and emergency access: who can still reach help?](ACCESS_GUIDE.md)**: hospitals, fire stations and other services when roads fail
- **[Python API](api/python.md)**: every function and type
- **[Technical reference](reference.md)**: algorithms, formulas and the C++ API
- **[Example programs](https://github.com/rhoekstr/gravel/tree/main/examples)**: maps, flood dashboards, power grids
- **[National county scores](https://github.com/rhoekstr/gravel/tree/main/data/sample-results)**: results for all 3,221 US counties, and how to reproduce them
