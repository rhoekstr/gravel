# Python API

Every public function and type in the `gravel` package. For formulas, algorithms and what each field means, see the
[technical reference](../reference.md).

Location, progressive, county, edge, stochastic and tiled results have a `to_frame()` method that returns a pandas
DataFrame (`pip install "gravel-fragility[interop]"`).

Three flags say what a build includes. `gravel.HAS_OSM` and `gravel.HAS_OPENMP` are true in the published wheels.
`gravel.HAS_ARROW` is true only in source builds with Apache Arrow, which add `write_fragility_parquet`,
`write_betweenness_parquet` and `write_county_fragility_parquet`.

## Graphs and routing

### Graphs

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: Graph
    :members:
.. autoclass:: Coord
    :members:
.. autoclass:: Polygon
    :members:
.. autofunction:: make_grid_graph
.. autofunction:: make_random_graph
.. autofunction:: make_tree_with_bridges
.. autofunction:: outgoing_edges
.. autoclass:: SubgraphResult
    :members:
.. autofunction:: extract_subgraph
```

### Routing

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: CH
    :members:
.. autoclass:: CHBuildConfig
    :members:
.. autofunction:: build_ch
.. autofunction:: build_ch_with_config
.. autoclass:: CHQuery
    :members:
.. autoclass:: RouteResult
    :members:
.. autoclass:: ShortcutIndex
    :members:
.. autoclass:: BlockedCHQuery
    :members:
.. autoclass:: DijkstraResult
    :members:
.. autofunction:: dijkstra
.. autofunction:: dijkstra_pair
.. autofunction:: reconstruct_path
.. autofunction:: removal_distances
.. autoclass:: LandmarkData
    :members:
.. autofunction:: precompute_landmarks
```

### Checking results

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: ValidationReport
    :members:
.. autofunction:: validate
.. autoclass:: FragilityValidationReport
    :members:
.. autofunction:: validate_fragility
.. autofunction:: validate_shortcut_interaction
```

### Simplification

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: SimplificationConfig
    :members:
.. autoclass:: SimplificationResult
    :members:
.. autofunction:: simplify_graph
.. autoclass:: DegradationReport
    :members:
.. autoclass:: StageReport
    :members:
.. autoclass:: EdgeGeometry
    :members:
.. autoclass:: ParallelWeightPolicy
    :members:
.. autofunction:: condense_parallel_edges
.. autofunction:: carry_node_weights
```

## Fragility

### Route and edge

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: EdgeFragility
    :members:
.. autoclass:: FragilityResult
    :members:
.. autofunction:: route_fragility
.. autofunction:: batch_fragility
.. autoclass:: EdgeFragilityConfig
    :members:
.. autoclass:: EdgeFragilityResult
    :members:
.. autofunction:: edge_fragility
.. autoclass:: EdgeBridgeInfo
    :members:
.. autofunction:: bridge_edge_info
.. autoclass:: ViaPathConfig
    :members:
.. autoclass:: AlternateRouteResult
    :members:
.. autofunction:: find_alternative_routes
.. autoclass:: FilterConfig
    :members:
.. autoclass:: FilteredFragilityResult
    :members:
.. autofunction:: filtered_route_fragility
.. autofunction:: hershberger_suri
.. autoclass:: BernsteinConfig
    :members:
.. autofunction:: bernstein_approx
```

### Location

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: LocationFragilityConfig
    :members:
.. autoclass:: IsolationWeights
    :members:
.. autoclass:: SelectionStrategy
    :members:
.. autoclass:: LocationKLevel
    :members:
.. autoclass:: LocationFragilityResult
    :members:
.. autofunction:: location_fragility
```

### County

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: CountyFragilityConfig
    :members:
.. autoclass:: CountyFragilityWeights
    :members:
.. autoclass:: CountyFragilityResult
    :members:
.. autofunction:: county_fragility_index
.. autoclass:: AnalysisContextConfig
    :members:
.. autoclass:: AnalysisContext
    :members:
