# Routing and Route Fragility Benchmarks

Generated: 2026-12-25

## Hardware & build

Apple M-series laptop, 10 cores. Gravel built **Release** (`-O3`) with OpenMP enabled
(Apple Clang + Homebrew `libomp`) and libosmium. Reproduce with:

```bash
cmake -B build-perf -DCMAKE_BUILD_TYPE=Release -DGRAVEL_BUILD_PYTHON=ON -DGRAVEL_USE_OSMIUM=ON
cmake --build build-perf -j --target _gravel
python scripts/benchmark_routing.py
```

Numbers will vary by CPU. This table is a documentation baseline; the machine-pinned
Google-Benchmark **regression gate** lives in `perf_baseline.json` (`gravel_perf`, refreshed
separately) and is not updated here.

## Summary

| Graph | Nodes | Edges | Load | CH build | CH dist (µs) | CH route (µs) | Matrix cell (µs) | Route frag (ms/edge) |
|-------|------:|------:|-----:|---------:|-------------:|--------------:|-----------------:|---------------------:|
| swain_county.osm.pbf | 200,418 | 398,707 | 0.29s | 0.66s | 3.3 | 69.4 | 0.5 | 9.9 |
| buncombe_county.osm.pbf | 592,880 | 1,189,606 | 0.91s | 3.60s | 8.2 | 113.7 | 1.1 | 22.5 |

## Parallel scaling (Swain Co., this machine)

Distance matrix (120×120) and `route_fragility` (single 105-edge path), best-of-3, by thread count:

| Threads | Matrix cell (µs) | speedup | route_fragility (s) | speedup |
|--------:|-----------------:|--------:|--------------------:|--------:|
| 1  | 1.66 | 1.0× | 16.98 | 1.0× |
| 2  | 0.87 | 1.9× | 8.74 | 1.9× |
| 4  | 0.47 | 3.6× | 4.34 | 3.9× |
| 10 | 0.31 | 5.3× | 3.29 | 5.2× |

The time per path varies widely with where it runs, so compare the speedups, not the seconds.
Both parallel kernels scale ~5× on 10 cores (memory-bandwidth-bound past ~4 threads).

## Detail

**CH distance query**: single `q.distance(s, t)` call; no path unpacking.

**CH route query**: `q.route(s, t)` with path unpacking. Cost scales with path length.

**Distance matrix**: `q.distance_matrix(sources, targets)` — parallelized via OpenMP.

**Route fragility**: `route_fragility(ch, idx, g, s, t)` — computes a replacement-path distance
for every edge on the shortest path via `BlockedCHQuery`, parallelized across path edges. Cost ≈
(path length) × (per-edge blocked query).

Per-edge blocked query cost (10 threads):

- **swain_county.osm.pbf**: 9928.1 µs/edge (path avg 130 edges → 1294.0 ms/route)
- **buncombe_county.osm.pbf**: 22531.9 µs/edge (path avg 139 edges → 3139.4 ms/route)

**Location fragility** (`location_fragility`, 60 Monte Carlo runs, 50-mile radius, centroid center, default
sampling): Swain 0.13 s, Buncombe 1.5 s. Sensitive to the settings (sample count, radius).
