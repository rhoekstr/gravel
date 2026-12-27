---
myst:
  html_meta:
    description: "Gravel is a free Python and C++ library that finds the weak points in a road network: which roads a flood closes, and who can no longer reach a hospital."
"og:description": "Gravel is a free Python and C++ library that finds the weak points in a road network: which roads a flood closes, and who can no longer reach a hospital."
---

# Gravel: road network fragility in Python and C++

**Gravel is a free Python and C++ library that finds the weak points in a road network: which roads a flood closes, and who can no longer reach a hospital.**

```{toctree}
:caption: Getting Started
:maxdepth: 2

installation
quickstart
ACCESS_GUIDE
```

```{toctree}
:caption: Reference
:maxdepth: 2

api/python
reference
```

```{toctree}
:caption: Design
:maxdepth: 1

PRD
FLOW_LAYER
SERVICE_ACCESS
```

```{toctree}
:caption: Project
:maxdepth: 1

highlights
changelog
contributing
PUBLISHING
```

## Overview

Gravel is a C++ library with first-class Python bindings that quantifies how vulnerable road and other infrastructure networks are to edge failures. It combines contraction-hierarchy routing with replacement-path fragility analysis to produce composite isolation scores for geographic regions.

### Why Gravel?

Traditional routing libraries answer "what is the shortest path?" Gravel answers "how does that path degrade when edges fail?" This matters for:

- Disaster preparedness and emergency management
- Infrastructure planning and redundancy analysis
- Transportation equity research
- Resilience engineering

### Quick Example

```python
import gravel

# Load a road network
graph = gravel.datasets.osm.load("county.osm.pbf")
ch = gravel.build_ch(graph)

# Compute isolation fragility
cfg = gravel.LocationFragilityConfig()
cfg.center = gravel.Coord(35.43, -83.45)
cfg.radius_meters = 30000

result = gravel.location_fragility(graph, ch, cfg)
print(f"Isolation risk: {result.isolation_risk:.3f}")
```

## Features

- **Fast**: a 200,000-node county loads and preprocesses in about a second, and shortest-path queries take microseconds
- **Several ways to fail a network**: random and worst-first road closures, hazard footprints, per-road closure probabilities
- **Weighted by people, if you like**: score isolation by who lives there, not just by intersections
- **Access to services**: who can still reach a hospital or fire station when roads fail, and how much longer it takes. See the [guide](ACCESS_GUIDE.md)
- **Hazards and networks included**: loaders for FEMA flood zones, ShakeMaps, drought and FEMA's risk index, plus power, internet, air and transit networks
- **US-ready**: Census TIGER boundary loaders and FIPS lookups
- **Maps**: static, interactive and animated, through `gravel.viz`

Runnable example programs are in the
[`examples/`](https://github.com/rhoekstr/gravel/tree/main/examples) folder, and scores for every US county are in
[`data/sample-results/`](https://github.com/rhoekstr/gravel/tree/main/data/sample-results).

## Indices and tables

- {ref}`genindex`
- {ref}`modindex`
- {ref}`search`
