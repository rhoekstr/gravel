"""Which road matters most? Rank every road in a network by what happens when it closes.

Builds a small town from a list of junctions and roads, and scores every road in one call to
``gravel.edge_fragility``. There is no need to remove roads one at a time yourself.

Needs nothing downloaded::

    pip install gravel-fragility
    python examples/python/16_which_road_matters_most.py

For a real place, replace ``town()`` with ``gravel.datasets.osm.load("region.osm.pbf")``.

How to check the result. ``check()`` does this for every road:

- Close a road and measure again. Junctions stranded, and the detour, must match the ranking.
- A detour is never shorter than the road it replaces, so no ratio is below 1.
- A road is a "bridge" here if there is no way around it, whether or not it crosses water.

What this does not tell you:

- How many people use a road. Each junction counts the same. To count people who lose a hospital
  or any other service, see examples 11 and 12.
- How likely a road is to close.
"""

import gravel
import numpy as np

# from, to, minutes. The square 0-1-2-3 has a way around every road; 4, 5 and 6 hang off it.
ROADS = [(0, 1, 5), (1, 2, 5), (2, 3, 5), (3, 0, 15), (2, 4, 10), (4, 5, 5), (4, 6, 5)]


def town():
    """Every road runs both ways."""
    both = np.array(ROADS + [(b, a, t) for a, b, t in ROADS])
    return gravel.Graph.from_coo(int(both[:, :2].max()) + 1, both[:, 0].astype(np.uint32),
                                 both[:, 1].astype(np.uint32), both[:, 2].astype(float))


def rank_roads(graph):
    """``(from, to, minutes, junctions stranded, detour ratio)`` per road, most important first."""
    ch = gravel.build_ch(graph)
    scores = gravel.edge_fragility(ch, gravel.ShortcutIndex(ch), graph)
    # Scores follow the graph's own order, graph.to_coo(), not the order of your list.
    source, target, minutes = graph.to_coo()
    roads = [(int(a), int(b), float(t), int(n), float(r)) for a, b, t, n, r in zip(
        source, target, minutes, scores.stranded_count, scores.fragility_ratio, strict=True)
        if a < b]  # each road is there once per direction
    return sorted(roads, key=lambda road: (-road[3], -road[4]))


def check(graph, roads):
    """Close each road for real and measure again."""
    source, target, minutes = graph.to_coo()
    for a, b, time, stranded, ratio in roads:
        keep = ~(((source == a) & (target == b)) | ((source == b) & (target == a)))
        closed = gravel.Graph.from_coo(graph.node_count, source[keep], target[keep], minutes[keep])
        reach = np.asarray(gravel.dijkstra(closed, a).distances)
        lost = int((~np.isfinite(reach)).sum())
        assert min(lost, graph.node_count - lost) == stranded
        assert ratio >= 1 and (np.isinf(ratio) if stranded else np.isclose(ratio, reach[b] / time))


def main():
    graph = town()
    roads = rank_roads(graph)
    print("road   minutes   if it closes")
    for a, b, time, stranded, ratio in roads:
        if stranded:
            effect = f"{stranded} junction{'s' * (stranded > 1)} stranded"
        elif ratio > 1:
            effect = f"the way around takes {ratio:.0f} times as long"
        else:
            effect = "another way is just as quick"
        print(f"{a}-{b}    {time:5.0f}     {effect}")
    check(graph, roads)
    print("\nChecked: closing each road for real gives the same answer.")


if __name__ == "__main__":
    main()
