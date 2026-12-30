# Gravel Examples

Runnable examples for common use cases, in both Python and C++.

## Python Examples

All Python examples assume the `gravel` package is installed:

```bash
pip install gravel-fragility
# Or from source: pip install -e .
```

### [01_basic_routing.py](python/01_basic_routing.py)
Build a synthetic graph, compute a contraction hierarchy, run shortest-path queries.

```bash
python python/01_basic_routing.py
```

### [02_location_fragility.py](python/02_location_fragility.py)
Compute isolation fragility for a geographic point using real OSM data.

```bash
# First download an OSM PBF file, then:
python python/02_location_fragility.py path/to/county.osm.pbf
```

### [03_county_analysis.py](python/03_county_analysis.py)
Assign graph nodes to counties, summarize border edges, compute per-county fragility.

```bash
python python/03_county_analysis.py county.osm.pbf counties.geojson
```

### More Python examples

| Example | What it shows | Needs |
|---------|---------------|-------|
| [04_research_depth.py](python/04_research_depth.py) | Capacity weighting, stochastic failure, cascades | nothing extra |
| [05_static_viz.py](python/05_static_viz.py) | A static fragility map | `[viz]` |
| [06_interactive_map.py](python/06_interactive_map.py) | An interactive map saved as HTML | `[viz]` |
| [07_animate_failure.py](python/07_animate_failure.py) | Animated road failures, for a notebook | `[viz]` |
| [08_asheville_flood_dashboard.py](python/08_asheville_flood_dashboard.py) | FEMA flood zones and a severed-trips dashboard | `[viz]`, network, an OSM extract |
| [09_power_grid_multihazard.py](python/09_power_grid_multihazard.py) | Power-grid fragility over FEMA hazard risk | `[datasets]`, network |
| [10_flow_calibration_chicago.py](python/10_flow_calibration_chicago.py) | Traffic rerouting around a real closure, and what it can't show | network |

### Access to services

Who can still reach a hospital or fire station when roads fail. Start with the
[access guide](https://github.com/rhoekstr/gravel/blob/main/docs/ACCESS_GUIDE.md).

| Example | What it shows | Needs |
|---------|---------------|-------|
| [11_access_by_hand.py](python/11_access_by_hand.py) | The measures on ten roads you can check on paper, with your own list | `[datasets]` |
| [12_hospital_access_flood.py](python/12_hospital_access_flood.py) | Who loses the hospital in a flood, with bridges open and closed | `[viz]`, network, an OSM extract |
| [13_fire_response_slowdown.py](python/13_fire_response_slowdown.py) | How late the fire engine is in snow and in a flood | same |
| [14_one_hospital_closes.py](python/14_one_hospital_closes.py) | What happens if each hospital closes | same |
| [15_shrinking_access.py](python/15_shrinking_access.py) | An animated map of access shrinking as a flood gets worse | same |
| [16_which_road_matters_most.py](python/16_which_road_matters_most.py) | Every road ranked by junctions and by people, on a town of seven roads | `[datasets]` |

Examples 12 to 15 share one road map. [`western_nc.py`](python/western_nc.py) has the commands that make it. Each takes one to
four minutes.

Install extras with, for example, `pip install "gravel-fragility[viz]"`.

## C++ Examples

Build all of them from the repository root:

```bash
cmake -S examples/cpp -B build-examples -DCMAKE_BUILD_TYPE=Release
cmake --build build-examples -j
```

- **[01_basic_routing.cpp](cpp/01_basic_routing.cpp)**: routing on a synthetic graph. Run `build-examples/basic_routing`.
- **[02_location_fragility.cpp](cpp/02_location_fragility.cpp)**: isolation risk for a place. Needs libosmium. Run
  `build-examples/location_fragility county.osm.pbf`.
- **[test_appalachia.cpp](cpp/test_appalachia.cpp)**: how much simplification shrinks a large region, and what it costs.
  Needs libosmium. Run `build-examples/simplify_region region.osm.pbf`.

[`cpp/CMakeLists.txt`](cpp/CMakeLists.txt) also shows how to use Gravel from your own CMake project.

## National US Pipeline

The full production pipeline lives in `scripts/`:

```bash
# Run the national analysis (downloads ~12GB of OSM data, takes about 2.5 hours
# plus the downloads)
python ../scripts/national_fragility.py --output-dir output/

# Visualize the results
python ../scripts/visualize_results.py
```

See the main [README](../README.md) for pipeline details.
