# Sample Results

Real output from running the Gravel fragility pipeline.

## `county_isolation_fragility.csv`

Isolation risk scores for all **3,221 US counties** (including Alaska, Hawaii, Puerto Rico), generated December 2026 with Gravel 3.2.0 and OpenStreetMap data from Geofabrik (downloaded December 24, 2026).

**How it was produced:**
```bash
python scripts/national_fragility.py --output-dir output/ --mc-runs 60 --jobs 5
```

**Runtime:** about 2.5 hours on a 10-core Apple M-series laptop (five counties at a time), plus the state downloads (12 GB).

**What changed from the April 2026 table:**
- **60 Monte Carlo runs per county instead of 15**, which halves the noise from which roads happened to be drawn.
- **Counties are measured from connected roads.** In April, 41 counties got a false 0 or a score based on ten or fewer
  reachable intersections, because the starting point sat on a piece of road joined to almost nothing (Onslow, NC and
  Riverside, CA among them). It now moves to the nearest well-connected road when that happens: 50 counties
  moved, with the distance in `center_moved_meters`.
- **Newer road data**, so small shifts everywhere are expected. Don't read a county's change since April as a
  change in its roads.

**How precise a score is:** repeating three counties with other random seeds moved their scores by about 0.01 to 0.05
(one standard deviation). Part of that comes from the 200 destinations sampled per county, which more runs don't
reduce. Treat counties that differ by less than that as tied; state averages are steadier.

## Schema

| Column | Description |
|--------|-------------|
| `fips` | 5-digit FIPS code (state + county) |
| `county_name` | County name (e.g., "Swain County") |
| `state_fips` | 2-digit state FIPS |
| `state_name` | Full state name |
| `isolation_risk` | Composite isolation score ∈ [0, 1]. Higher = more vulnerable. |
| `auc_normalized` | Area under the degradation curve, normalized by length |
| `baseline_isolation_risk` | Score with zero edges removed (~0) |
| `reachable_nodes` | Nodes reachable from county centroid within radius |
| `sp_edges_total` | Shortest-path edges identified |
| `sp_edges_removed` | Edges removed (k_max) — 10% of sp_edges_total |
| `subgraph_nodes` | Simplified subgraph node count after degree-2 contraction |
| `subgraph_edges` | Simplified subgraph edge count |
| `directional_coverage` | Fraction of 8 compass sectors still reachable at max removal |
| `directional_asymmetry` | HHI of per-sector fragility concentration |
| `graph_nodes` | Nodes in the extracted county PBF |
| `graph_edges` | Edges in the extracted county PBF |
| `radius_meters` | Search radius used (30km default, 80km for AK, 20km for PR) |
| `mc_runs` | Monte Carlo trials per county |
| `center_moved_meters` | How far the starting point moved from the county centroid to reach connected roads (0 = not moved). Not meaningful for Aleutians West, AK, whose centroid is distorted by the date line. |
| `notes` | Error notes if any (empty for successful runs) |

## Key findings

**Most vulnerable states (mean county risk):**
1. New Hampshire (0.642)
2. Rhode Island (0.607)
3. Connecticut (0.581)
4. Maine (0.570)
5. Alaska (0.548)

**Most resilient states (mean county risk):**
1. Kansas (0.145)
2. Nebraska (0.160)
3. Iowa (0.160)
4. South Dakota (0.167)
5. North Dakota (0.167)

The pattern is clear: Great Plains grid-states (flat, rectangular road networks with lots of redundancy) score lowest. Forested/mountain/coastal states with constrained geography score highest.

## Visualizations

