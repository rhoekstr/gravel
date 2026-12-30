"""Which road matters most? Rank every road in a network by what happens when it closes.

It depends on what you count, so this ranks a small town two ways, each in one call:

- **By junctions.** ``gravel.edge_fragility`` looks at the network alone: how many junctions a
  closure separates from the rest, and how long the way around is.
- **By people.** ``services.rank_roads`` looks at a service: how many people can no longer reach a
  hospital, and how much longer everyone else takes.

There is no need to remove roads one at a time yourself. Needs nothing downloaded::

    pip install "gravel-fragility[datasets]"
    python examples/python/16_which_road_matters_most.py

For a real place, use ``gravel.datasets.osm.load("region.osm.pbf")`` as the graph, lists of your own
or from ``gravel.services.us``, and ``rank_roads(..., whole_roads=True)``, because a map draws one
road in many pieces.

How to check the result. ``check()`` does this for every road:

- Close a road and measure again. Junctions, detours and people must match the rankings.
- A detour is never shorter than the road it replaces, so no ratio is below 1.
- A road is a "bridge" here if there is no way around it, whether or not it crosses water.

What this does not tell you:

- How likely a road is to close.
- What happens when several close together. See examples 11 and 12.
"""

import gravel
import numpy as np
from gravel import services

# from, to, minutes. The square 0-1-2-3 has a way around every road; 4, 5 and 6 hang off it.
ROADS = [(0, 1, 5), (1, 2, 5), (2, 3, 5), (3, 0, 15), (2, 4, 10), (4, 5, 5), (4, 6, 5)]
JUNCTIONS = [(35.02, -83.04), (35.02, -83.02), (35.00, -83.02), (35.00, -83.04),  # lat, lon
             (35.00, -82.98), (35.02, -82.98), (34.98, -82.98)]
PEOPLE = {0: 100, 1: 100, 2: 200, 3: 100, 4: 50, 6: 600}  # who lives at each junction
HOSPITAL = 5


def town():
    """Every road runs both ways. Travel times are in seconds."""
    both = np.array(ROADS + [(b, a, t) for a, b, t in ROADS])
    return gravel.Graph.from_coo(len(JUNCTIONS), both[:, 0].astype(np.uint32),
                                 both[:, 1].astype(np.uint32), both[:, 2] * 60.0,
                                 np.array(JUNCTIONS))


def places():
    """The hospital, and the people."""
    def at(junction, **more):
        lat, lon = JUNCTIONS[junction]
        return {"id": str(junction), "lat": lat, "lon": lon, **more}

    hospital = services.Facilities.from_records(
        [at(HOSPITAL)], service="hospital", source="Made up", date="2026-12-01")
    people = services.Population.from_records(
        [at(j, population=n) for j, n in PEOPLE.items()], source="Made up", date="2026-12-01")
    return hospital, people


def by_junctions(graph):
    """``(from, to, minutes, junctions stranded, detour ratio)`` per road, most important first."""
    ch = gravel.build_ch(graph)
    scores = gravel.edge_fragility(ch, gravel.ShortcutIndex(ch), graph)
    # Scores follow the graph's own order, graph.to_coo(), not the order of your list.
    source, target, seconds = graph.to_coo()
    roads = [(int(a), int(b), float(t) / 60, int(n), float(r)) for a, b, t, n, r in zip(
        source, target, seconds, scores.stranded_count, scores.fragility_ratio, strict=True)
        if a < b]  # each road is there once per direction
    return sorted(roads, key=lambda road: (-road[3], -road[4]))


def by_people(graph):
    """One row per road that anyone depends on, most important first."""
    return services.rank_roads(graph, *places()).to_frame()


def check(graph, roads, table):
    """Close each road for real and measure again."""
    source, target, seconds = graph.to_coo()
    ranked = {frozenset((row.source, row.target)): row for row in table.itertuples()}
    for a, b, minutes, stranded, ratio in roads:
        keep = ~(((source == a) & (target == b)) | ((source == b) & (target == a)))
        closed = gravel.Graph.from_coo(graph.node_count, source[keep], target[keep], seconds[keep])
        reach = np.asarray(gravel.dijkstra(closed, a).distances) / 60
        lost = int((~np.isfinite(reach)).sum())
        assert min(lost, graph.node_count - lost) == stranded  # the smaller side of the split
        assert ratio >= 1 and (np.isinf(ratio) if stranded
                               else np.isclose(ratio, reach[b] / minutes))

        run = services.access(graph, *places(), closed=[(a, b)]).runs_frame().iloc[0]
        row = ranked.get(frozenset((a, b)))
        assert run["cut_off"] == (row.cut_off if row else 0)


def main():
    graph = town()
    roads, table = by_junctions(graph), by_people(graph)
    print("By junctions\nroad   minutes   if it closes")
    for a, b, minutes, stranded, ratio in roads:
        if stranded:
            effect = f"{stranded} junction{'s' * (stranded > 1)} stranded"
        elif ratio > 1:
            effect = f"the way around takes {ratio:.0f} times as long"
        else:
            effect = "another way is just as quick"
        print(f"{a}-{b}    {minutes:5.0f}     {effect}")

    print("\nBy people who need the hospital\nroad   if it closes")
    for row in table.itertuples():
        a, b = sorted((row.source, row.target))
        effect = (f"{row.cut_off:,.0f} people cut off" if row.cut_off else
                  f"{row.delayed:,.0f} people take {row.minutes_added:.0f} minutes longer")
        print(f"{a}-{b}    {effect}")
    check(graph, roads, table)
    print("\nChecked: closing each road for real gives the same answers.")


if __name__ == "__main__":
    main()
