"""Which road matters most to people who need a service."""

from __future__ import annotations

import warnings
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from .._gravel import FailureSampler, Graph
from ._access import _attach, _check_contents, _check_types, _directions, _map_notes
from ._facilities import Facilities, _pandas
from ._network import ServiceNetwork, road_arrays, road_ids
from ._population import Population

if TYPE_CHECKING:  # pragma: no cover - typing only
    import pandas as pd

_SAME = 1e-6  # minutes; a detour shorter than this is rounding


@dataclass(frozen=True, repr=False, eq=False)
class RoadRanking:
    """What :func:`rank_roads` found. Start with :meth:`summary`."""

    #: The facilities and people that went in, with their sources.
    facilities: Facilities
    origins: Population
    #: ``"to"`` if people travel to the service, ``"from"`` if it travels to them.
    direction: dict[str, str]
    #: How many people can reach each service with every road open.
    people: dict[str, float]
    #: How many roads were compared. Those not in the table change nothing for anyone.
    roads: int
    #: Anything that could make the numbers misleading.
    notes: tuple[str, ...]
    _table: pd.DataFrame
    _road: np.ndarray

    def to_frame(self) -> pd.DataFrame:
        """One row per service and road that affects anyone, most important first.

        ``cut_off`` is how many people lose the service if the road closes, ``places_cut_off`` how
        many places they live in, and ``delayed`` how many others take longer. ``minutes_added`` is the average delay for those people, and
        ``person_minutes`` the total. ``source`` and ``target`` are the ends of the road, or of its
        most central piece if you ranked ``whole_roads``; ``lat`` and ``lon`` are halfway between them.
        ``edge`` is its place in ``graph.to_coo()``, for looking up a name in the map's tags.
        """
        return self._table.copy()

    def closed(self, road: int) -> np.ndarray:
        """The edges that close with this ``road`` number, ready for ``access(closed=...)``."""
        mask = self._road == road
        if not mask.any():
            raise ValueError(f"no road is numbered {road!r}; use the road column of to_frame()")
        return mask

    def summary(self, most: int = 5) -> str:
        """The ``most`` important roads of each kind for each service, then the sources and ages."""
        lines = [f"Closed one at a time: {self.roads:,} roads."]
        for service, people in self.people.items():
            rows = self._table[self._table["service"] == service]
            lines.append(f"{service}: {len(rows):,} of them affect the {people:,.0f} people who "
                         "can reach one")
            cuts = rows[rows["cut_off"] > 0]
            slows = rows[rows["delayed"] > 0].sort_values(
                "person_minutes", ascending=False, kind="stable")
            if len(cuts):
                lines.append(f"  cut people off: {len(cuts):,}")
            for r in cuts.head(most).itertuples():
                lines.append(
                    f"    {self._where(r)}: {r.cut_off:,.0f} people ({r.cut_off / people:.1%}) in "
                    f"{r.places_cut_off:,} place{'s' * (r.places_cut_off != 1)}")
            if len(slows):
                lines.append(f"  make trips longer: {len(slows):,}")
            for r in slows.head(most).itertuples():
                lines.append(f"    {self._where(r)}: {r.delayed:,.0f} people take "
                             f"{r.minutes_added:,.1f} minutes longer")
        lines.extend(f"Note: {note}" for note in self.notes)
        lines.append("Travel times use the speeds in the road map, not measured traffic.")
        return "\n".join([
            *lines, "", "Facilities:", self.facilities.summary(), "", "People:",
            self.origins.summary(),
        ])

    @staticmethod
    def _where(row) -> str:
        return f"{row.source}-{row.target} (near {row.lat:.4f}, {row.lon:.4f})"

    def __repr__(self) -> str:
        return (f"<RoadRanking: {', '.join(self.direction)}; {self._table['road'].nunique():,} of "
                f"{self.roads:,} roads matter>")