The HTML visualizations are not committed to the repo (they're large and regeneratable). To produce them:

```bash
python scripts/visualize_results.py
```

This creates:
- `national_fragility_map.html` — interactive choropleth of all US counties
- `national_fragility_stats.html` — distribution + rankings
- `national_fragility_scatter.html` — graph size vs. risk

## Validation

- Swain County, NC (FIPS 37173): risk=0.655, matches the regression test target
- DC: risk=0.067, matches the low-risk urban-area expectation
- Los Angeles County: risk=0.577 (0.456 in April). Each run either cuts the starting point off entirely (0.70) or
  barely affects it, so 15 runs pinned the score down only to about ±0.06; 60 runs give about ±0.03. The change is
  within what chance can explain.

---

## `inter_county_fragility.csv`

Inter-county fragility for **8,551 adjacent county pairs** (including 1,084 cross-state pairs), generated December 2026 with the inter-region code in Gravel 3.2.0 and OpenStreetMap data from Geofabrik (downloaded December 24, 2026).

**How it was produced:**
```bash
python scripts/national_inter_county.py --mc-runs 10 --k-max 20
```

**Runtime:** about 7 hours on a 10-core Apple M4 laptop with 24 GB of memory, using fewer threads on the largest states so
they fit in memory.

**What changed from the April 2026 table:**
- **Roads stay closed until both directions reopen**, and travel to and from the border is measured separately in each
  direction. Partly closed borders therefore score as more fragile: pairs joined by a single two-way road went from 0.333 to
  0.667 in `auc_disconnection`. Fully closed results are measured the same way as before.
- **`restored_minutes` now matches `baseline_minutes` for every pair.** In April, 595 pairs didn't match.
- **Newer road data.** Don't read a pair's change since April as a change in its roads.

**How precise the travel times are:** each county is represented by its busiest intersection, estimated from 500 sampled
starting points. A different random sample can pick a different intersection. Repeating three states with other seeds
moved the typical pair's `baseline_minutes` by less than 1% in New Hampshire and Vermont and about 6% in West Virginia,
where one pair in ten moved by 40% or more. The number of pairs that can be cut off didn't change. Use the table to find
fragile borders, not to compare small differences in minutes. A `baseline_minutes` near zero means the two representative
intersections sit next to each other, which makes `auc_inflation` extreme.

### Schema

| Column | Description |
|--------|-------------|
| `source_fips`, `target_fips` | 5-digit FIPS codes |
| `baseline_minutes` | Intact-network travel time between county centrals |
| `shared_border_edges` | Inter-county roads crossing the boundary |
| `k_used` | Edges actually blocked (min of k_max=20 and shared) |
| `auc_inflation` | AUC of (mean_degraded / baseline − 1) across the curve |
| `auc_disconnection` | AUC of disconnection fraction. ∈ [0, 1]. Higher = more fragile. |
| `worst_case_minutes` | Mean travel time at maximum removal |
| `worst_case_disconnected_frac` | Fraction of MC trials fully disconnected at max removal |
| `restored_minutes` | Travel time with all edges restored (should equal baseline) |
| `states` | Concatenated state FIPS (e.g., "01+13" for AL+GA cross-state) |
| `is_cross_state` | Boolean — whether this pair crosses a state border |

### Key findings

**Most fragile connections (highest disconnection risk):**
- Anchorage and Kenai Peninsula, AK, and Yukon-Koyukuk and North Slope, AK (0.667, one two-way road each)
- Dorchester and Wicomico, MD (0.440, four border edges on the Eastern Shore)
- Kent and Cecil, MD (0.371) and Allegany and Washington, MD (0.282)
- Cook and Lake, MN (0.274)

**Most pairs hold together:** only 14 of 8,551 lost their connection in any trial with up to 20 border edges closed.
The rest get slower rather than cut off.

### Cross-state pair handling

1,084 of the 8,551 pairs (~13%) cross a state border. These are captured by the
adjacency-driven pipeline which merges the relevant state OSM PBFs with
`osmium merge` before running the analysis. Examples:

- 24 AL/GA pairs (Chattahoochee River border)
- 19 GA/SC pairs (Savannah River)
- 17 FL/GA pairs
- 10 FL/AL pairs (Perdido River, Gulf Coast)

## `emergency_department_check.csv`

72 hospitals from the USGS list, drawn at random within each kind of decision `us.emergency_departments` makes, with more from the
harder kinds. Each was looked up in December 2026 without seeing Gravel's decision. `has_emergency_department` is `yes`, `no` or `unclear`
for that address: a psychiatric or urgent care unit is a `no`. Many answers rest on search results rather than a full reading of the page in `source_url`. `gravel_decision` is from the released
rules, which were refined after the check. Results by decision are in `REFERENCE.md` §39.3.

## `usgs_facility_check.csv`

108 USGS facility records in western North Carolina and nearby, each compared with its current published address in December
2026: all 8 hospitals in the westernmost NC counties, and a random 25 each of ambulance services, fire stations, police
stations and schools. `result` is `right`, `wrong` (closed, or operating more than 300 m away) or `unsettled`. `off_by_m` is filled in only
for wrong locations whose current address could be placed on a map. Addresses were looked up without seeing the USGS ones. Results by type are
in `REFERENCE.md` §39.3.
