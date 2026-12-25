"""Flood-weighted road-fragility dashboard for a city (Asheville, NC by default).

  real road geometry  ->  FEMA flood zones (gravel.datasets.nfhl.fetch)
  ->  per-edge closure probability (nfhl.edge_probabilities)
  ->  a stochastic, worst-exposure-first removal order (viz.failure_sequence_from_probabilities)
  ->  a self-contained dashboard: map + "% of trips severed" chart (viz.dashboard_html)

Requires the ``[viz]`` extra (geopandas/shapely/pyproj) and network access to FEMA. Needs
an OSM roads file for the city; grab one from Overpass, e.g.::

    curl -X POST https://overpass-api.de/api/interpreter --data-urlencode \\
      'data=[out:xml][timeout:170];(way["highway"~"^(motorway|trunk|primary|secondary|tertiary|unclassified|residential|living_street)(_link)?$"](35.55,-82.60,35.64,-82.52);>;);out body;' \\
      -o asheville.osm

or cut one from a state extract with ``osmium extract --bbox``. Then::

    python examples/python/08_asheville_flood_dashboard.py asheville.osm asheville_flood.html

``--severe`` closes more flooded roads than the library's default rates, and ``--debris P`` adds a chance P of closure on every road outside the flood zones (storm debris). Both
are assumptions of the scenario, not measured rates. Road bridges over a flood zone stay open;
``--flood-bridges`` closes them like any other road there. FEMA's server drops connections now and then;
``--zones FILE`` reads flood zones saved earlier instead of downloading them.
"""

import argparse

import gravel
import numpy as np
from gravel import viz
from gravel.datasets import nfhl, osm

# A worse storm than nfhl.EVENT_CLOSURE assumes. Illustrative, like the defaults.
SEVERE = {**nfhl.EVENT_CLOSURE, "A": 0.95, "AE": 0.95, nfhl.FIVE_HUNDRED_YEAR: 0.70}


def road_ids(graph) -> np.ndarray:
    """One id per road: the two directions of a road share it, parallel roads do not."""
    import pandas as pd

    source, target, weight = graph.to_coo()
    edges = pd.DataFrame({
        "a": np.minimum(source, target), "b": np.maximum(source, target),
        "seconds": np.round(weight, 3), "forward": source < target,
    })
    # Pair equally long directions first, then whatever is left between the same two junctions.
    road = pd.Series(-1, index=edges.index)
    for keys in (["a", "b", "seconds"], ["a", "b"]):
        left = edges[road < 0]
        nth = left.groupby([*keys, "forward"]).cumcount()
        groups = left.assign(nth=nth).groupby([*keys, "nth"])
        paired = groups["forward"].transform("nunique") == 2
        road[left.index[paired]] = groups.ngroup()[paired] + road.max() + 1
    single = road < 0
    road[single] = np.arange(single.sum()) + road.max() + 1
    return np.unique(road, return_inverse=True)[1]


def main() -> None:
    ap = argparse.ArgumentParser(description="Flood-weighted road-fragility dashboard")
    ap.add_argument("roads", nargs="?", default="asheville.osm")
    ap.add_argument("out", nargs="?", default="asheville_flood_dashboard.html")
    ap.add_argument("--zones", help="flood zones saved earlier (any file geopandas reads)")
    ap.add_argument("--severe", action="store_true",
                    help="assume a worse storm: 95%% of 100-year and 70%% of 500-year areas close")
    ap.add_argument("--debris", type=float, default=0.0,
                    help="closure probability for roads outside the flood zones (default 0)")
    ap.add_argument("--flood-bridges", action="store_true",
                    help="close bridges over a flood zone like any other road in it")
    ap.add_argument("--stages", type=int, default=50, help="animation steps (default 50)")
    ap.add_argument("--seed", type=int, default=1, help="random seed (default 1)")
    ap.add_argument("--limit", type=int, help="close at most this many roads")
    ap.add_argument("--title", default="Asheville — flood-weighted road fragility (FEMA NFHL)")
    args = ap.parse_args()

    if not gravel.HAS_OSM:
        raise SystemExit("this example needs an OSM-enabled build (gravel.HAS_OSM is False)")

    # 1. Roads -> simplified graph keeping real road geometry, and which parts of it are bridges.
    g, tags = osm.load_with_metadata(args.roads)
    cfg = gravel.SimplificationConfig()
    cfg.elevated_edges = osm.elevated_edges(tags)
    cfg.emit_geometry = True
    cfg.estimate_degradation = False
    sres = gravel.simplify_graph(g, None, None, cfg)
    sg = sres.graph
    print(f"roads: {g.node_count} -> {sg.node_count} nodes, {sg.edge_count} edges")

    # 2. FEMA flood zones for the graph's bounding box.
    if args.zones:
        import geopandas as gpd

        flood = gpd.read_file(args.zones)
    else:
        coords = sg.node_coordinates()  # (N, 2) [lat, lon]
        flood, _ = nfhl.fetch((float(coords[:, 1].min()), float(coords[:, 0].min()),
                               float(coords[:, 1].max()), float(coords[:, 0].max())))
    flood["FLD_ZONE"] = nfhl.zone_codes(flood)  # name 500-year areas, so the map colors them
    flood = flood[flood["FLD_ZONE"].isin(nfhl.EVENT_CLOSURE)]  # leave out minimal-hazard areas
    print(f"FEMA NFHL zones: {len(flood)}  ({flood['FLD_ZONE'].value_counts().to_dict()})")

    # 3. Closure probability (from the full-detail polygons), then a stochastic removal order with
    #    the most exposed roads first. A flooded road closes both ways, so the draw is per road.
    rates = SEVERE if args.severe else nfhl.EVENT_CLOSURE
    shape = sres.edge_geometry
    in_zone = nfhl.edge_probabilities(sg, flood, zone_probabilities=rates, geometry=shape,
                                      elevated=None if args.flood_bridges else shape.elevated)
    probs = np.where(in_zone > 0, in_zone, args.debris)
    in_zone = in_zone > 0
    road = road_ids(sg)
    road_probs = np.zeros(road.max() + 1)
    np.maximum.at(road_probs, road, probs)
    road_in_zone = np.zeros(len(road_probs), dtype=bool)
    np.logical_or.at(road_in_zone, road, in_zone)
    road_round = viz.failure_sequence_from_probabilities(
        road_probs, seed=args.seed, limit=args.limit, stages=args.stages
    )
    failure_round = road_round[road]
    closed = ~np.isnan(road_round)
    print(f"roads closed: {(closed & road_in_zone).sum()} of {road_in_zone.sum()} in flood zones, "
          f"{(closed & ~road_in_zone).sum()} of {(~road_in_zone).sum()} elsewhere")
    severed = viz.connectivity_curve(sg, failure_round)
    print(f"trips severed: {severed[0]:.1%} before the storm, {severed[-1]:.1%} at the end")

    # 4. Dashboard: map (real geometry + FEMA risk layer) + "% of trips severed" chart. Raw zone
    #    outlines are extremely detailed; draw a simplified copy (~20 m) so the file stays small.
    flood_map = flood.copy()
    flood_map["geometry"] = flood.geometry.simplify(0.0002, preserve_topology=True)
    viz.dashboard_html(
        sg, failure_round, args.out,
        edge_geometry=shape,
        hazard=flood_map, hazard_zone_field="FLD_ZONE",
        title=args.title,
    )
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