.. autofunction:: build_analysis_context
.. autofunction:: county_fragility_with_context
```

### Robustness of county scores

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: EnsembleConfig
    :members:
.. autoclass:: UncertaintyResult
    :members:
.. autofunction:: ensemble_fragility
.. autoclass:: WeightSensitivityConfig
    :members:
.. autoclass:: WeightSensitivityResult
    :members:
.. autofunction:: weight_sensitivity
```

### Hazard scenarios

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: ScenarioConfig
    :members:
.. autoclass:: ScenarioResult
    :members:
.. autofunction:: scenario_fragility
.. autoclass:: HazardRule
    :members:
.. autofunction:: edges_in_polygon
.. autofunction:: hazard_edge_probabilities
```

### Random failures

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: StochasticFragilityConfig
    :members:
.. autoclass:: StochasticTarget
    :members:
.. autoclass:: StochasticFragilityResult
    :members:
.. autofunction:: stochastic_fragility
.. autoclass:: FailureSampler
    :members:
```

### Progressive removal

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: ProgressiveFragilityConfig
    :members:
.. autoclass:: RecomputeMode
    :members:
.. autoclass:: KLevelResult
    :members:
.. autoclass:: ProgressiveFragilityResult
    :members:
.. autofunction:: progressive_fragility
```

### Tiled

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: TileConfig
    :members:
.. autoclass:: TileResult
    :members:
.. autoclass:: TiledFragilityResult
    :members:
.. autofunction:: tiled_fragility_analysis
```

### Between regions

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: ReducedGraphConfig
    :members:
.. autoclass:: ReducedGraph
    :members:
.. autofunction:: build_reduced_geography_graph
.. autoclass:: InterRegionFragilityConfig
    :members:
.. autoclass:: InterRegionLevel
    :members:
.. autoclass:: InterRegionPairResult
    :members:
.. autoclass:: InterRegionFragilityResult
    :members:
.. autofunction:: inter_region_fragility
```

### Cascades (experimental)

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: CascadeFragilityConfig
    :members:
.. autoclass:: CascadeFragilityResult
    :members:
.. autoclass:: CascadeAlphaPoint
    :members:
.. autofunction:: cascade_fragility
.. autofunction:: cascade_vs_alpha
```

## Network measures

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: BridgeResult
    :members:
.. autoclass:: BridgeType
    :members:
.. autoclass:: BridgeClassification
    :members:
.. autofunction:: classify_bridges
.. autoclass:: EdgeCategoryLabels
    :members:
.. autofunction:: make_category_filter
.. autoclass:: BetweennessConfig
    :members:
.. autoclass:: BetweennessResult
    :members:
.. autofunction:: edge_betweenness
.. autoclass:: CapacityConfig
    :members:
.. autofunction:: estimate_capacity
.. autofunction:: capacity_weighted_importance
.. autofunction:: algebraic_connectivity
.. autoclass:: KirchhoffConfig
    :members:
.. autofunction:: kirchhoff_index
.. autofunction:: natural_connectivity
```

## Geography

### Regions and borders

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: RegionSpec
    :members:
.. autoclass:: GeoJSONLoadConfig
    :members:
.. autofunction:: load_regions_geojson
.. autoclass:: AssignmentConfig
    :members:
.. autoclass:: RegionAssignment
    :members:
.. autofunction:: assign_nodes_to_regions
.. autofunction:: boundary_nodes
.. autofunction:: save_region_assignment
.. autofunction:: load_region_assignment
.. autoclass:: RegionPair
    :members:
.. autoclass:: BorderEdgeSummary
    :members:
.. autoclass:: BorderEdgeResult
    :members:
.. autofunction:: summarize_border_edges
.. autoclass:: CoarseningConfig
    :members:
.. autoclass:: CoarseningResult
    :members:
.. autofunction:: coarsen_graph
```

### Snapping

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: Snapper
    :members:
.. autoclass:: SnapResult
    :members:
.. autoclass:: SnapQualityReport
    :members:
