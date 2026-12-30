"""Put facilities and people on the road graph, and search it repeatedly as roads fail."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .._gravel import Coord, Graph, Snapper, dijkstra, removal_distances

_SMALL_FRAGMENT = 100  # nodes; pieces of map smaller than this are drawing gaps, not places
_AT_NODE = 1e-6        # a place this close to the end of a road (as a share of it) is at the junction


def road_arrays(graph):
    """``(source, target, weight)`` per edge, in CSR order."""
    source, target, weight = graph.to_coo()
    return (np.asarray(source, np.int64), np.asarray(target, np.int64),
            np.asarray(weight, float))


def _csr(n, source, target, weight):
    offsets = np.concatenate([[0], np.cumsum(np.bincount(source, minlength=n))])
    return Graph(offsets.astype(np.uint32), target.astype(np.uint32), weight)


def _components(n, source, target):
    """Label each node with the smallest node id it is connected to, ignoring direction."""
    label = np.arange(n)
    while True:
        a, b = label[source], label[target]
        apart = a != b
        if not apart.any():
            return label
        np.minimum.at(label, np.maximum(a, b)[apart], np.minimum(a, b)[apart])
        while True:
            jumped = label[label]
            if np.array_equal(jumped, label):
                break
            label = jumped


def usable_edges(graph) -> np.ndarray:
    """Edges a place may be attached to: those you can both arrive at and leave.

    Leaves out map fragments, such as an unconnected parking lot, and one-way stubs, so a hospital
    is not lost because the nearest line on the map leads nowhere. Islands with a road network of
    their own are kept.
    """
    source, target, weight = road_arrays(graph)
    n = graph.node_count
    label = _components(n, source, target)
    sizes = np.bincount(label, minlength=n)
    keep = np.zeros(n, bool)
    order = np.argsort(target, kind="stable")
    backward = _csr(n, target[order], source[order], weight[order])
    rng = np.random.default_rng(0)
    for piece in np.flatnonzero(sizes >= min(_SMALL_FRAGMENT, sizes.max())):
        nodes = np.flatnonzero(label == piece)
        core = np.empty(0, np.int64)
        for start in rng.choice(nodes, min(4, nodes.size), replace=False):
            there = np.isfinite(dijkstra(graph, int(start)).distances)
            back = np.isfinite(dijkstra(backward, int(start)).distances)
            found = np.flatnonzero(np.asarray(there) & np.asarray(back))
            core = max(core, found, key=len)
            if core.size > nodes.size / 2:
                break
        # A network with no such core (all one-way) is used as it is.
        keep[core if core.size > nodes.size / 2 else nodes] = True
    return keep[source] & keep[target]


def road_ids(graph, twins, pair_directions: bool = True) -> np.ndarray:
    """Number the road each edge belongs to.

    A map draws one road as many short edges. A road here is everything between two junctions: a
    run of edges through nodes where only two pieces meet. Its two directions share a number unless
    ``pair_directions`` is off. Parallel roads between the same junctions stay separate.
    """
    source, target, _ = road_arrays(graph)
    n, edges = graph.node_count, np.arange(len(source))
    one = edges[(twins < 0) | (twins > edges)]  # each piece of road once, whichever way it runs
    pieces = np.bincount(source[one], minlength=n) + np.bincount(target[one], minlength=n)

    # Where only two pieces meet, an edge arriving continues as the one that does not turn back.
    joint = pieces == 2
    first = np.searchsorted(source, target)  # edges are sorted by the node they leave
    arriving = edges[joint[target]]
    a, b = [], []
    for step in (0, 1):  # at most two edges leave such a node
        onward = first[arriving] + step
        ok = onward < len(source)
        came, onward = arriving[ok], onward[ok]
        ok = (source[onward] == target[came]) & (onward != twins[came]) & (onward != came)
        a.append(came[ok])
        b.append(onward[ok])
    if pair_directions:
        both = edges[twins > edges]
        a.append(both)
        b.append(twins[both])
    label = _components(len(source), np.concatenate(a), np.concatenate(b))
    return (np.cumsum(label == edges) - 1)[label]


class RoadClosures:
    """Draws which edges close in each run, one random number per road.

    With ``pair_directions``, both directions of a road take the larger of their two probabilities,
    as :func:`gravel.stochastic_fragility` does.

    Each edge closes when its road's number falls below the edge's own probability. So an edge
    closes as often as its probability says, pieces of one road at equal risk close together, and
    drawing a road in more pieces does not make it likelier to close. For a given ``seed`` and run
    a road's number does not depend on the probabilities, so two scenarios can be compared like for
    like: raising a probability only ever closes more.
    """

    def __init__(self, graph, twins, probabilities, pair_directions: bool = True):
        road = road_ids(graph, twins, pair_directions)
        if pair_directions:
            back = np.where(twins >= 0, twins, np.arange(len(twins)))
            probabilities = np.maximum(probabilities, probabilities[back])
        self._edges = np.flatnonzero(probabilities > 0)
        self._road, self._chance = road[self._edges], probabilities[self._edges]
        self._roads = int(road.max(initial=-1)) + 1
        self._total = len(road)

    def draw(self, seed: int, run: int) -> np.ndarray:
        """True for each edge that closes."""
        luck = np.random.default_rng([seed, run]).random(self._roads)
        closed = np.zeros(self._total, bool)
        closed[self._edges] = luck[self._road] < self._chance
        return closed


@dataclass(frozen=True)
class Attached:
    """Where each place meets the network."""

    edge: np.ndarray      # edge it is on, or -1 if too far from any road
    along: np.ndarray     # how far along that edge, 0 to 1
    distance_m: np.ndarray  # from the place to the road; NaN if not attached

    @property
    def ok(self) -> np.ndarray:
        return self.edge >= 0

    def __add__(self, other: Attached) -> Attached:
        return Attached(np.r_[self.edge, other.edge], np.r_[self.along, other.along],
                        np.r_[self.distance_m, other.distance_m])


class RoadSnapper:
    """Finds the nearest usable road to each place."""

    def __init__(self, graph):
        source, target, weight = road_arrays(graph)
        self._ids = np.flatnonzero(usable_edges(graph))
        self._source, self._target = source[self._ids], target[self._ids]
        self._weight = weight[self._ids]
        coords = np.asarray(graph.node_coordinates(), float)
        self._roads = Graph.from_coo(
            graph.node_count, self._source.astype(np.uint32), self._target.astype(np.uint32),
            self._weight, coords,
        )
        self._snapper = Snapper(self._roads)
        self._start = np.searchsorted(self._source, np.arange(graph.node_count + 1))

    def attach(self, lat, lon, max_distance_m: float) -> Attached:
        found = self._snapper.snap_batch(
            [Coord(float(a), float(b)) for a, b in zip(lat, lon, strict=True)], max_distance_m
        )
        edge = np.full(len(found), -1, np.int64)
        along, distance = np.zeros(len(found)), np.full(len(found), np.nan)
        for i, hit in enumerate(found):
            if not hit.valid():
                continue
            span = slice(*self._start[[hit.edge_source, hit.edge_source + 1]])
            same = (self._target[span] == hit.edge_target) & (self._weight[span] == hit.edge_weight)
            edge[i] = self._ids[span.start + int(np.flatnonzero(same)[0])]
            along[i], distance[i] = hit.t, hit.snap_distance_m
        return Attached(edge, along, distance)


class ServiceNetwork:
    """The road graph with places inserted along its roads, ready for repeated searches.

    A place partway along a road splits that road in two, in both directions, and the pieces close
    and slow down with it. So a place on a flooded road is cut off, and two places on the same road
    can reach each other directly.
    """

    def __init__(self, graph, twins, places: Attached, groups: list[np.ndarray],
                 outward: list[bool]):
        """``groups`` holds, for each search, the indices into ``places`` it starts from.

        ``outward`` says for each search whether travel is away from those places (a fire engine)
        or toward them (a trip to hospital).
        """
        source, target, self._weight = road_arrays(graph)
        n, m = graph.node_count, len(source)
        self.node = np.full(len(places.edge), -1, np.int64)

        # Describe each place by one direction of its road, so both directions split at one point.
        on = np.flatnonzero(places.ok)
        edge, along = places.edge[on], places.along[on].copy()
        twin = twins[edge]
        flip = (twin >= 0) & (twin < edge)
        along[flip] = 1 - along[flip]
        road = np.where(flip, twin, edge)
        at_start, at_end = along <= _AT_NODE, along >= 1 - _AT_NODE
        self.node[on[at_start]] = source[road[at_start]]
        self.node[on[at_end]] = target[road[at_end]]

        inside = ~(at_start | at_end)
        cuts, which = np.unique(
            np.column_stack([road[inside], along[inside]]), axis=0, return_inverse=True
        )
        self.node[on[inside]] = n + which.reshape(-1)
        cut_road, cut_at = cuts[:, 0].astype(np.int64), cuts[:, 1]
        cut_node = n + np.arange(len(cuts))
        first = np.r_[True, cut_road[1:] != cut_road[:-1]] if len(cuts) else np.empty(0, bool)
        last = np.r_[first[1:], True] if len(cuts) else first

        # Pieces from the start of the road to each cut, plus one from the last cut to the end.
        begin = np.where(first, source[cut_road], cut_node - 1)
        begin_at = np.where(first, 0.0, np.r_[0.0, cut_at[:-1]][:len(cuts)])
        a = np.r_[begin, cut_node[last]]
        b = np.r_[cut_node, target[cut_road[last]]]
        share = np.r_[cut_at - begin_at, 1 - cut_at[last]]
        parent = np.r_[cut_road, cut_road[last]]
        back = twins[parent] >= 0  # the same pieces, driven the other way
        self._parent = np.r_[parent, twins[parent][back]]
        self._share = np.r_[share, share[back]]
        self._replaced = np.r_[cut_road[last], twins[cut_road[last]]]
        self._replaced = self._replaced[self._replaced >= 0]

        # One extra start node per search, joined to its places at no cost.
        self._groups, self._outward = groups, outward
        self._nodes = n + len(cuts) + len(groups)
        self._roots = n + len(cuts) + np.arange(len(groups))
        self._m = m
        road_from = np.r_[source, a, b[back]]
        road_to = np.r_[target, b, a[back]]
        # The roads at each start, to tell when someone attached at the same point is cut off.
        self._starts = np.unique(self.node[np.concatenate(groups)])
        place_of = np.full(self._nodes, -1, np.int64)
        place_of[self._starts] = np.arange(len(self._starts))
        ends = np.r_[place_of[road_from], place_of[road_to]]
        self._start_road = np.flatnonzero(ends >= 0) % len(road_from)
        self._start_of_road = ends[ends >= 0]
        self._layouts = {}
        for way in set(outward):
            mine = [k for k, o in enumerate(outward) if o == way]
            start = np.concatenate([np.full(len(groups[k]), self._roots[k]) for k in mine])
            end = np.concatenate([self.node[groups[k]] for k in mine])
            s = np.r_[road_from if way else road_to, start]
            t = np.r_[road_to if way else road_from, end]
            order = np.argsort(s, kind="stable")
            offsets = np.concatenate([[0], np.cumsum(np.bincount(s, minlength=self._nodes))])
            self._layouts[way] = (
                offsets.astype(np.uint32), t[order].astype(np.uint32), order, mine
            )

    def search(self, wanted: np.ndarray, closed=None, slowdown=None, shut=None):
        """Travel time from every ``wanted`` place to the nearest start of each search.

        ``closed`` and ``slowdown`` are per edge of the original graph; ``shut`` flags places that
        are not operating. Returns ``(time, nearest)``, each searches × wanted: time is infinite
        and nearest is -1 where nothing can be reached.
        """
        weight = self._weight if slowdown is None else self._weight * slowdown
        pieces = self._share * weight[self._parent]
        weight = weight.copy()
        if closed is not None:
            weight[closed] = np.inf
            pieces[closed[self._parent]] = np.inf
        weight[self._replaced] = np.inf

        times = np.concatenate([weight, pieces])
        open_start = np.zeros(self._nodes, bool)
        open_start[self._starts[self._start_of_road[np.isfinite(times[self._start_road])]]] = True
        stranded = self._starts[~open_start[self._starts]]

        at = self.node[wanted]
        time = np.full((len(self._groups), len(wanted)), np.inf)
        nearest = np.full((len(self._groups), len(wanted)), -1, np.int64)
        for offsets, targets, order, mine in self._layouts.values():
            joins = [
                np.zeros(len(self._groups[k])) if shut is None
                else np.where(shut[self._groups[k]], np.inf, 0.0)
                for k in mine
            ]
            graph = Graph(offsets, targets, np.concatenate([times, *joins])[order])
            for k, join in zip(mine, joins, strict=True):
                found = dijkstra(graph, int(self._roots[k]))
                time[k] = np.asarray(found.distances)[at]
                nearest[k] = self._trace(np.asarray(found.predecessors), k, at, join)
        # Sharing a point with a facility is no help if every road there is closed.
        cut_off = np.isin(at, stranded)
        time[:, cut_off], nearest[:, cut_off] = np.inf, -1
        return time, nearest

    def removals(self, road: np.ndarray, wanted: np.ndarray):
        """What closing each road on its own does, for each search.

        ``road`` numbers the road that each edge of the original graph belongs to. Yields
        ``(road, position in wanted, time)`` arrays per search, with an entry wherever the shortest
        path used the road: the new time, infinite if cut off. Everything else is unchanged. Gives
        the same times as :meth:`search` with that road closed.
        """
        weight = self._weight.copy()
        weight[self._replaced] = np.inf
        times = np.concatenate([weight, self._share * self._weight[self._parent]])
        roads = np.concatenate([road, road[self._parent]])

        # A place at the same point as a facility uses no road, but if a single road serves that
        # point, closing it cuts the place off.
        live = np.isfinite(times[self._start_road])
        serving, start = roads[self._start_road][live], self._start_of_road[live]
        least = np.full(len(self._starts), np.iinfo(np.int64).max)
        most = np.full(len(self._starts), -1)
        np.minimum.at(least, start, serving)
        np.maximum.at(most, start, serving)
        only = np.full(self._nodes, -1, np.int64)
        only[self._starts] = np.where(least == most, most, -1)

        at = self.node[wanted]
        for k, group in enumerate(self._groups):
            offsets, targets, order, mine = self._layouts[self._outward[k]]
            joins = sum(len(self._groups[j]) for j in mine)
            graph = Graph(offsets, targets, np.concatenate([times, np.zeros(joins)])[order])
            numbers = np.concatenate([roads, np.full(joins, -1)])[order]
            closed, place, time = removal_distances(graph, int(self._roots[k]), numbers, at)
            alone = np.flatnonzero(np.isin(at, self.node[group]) & (only[at] >= 0))
            yield (np.r_[closed.astype(np.int64), only[at[alone]]],
                   np.r_[place.astype(np.int64), alone],
                   np.r_[time, np.full(len(alone), np.inf)])

    def _trace(self, before, k, at, join):
        """Which place each search result came from, by following the paths back to the start."""
        jump = before.astype(np.int64)
        here = np.arange(self._nodes)
        root = self._roots[k]
        ends = (jump == root) | (jump >= self._nodes)  # next to the start, or not reached
        jump = np.where(ends, here, jump)
        jump[root] = root
        hit = jump[at]
        while not ends[hit].all():
            jump = jump[jump]
            hit = jump[at]
        open_places = self._groups[k][np.isfinite(join)]
        owner = np.full(self._nodes, -1, np.int64)
        owner[self.node[open_places][::-1]] = open_places[::-1]  # the first listed wins a tie
        return np.where(before[hit] == root, owner[hit], -1)