def rank_roads(
    graph: Graph,
    facilities: Facilities,
    origins: Population,
    *,
    whole_roads: bool = False,
    direction: str | Mapping[str, str] | None = None,
    max_snap_m: float = 2000.0,
    max_facility_snap_m: float = 500.0,
) -> RoadRanking:
    """Close every road, one at a time, and rank them by the people who lose access to a service.

    Roads that cut people off come first, by how many. The rest follow by the total time they add.
    Each type of service gets its own ranking. ``gravel.edge_fragility`` ranks roads by the network
    alone, without people or services.

    Every other road stays open at its normal speed, so this does not say which slowed or closed road
    to clear first. For that, call :func:`access` once per road with that road cleared, and compare.
    The access guide has an example.

    A road is each link between two points of the graph, in both directions, which suits a network
    you listed yourself. A map such as OpenStreetMap draws one road as many short links, so use
    ``whole_roads=True`` there: everything from one junction to the next closes together and has one
    row.

    **On a map with US Census data, look at the time added too.** The Census puts about 1,000
    people or more at one point, so roads that cut people off are often just the small street that
    point falls on: ``places_cut_off`` is then 1. Roads that many places share usually have a way
    around, and ``person_minutes`` shows those.

    Memory grows with the number of places times the roads each depends on. A map of 2.5 million
    points and 20,000 places needs little more than the map itself.

    The other arguments are those of :func:`access`, and each row matches what ``access`` gives with
    that road closed: ``access(..., closed=ranking.closed(road))``.
    """
    pd = _pandas()
    _check_types(graph, facilities, origins)
    max_snap_m, max_facility_snap_m = float(max_snap_m), float(max_facility_snap_m)
    _check_contents(graph, facilities, origins)
    services = facilities.services
    ways = _directions(direction, services)
    table, people = facilities.table, origins.table
    spots, groups, here = _attach(
        graph, table, people, services, max_facility_snap_m, max_snap_m)

    edges = np.arange(graph.edge_count)
    twins = np.asarray(
        FailureSampler(graph, np.zeros(len(edges)), pair_directions=True).twins, np.int64)
    if whole_roads:
        road = road_ids(graph, twins)
    else:
        road = np.unique(np.where(twins >= 0, np.minimum(twins, edges), edges),
                         return_inverse=True)[1].reshape(-1)
    network = ServiceNetwork(graph, twins, spots, groups, [ways[s] == "from" for s in services])
    wanted = len(table) + here
    time, near = network.search(wanted)
    nearest = np.full((len(services), len(people)), -1, np.int64)
    nearest[:, here] = near
    weight = people["population"].to_numpy(float)[here]

    where = _middles(graph, road)
    frames, reached = [], {}
    for service, before, changes in zip(
            services, time / 60, network.removals(road, wanted), strict=True):
        reached[service] = float(weight[np.isfinite(before)].sum())
        number, place, after = changes
        after = after / 60
        lost = ~np.isfinite(after)
        added = np.where(lost, 0.0, after - before[place])
        late = added > _SAME
        size = int(road.max(initial=-1)) + 1
        cut_off = np.bincount(number, weight[place] * lost, size)
        places = np.bincount(number, lost & (weight[place] > 0), size).astype(np.int64)
        delayed = np.bincount(number, weight[place] * late, size)
        total = np.bincount(number, weight[place] * added * late, size)
        rows = np.flatnonzero((cut_off > 0) | (delayed > 0))
        rows = rows[np.lexsort((rows, -total[rows], -cut_off[rows]))]
        average = np.divide(total[rows], delayed[rows], out=np.zeros(len(rows)),
                            where=delayed[rows] > 0)
        frames.append(where.loc[rows].assign(
            service=service, road=rows, cut_off=cut_off[rows], places_cut_off=places[rows], delayed=delayed[rows],
            minutes_added=average, person_minutes=total[rows]))

    notes = _map_notes(graph, table, people, services, groups, nearest, spots, max_facility_snap_m)
    for note, serious in notes:
        if serious:
            warnings.warn(note, stacklevel=2)
    columns = ["service", "road", "source", "target", "cut_off", "places_cut_off", "delayed", "minutes_added",
               "person_minutes", "lat", "lon", "edge"]
    return RoadRanking(
        facilities=facilities, origins=origins, direction=ways, people=reached,
        roads=len(where), notes=tuple(note for note, _ in notes),
        _table=pd.concat(frames, ignore_index=True)[columns], _road=road,
    )


def _middles(graph, road):
    """For each road, the piece nearest its center: its ends, where it is, and its edge."""
    source, target, _ = road_arrays(graph)
    at = np.asarray(graph.node_coordinates(), float)
    half = (at[source] + at[target]) / 2
    size = np.bincount(road)
    center = np.column_stack([np.bincount(road, half[:, i]) / size for i in (0, 1)])[road]
    far = ((half - center) ** 2).sum(axis=1)
    order = np.lexsort((np.arange(len(road)), far, road))
    pick = order[np.r_[True, road[order][1:] != road[order][:-1]]]
    return _pandas().DataFrame({"source": source[pick], "target": target[pick],
                                "lat": half[pick, 0], "lon": half[pick, 1], "edge": pick})