.. autofunction:: snap_quality
```

### Elevation and closure risk

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: ElevationData
    :members:
.. autofunction:: elevation_from_array
.. autofunction:: load_srtm_elevation
.. autofunction:: save_elevation
.. autofunction:: load_elevation
.. autoclass:: ClosureRiskTier
    :members:
.. autoclass:: ClosureRiskConfig
    :members:
.. autoclass:: ClosureRiskData
    :members:
.. autofunction:: classify_closure_risk
.. autofunction:: seasonal_weight_multipliers
```

### Edge confidence

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: EdgeConfidence
    :members:
.. autofunction:: estimate_osm_confidence
.. autofunction:: confidence_from_array
```

## Sampling

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: SamplingConfig
    :members:
.. autofunction:: stratified_sample
.. autoclass:: SamplingStrategy
    :members:
.. autoclass:: SamplerConfig
    :members:
.. autoclass:: EdgeSampler
    :members:
```

## Export

```{eval-rst}
.. currentmodule:: gravel

.. autofunction:: route_to_geojson
.. autofunction:: location_fragility_to_geojson
.. autofunction:: write_fragility_jsonl
```

## Datasets

### Catalog types

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: DatasetInfo
    :members:
.. autoclass:: DatasetKind
    :members:
.. autoclass:: Domain
    :members:
.. autoclass:: Geometry
    :members:
.. autoclass:: Temporal
    :members:
.. autoclass:: Coverage
    :members:
.. autoclass:: Access
    :members:
.. autoclass:: Feature
    :members:
.. autofunction:: dataset_catalog
```

### OpenStreetMap types

```{eval-rst}
.. currentmodule:: gravel

.. autoclass:: SpeedProfile
    :members:
.. autoclass:: OSMConfig
    :members:
.. autoclass:: EdgeMetadata
    :members:
```

### Browsing the catalog

```{eval-rst}
.. automodule:: gravel.datasets
    :members:
    :exclude-members: Access, Coverage, DatasetInfo, DatasetKind, Domain, Feature, Geometry, Temporal
```

### OpenStreetMap roads

```{eval-rst}
.. automodule:: gravel.datasets.osm
    :members:
```

### Census boundaries

```{eval-rst}
.. automodule:: gravel.datasets.tiger
    :members:
```

### FEMA flood zones

```{eval-rst}
.. automodule:: gravel.datasets.nfhl
    :members:
```

### USGS ShakeMap

```{eval-rst}
.. automodule:: gravel.datasets.shakemap
    :members:
```

### US Drought Monitor

```{eval-rst}
.. automodule:: gravel.datasets.usdm
    :members:
```

### FEMA National Risk Index

```{eval-rst}
.. automodule:: gravel.datasets.nri
    :members:
```

### GridSFM power grids

```{eval-rst}
.. automodule:: gravel.datasets.gridsfm
    :members:
```

### OPFData power grids

```{eval-rst}
.. automodule:: gravel.datasets.opfdata
    :members:
```

### CAIDA internet topology

```{eval-rst}
.. automodule:: gravel.datasets.caida
    :members:
```

### OpenFlights air routes

```{eval-rst}
.. automodule:: gravel.datasets.openflights
    :members:
```

### BTS T-100 seat capacity

```{eval-rst}
.. automodule:: gravel.datasets.t100
    :members:
```

### GTFS transit

```{eval-rst}
.. automodule:: gravel.datasets.gtfs
    :members:
```

### Chicago traffic

```{eval-rst}
.. automodule:: gravel.datasets.chicago_traffic
    :members:
```

## Threads

```{eval-rst}
.. currentmodule:: gravel

.. autofunction:: max_threads
.. autofunction:: set_max_threads
```

## NetworkX and GeoPandas

```{eval-rst}
.. automodule:: gravel.interop
    :members:
```

## Maps

```{eval-rst}
.. automodule:: gravel.viz
    :members:
```

## Access to services

```{eval-rst}
.. automodule:: gravel.services
    :members:
    :imported-members:
```

```{eval-rst}
.. automodule:: gravel.services.us
    :members:
```

## Traffic assignment (experimental)

```{eval-rst}
.. automodule:: gravel.flow
    :members:
```
