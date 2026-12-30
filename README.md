# Gravel

**When roads flood or close, who gets cut off, and which roads matter most?**

**[Documentation](https://rhoekstr.github.io/gravel/)** · **[Project page](https://awrylabs.com/gravel.html)**, with maps and a flood demo

[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](https://opensource.org/licenses/Apache-2.0)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![C++20](https://img.shields.io/badge/C++-20-orange.svg)](https://en.cppreference.com/w/cpp/20)

Gravel is a free Python and C++ library that finds the weak points in a road network: which roads matter most, who loses access to a
hospital when roads flood or close, and how much longer every other trip gets. Use OpenStreetMap or your own list of roads. It's for anyone planning for floods, snow,
landslides or road closures who can run a little Python.

```bash
pip install "gravel-fragility[datasets]"
```

Install `gravel-fragility` and import `gravel`. The package called `gravel` on PyPI is an unrelated project.

**A small town, two hospitals and a flood**, from your own junctions and roads:

```python
import gravel
import numpy as np
from gravel import services

junctions = [(35.00, -83.06), (35.00, -83.04), (35.00, -83.02), (35.00, -83.00), (35.02, -83.02)]  # lat, lon
roads = [(0, 1, 5), (1, 2, 5), (2, 3, 15), (2, 4, 5)]     # from, to, minutes
flooded = {(1, 2), (2, 4)}

# Build the network. Every road runs both ways, and times are in seconds.
start, end, minutes = np.array(roads + [(b, a, t) for a, b, t in roads]).T
graph = gravel.Graph.from_coo(len(junctions), start.astype(np.uint32), end.astype(np.uint32),
                              minutes * 60.0, np.array(junctions))

def at(junction, **more):
    lat, lon = junctions[junction]
    return {"id": str(junction), "lat": lat, "lon": lon, **more}

hospitals = services.Facilities.from_records([at(0, name="West"), at(3, name="East")],
                                             service="hospital", source="My list", date="2026-12-01")
people = services.Population.from_records([at(1, population=400), at(2, population=300), at(4, population=100)],
                                          source="My list", date="2026-12-01")

result = services.access(graph, hospitals, people, closed=flooded)
print(result.to_frame()[["id", "population", "minutes_before", "minutes_after", "cut_off"]])
```

```text
  id  population  minutes_before  minutes_after  cut_off
0  1       400.0             5.0            5.0      0.0
1  2       300.0            10.0           15.0      0.0
2  4       100.0            15.0            NaN      1.0
```

Junction 2 now drives east instead of west, and junction 4 is cut off. To check a result of your own: no trip may get shorter when a road
closes, `cut_off` is 1 only where every route to every hospital is closed, and with nothing closed, before and after are the same.

It also answers questions like:

- *"Which road matters most?"* That depends on what you count. `services.rank_roads` ranks every road by the people who lose a
  hospital or other service, and `gravel.edge_fragility` by the network itself: junctions stranded and length of the detour
  ([both, in one example](https://github.com/rhoekstr/gravel/blob/main/examples/python/16_which_road_matters_most.py)).
- *"How isolated does this location become when 10% of its roads fail?"*
- *"Which counties are most dependent on a single critical route?"*
- *"What's the composite fragility score for every US county?"*

The library is built around contraction hierarchies for fast shortest-path queries, and a Dijkstra + incremental SSSP pipeline for edge-removal analysis. On a 200K-node county graph, it computes isolation fragility in about 0.13 seconds.

## Installation

### pip

```bash
pip install gravel-fragility                 # the core, which needs only numpy
pip install "gravel-fragility[datasets]"     # adds access to services and hazard downloads
```

Binary wheels for Linux (x86_64, aarch64), macOS (arm64), and Windows (AMD64) × Python 3.10–3.13. OSM loading (`gravel.datasets.osm.load`, `OSMConfig`, `SpeedProfile`) ships enabled on every wheel, with no extra system dependencies required.

### From source

```bash
git clone https://github.com/rhoekstr/gravel.git
cd gravel
cmake -B build -DGRAVEL_BUILD_PYTHON=ON
cmake --build build -j
```

The default `GRAVEL_USE_OSMIUM=AUTO` enables OSM loaders when `libosmium` is present on the system and disables them gracefully when it isn't. CMake prints a clear status message either way. To hard-require libosmium (fail configure if missing), pass `-DGRAVEL_USE_OSMIUM=ON`. To opt out entirely, `-DGRAVEL_USE_OSMIUM=OFF`.

Install libosmium with:
- **macOS**: `brew install libosmium protozero`
- **Debian/Ubuntu**: `sudo apt install libosmium2-dev`
- **conda**: `conda install -c conda-forge libosmium`
- **vcpkg (Windows)**: `vcpkg install libosmium protozero`

### Checking OSM availability at runtime

```python
import gravel
if gravel.HAS_OSM:
    graph = gravel.datasets.osm.load("county.osm.pbf")
else:
    # Running on a build without OSM support (e.g., source build without libosmium).
    raise RuntimeError("gravel was built without OSM support")
```

## Quick Start

### Python

```python
import gravel

# Load a road network (from OSM PBF)
graph = gravel.datasets.osm.load("county.osm.pbf")

# Build contraction hierarchy (one-time cost)
ch = gravel.build_ch(graph)

# Compute isolation fragility for a location
cfg = gravel.LocationFragilityConfig()
cfg.center = gravel.Coord(35.43, -83.45)  # Bryson City, NC
cfg.radius_meters = 30000  # 30km

result = gravel.location_fragility(graph, ch, cfg)
print(f"Isolation risk: {result.isolation_risk:.3f}")
print(f"Reachable nodes: {result.reachable_nodes}")
print(f"Directional coverage: {result.directional_coverage:.2f}")
```

### Datasets

```python
import gravel

# Browse the catalog of supported datasets
gravel.datasets.list()          # -> list[Dataset]
print(gravel.datasets.summary())  # prints (and returns) a feature matrix

# Load a road network via the OSM submodule
graph = gravel.datasets.osm.load("county.osm.pbf")

# Fetch a hazard footprint (needs the gravel[datasets] extra)
gdf, provenance = gravel.datasets.nfhl.fetch(bbox=(-83.6, 35.3, -83.3, 35.6))
print(provenance.summary())  # {dataset_id, endpoint, resolved_version, pulled_at}
```
The hazard fetchers (`nfhl`, `shakemap`, `usdm`, `nri`) require the `gravel[datasets]` extra
(geopandas + shapely + pyproj); their `edge_probabilities(...)` output feeds `stochastic_fragility`.

### Access to services

```python
from gravel import services
from gravel.datasets import osm
from gravel.services import us

area = (-84.4, 34.85, -82.45, 35.85)               # west, south, east, north
result = services.access(
    osm.load("region.osm.pbf"),
    us.facilities(area, services=["hospital", "fire_station"]),   # USGS
    us.population(area),                                          # 2020 Census
    edge_probabilities=chance_of_closing,          # one value per directed edge, e.g. from nfhl.edge_probabilities
    time_limits=[15, 30], runs=200,
)
print(result.summary())
```

People cut off, minutes added and who still arrives in time, for any service you can list. Start with the
[access guide](https://github.com/rhoekstr/gravel/blob/main/docs/ACCESS_GUIDE.md). Needs the `gravel[datasets]` extra.

### Network substrates

Beyond roads, `gravel.datasets` onboards five infrastructure networks — power grids, internet
router topology, air routes, and transit — each `load(...)` returning `(Graph, capacity)` where
`capacity` is a per-edge numpy array (empty when the source has no native capacity). Fragility
analyses consume these graphs and their capacity vector, and the (topological) cascade runs on the
graph structure, exactly like a road graph.

```python
import gravel

# Power grid (thermal limits in MVA; node coords)
graph, capacity = gravel.datasets.gridsfm.load("case.json")

# Air network via OpenFlights: fetch the raw tables, then load
(airports, routes), prov = gravel.datasets.openflights.fetch("data/")
graph, capacity = gravel.datasets.openflights.load(airports, routes, with_codes=False)

# ...or with IATA codes, to key-join a BTS T-100 seat-capacity overlay
graph, capacity, node_iata = gravel.datasets.openflights.load(airports, routes, with_codes=True)
seats = gravel.datasets.t100.load("t100_segment.csv", value_field="SEATS")
capacity = gravel.datasets.t100.edge_capacity(graph, node_iata, seats)
```

The network loaders need only numpy; fetchers use stdlib `urllib` (`gridsfm` optionally
`huggingface_hub`; `gtfs` needs a free Transitland API key). `caida` (internet) and `t100` are
bring-your-own-data — no fetcher — per their source licenses.

### C++

```cpp
#include <gravel/gravel.h>
#include <gravel/datasets/osm_graph.h>  // needs libosmium

auto graph = gravel::load_osm_graph({"county.osm.pbf", gravel::SpeedProfile::car()});
auto ch = gravel::build_ch(*graph);

gravel::LocationFragilityConfig cfg;
cfg.center = {35.43, -83.45};
cfg.radius_meters = 30000;

auto result = gravel::location_fragility(*graph, ch, cfg);
std::cout << "Isolation risk: " << result.isolation_risk << "\n";
```

In a CMake project, `add_subdirectory(gravel)` and link the `gravel` target, or one of the smaller libraries below. See
[`examples/cpp`](https://github.com/rhoekstr/gravel/blob/main/examples/cpp/CMakeLists.txt).

## Key Features

### Sub-library architecture
Seven independent libraries with a strict dependency DAG — link only what you need:

| Library | Purpose | Dependencies |
|---------|---------|--------------|
| `gravel-core` | Graph representation, basic routing | stdlib, OpenMP |
| `gravel-ch` | Contraction hierarchy + blocked queries | gravel-core |
| `gravel-simplify` | Graph simplification, bridges | + gravel-ch |
| `gravel-fragility` | All fragility analysis (Eigen/Spectra) | + gravel-simplify |
| `gravel-geo` | Regions, snapping, point-in-polygon | + gravel-simplify |
| `gravel-datasets` | Dataset onboarding: OSM/TIGER loaders + catalog (libosmium) | + gravel-core, gravel-simplify, gravel-geo |
| `gravel-us` | US TIGER/Census specializations | + gravel-geo, gravel-datasets |

### Analysis modules

- **Route fragility** — per-edge replacement path analysis
- **Location fragility** — isolation risk for a geographic point, scored by intersections or by people
- **County fragility** — composite index combining bridges, connectivity, accessibility, fragility
- **Scenario fragility** — event-conditional analysis (hazard footprints, optionally counting every road that crosses the zone)
- **Progressive elimination** — degradation curve with Monte Carlo / greedy strategies
- **Tiled analysis** — spatial fragility fields for visualization
- **Access to services** — who can still reach a hospital, emergency department, fire station or any service you list, before and after roads close or slow down (`gravel.services`)
- **Region assignment** — node-to-polygon mapping (point-in-polygon)
- **Graph coarsening** — collapse regions into meta-nodes
- **Research depth** — capacity-aware importance (HCM PCE from OSM tags), stochastic fragility (Monte Carlo over per-edge failure probabilities, e.g. floodplain / FEMA-NFHL hazards), and experimental Motter–Lai cascading failure — all as disclosed, sweepable inputs
- **Visualization** — real per-edge road geometry plus static (`plot_fragility`), interactive (`interactive_map`), and animated (`animate_failure`, self-contained deck.gl HTML) maps via `gravel-fragility[viz]`
- **Dataset onboarding** — a unified `gravel.datasets` layer: a queryable catalog (`list()`/`info()`/`summary()`) plus per-dataset submodules with a consistent interface — `osm` and `tiger` loaders, and `nfhl`/`shakemap`/`usdm`/`nri` hazard overlays whose `fetch(...)` returns `(GeoDataFrame, Provenance)` and whose `edge_probabilities(...)` feeds `stochastic_fragility`. Hazard fetchers need the `gravel[datasets]` extra (geopandas + shapely + pyproj)
- **Network substrates** — five non-road infrastructure networks in `gravel.datasets`, each `load(...)` returning `(Graph, capacity)`: `gridsfm` and `opfdata` (power grids, capacity in MVA), `caida` (internet router topology), `openflights` (air routes), and `gtfs` (transit, persons/hour capacity), plus the `t100` BTS seat-capacity overlay for air graphs. Fragility analyses run on these graphs and their per-edge capacity, and the topological cascade on the graph structure, exactly like a road graph. The catalog now spans 12 datasets; loaders need only numpy
- **Flow layer (experimental)** — `gravel.flow`, a demand-driven traffic-assignment layer *on top of* the topological core: stochastic User Equilibrium (BPR congestion + logit route choice), `flow_fragility` for the region-wide delay cost of a failure (ΔTSTT + stranded demand), and a θ-calibration harness against real closure-induced slowdowns. The solver is exact (Sioux Falls) and recovers a known θ synthetically, but **real θ does not identify at corridor scale** — it ships experimental, with the gap and the regional-ODME path documented in [`docs/FLOW_LAYER.md`](https://github.com/rhoekstr/gravel/blob/main/docs/FLOW_LAYER.md). The `gravel.datasets.chicago_traffic` adapter and example 10 walk the real-data study.

### Performance

Measured on an Apple M-series laptop, 10 cores, Release build (2026-12-25; see
`bench/baselines/routing_performance.md`):

| Operation | 200K-node graph (Swain Co.) | 593K-node graph (Buncombe Co.) |
|-----------|-----------------------------:|--------------------------------:|
| OSM PBF load | 0.29s | 0.91s |
| CH build | 0.66s | 3.60s |
| CH distance query | 3.3 µs | 8.2 µs |
| CH route (with path unpacking) | 69.4 µs | 113.7 µs |
| Distance matrix cell (OpenMP, 10 threads) | 0.5 µs | 1.1 µs |
| Route fragility (per path edge, OpenMP) | ~10 ms | ~23 ms |
| Location fragility (60 Monte Carlo runs, 50-mi radius) | 0.13 s | 1.5 s |

The parallel kernels (distance matrix, route fragility) scale ~5× from 1→10 threads on
this machine. On macOS that needs Homebrew `libomp`. Numbers vary by CPU; the `perf_baseline.json` Google-Benchmark
regression gate is refreshed separately via `gravel_perf`.

At-scale benchmarks:
- **National per-county isolation fragility** (3,221 counties, 60 Monte Carlo runs each): about 2.5 hours
- **National inter-county fragility** (8,551 adjacent pairs incl. cross-state): about 7 hours

## Documentation

- **[HIGHLIGHTS.md](https://github.com/rhoekstr/gravel/blob/main/HIGHLIGHTS.md)** — what each big release brought; every change is in the [changelog](https://github.com/rhoekstr/gravel/blob/main/CHANGELOG.md)
- **[REFERENCE.md](https://github.com/rhoekstr/gravel/blob/main/REFERENCE.md)** — complete API reference (all functions, all types)
- **[docs/PRD.md](https://github.com/rhoekstr/gravel/blob/main/docs/PRD.md)** — product requirements and architecture
- **[Documentation site](https://rhoekstr.github.io/gravel/)** — guides and the Python API (source in [docs/](https://github.com/rhoekstr/gravel/tree/main/docs))
- **[examples/](https://github.com/rhoekstr/gravel/tree/main/examples)** — Python and C++ sample programs

## Example: National US County Analysis

```bash
# Run fragility analysis on all ~3,221 US counties
python scripts/national_fragility.py --output-dir output/

# Results are in output/county_isolation_fragility.csv
# Visualize with:
python scripts/visualize_results.py
```

Sample findings from the national run (December 2026, 60 Monte Carlo runs per county):

| Most vulnerable states | Mean risk |
|-----------------------|-----------|
| New Hampshire | 0.642 |
| Rhode Island | 0.607 |
| Connecticut | 0.581 |
| Maine | 0.570 |

| Most resilient states | Mean risk |
|----------------------|-----------|
| Kansas | 0.145 |
| Nebraska | 0.160 |
| Iowa | 0.160 |
| South Dakota | 0.167 |

The Great Plains grid-states score lowest — flat land with rectangular road networks have extensive redundancy. Mountain and coastal states score highest — constrained geography forces single-path corridors.

## Requirements

**From PyPI:** Python 3.10+. NumPy is installed automatically.

**From source:**
- C++20 compiler (GCC 11+, Clang 14+, MSVC 2022+)
- CMake 3.24+
- Python 3.10+ (for bindings)

**Optional, from source:**
- libosmium (for OSM PBF loading)
- Apache Arrow (for Parquet output)

**Fetched by CMake:**
- pybind11
- Spectra (Eigen is vendored in `third_party/`)
- nlohmann/json
- Catch2 (tests)

## Contributing

See [CONTRIBUTING.md](https://github.com/rhoekstr/gravel/blob/main/CONTRIBUTING.md). Bug reports and feature requests welcome via GitHub Issues.

## License

Apache 2.0 — see [LICENSE](https://github.com/rhoekstr/gravel/blob/main/LICENSE). Free for commercial and research use.

## Citation

If you use Gravel in academic work, please cite:

```bibtex
@software{gravel2026,
  author = {Hoekstra, Robert},
  title = {Gravel: Fast Road Network Fragility Analysis},
  year = {2026},
  url = {https://github.com/rhoekstr/gravel},
  version = {5.3.1}
}
```

## About

Gravel is an [Awry Labs](https://awrylabs.com/) project — see the [Gravel project page](https://awrylabs.com/gravel.html) for an overview. Also from Awry Labs: [Kindling](https://awrylabs.com/kindling.html).

Built by Robert Hoekstra — more projects and writing at [awrylabs.com](https://awrylabs.com/).
