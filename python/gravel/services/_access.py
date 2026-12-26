"""Who can still reach a service when roads close or slow down, and how much longer it takes."""

from __future__ import annotations

import warnings
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from .._gravel import FailureSampler, max_threads
from ._facilities import Facilities, _distance_m, _pandas
from ._network import RoadClosures, RoadSnapper, ServiceNetwork
from ._population import Population

if TYPE_CHECKING:  # pragma: no cover - typing only
    import pandas as pd

    from .._gravel import Graph

#: Services that travel to people. Everything else is somewhere people travel to.
COMES_TO_PEOPLE = frozenset({"ambulance", "fire_station", "police"})

_FAR_M = 500  # people attached to a road farther away than this are mentioned in the notes


@dataclass(frozen=True, repr=False)
class AccessResult:
    """What :func:`access` found. Start with :meth:`summary`."""

    #: The facilities and people that went in, with their sources.
    facilities: Facilities
    origins: Population
    #: Roads that failed in each run were drawn from this seed; ``runs`` is how many.
    seed: int
    runs: int
    #: The limits asked for, in minutes.
    time_limits: tuple[float, ...]
    #: ``"to"`` if people travel to the service, ``"from"`` if it travels to them.
    direction: dict[str, str]
    #: Minutes from each place, by service: with every road open, and in each run (runs × places).
    #: Infinite where the service cannot be reached.
    minutes_before: dict[str, np.ndarray]
    minutes_after: dict[str, np.ndarray]
    #: Anything that could make the numbers misleading.
    notes: tuple[str, ...]
    _nearest_before: dict[str, np.ndarray]
    _nearest_after: dict[str, np.ndarray]
    _origin_snap_m: np.ndarray
    _facility_snap_m: np.ndarray

    # --- tables -------------------------------------------------------------

    def to_frame(self) -> pd.DataFrame:
        """One row per place and service.

        ``status`` is ``counted``, ``already unreachable`` (no route even with every road open) or
        ``off the map`` (too far from any road). ``cut_off`` is the share of runs in which the
        service could not be reached; ``minutes_after`` and ``minutes_added`` are averages over the
        other runs. ``switched`` is the share of runs in which a different facility was nearest.
        ``within_30_before`` and ``within_30_after`` (one pair per time limit) are shares too.
        """
        pd = _pandas()
        table = self.facilities.table
        ids, names = table["id"].to_numpy(object), table["name"].to_numpy(object)
        frames = []
        for service in self.direction:
            before, after = self.minutes_before[service], self.minutes_after[service]
            nearest = self._nearest_before[service]
            reached = np.isfinite(after)
            hits = reached.sum(axis=0)
            total = np.where(reached, after, 0.0).sum(axis=0)
            mean = np.divide(total, hits, out=np.full(len(hits), np.nan), where=hits > 0)
            counted = np.isfinite(before)
            status = np.where(counted, "counted", np.where(
                np.isfinite(self._origin_snap_m), "already unreachable", "off the map"))
            switched = reached & (self._nearest_after[service] != nearest)
            columns = {
                "id": self.origins.table["id"], "service": service,
                "lat": self.origins.table["lat"], "lon": self.origins.table["lon"],
                "population": self.origins.table["population"], "status": status,
                "snap_m": self._origin_snap_m,
                "facility_id": np.where(counted, ids[nearest], None),
                "facility": np.where(counted, names[nearest], None),
                "minutes_before": np.where(counted, before, np.nan),
                "cut_off": np.where(counted, 1 - reached.mean(axis=0), np.nan),
                "minutes_after": np.where(counted, mean, np.nan),
                "minutes_added": np.where(counted, mean, np.nan) - np.where(counted, before, 0.0),
                "switched": np.where(counted, switched.mean(axis=0), np.nan),
            }
            for limit in self.time_limits:
                name = f"within_{limit:g}"
                columns[f"{name}_before"] = np.where(counted, before <= limit, np.nan)
                columns[f"{name}_after"] = np.where(
                    counted, (after <= limit).mean(axis=0), np.nan)
            frames.append(pd.DataFrame(columns))
        return pd.concat(frames, ignore_index=True)

    def runs_frame(self) -> pd.DataFrame:
        """One row per run and service, in people.

        ``people`` had access with every road open; every other count is out of them. The
        ``added_`` columns are minutes, over the people not cut off. ``time_ratio`` is their total
        travel time as a multiple of what it was.
        """
        pd = _pandas()
        weight = self.origins.table["population"].to_numpy(float)
        rows = []
        for service in self.direction:
            before = self.minutes_before[service]
            counted = np.isfinite(before)
            people, start = weight[counted], before[counted]
            home = self._nearest_before[service][counted]
            for run in range(self.runs):
                after = self.minutes_after[service][run, counted]
                still = np.isfinite(after)
                added = after[still] - start[still]
                base = float(people[still] @ start[still])
                row = {
                    "service": service, "run": run, "people": people.sum(),
                    "cut_off": people[~still].sum(),
                    "added_median": _weighted_quantile(added, people[still], 0.5),
                    "added_p90": _weighted_quantile(added, people[still], 0.9),
                    "added_max": added[people[still] > 0].max(initial=0.0) if still.any()
                    else np.nan,
                    "time_ratio": float(people[still] @ after[still]) / base if base > 0
                    else np.nan,
                    "switched": people[
                        still & (self._nearest_after[service][run, counted] != home)].sum(),
                }
                for limit in self.time_limits:
                    row[f"within_{limit:g}_before"] = people[start <= limit].sum()
                    row[f"within_{limit:g}_after"] = people[after <= limit].sum()
                rows.append(row)
        return pd.DataFrame(rows)

    def facility_frame(self) -> pd.DataFrame:
        """One row per facility: how many people it is nearest to, before and on average after.

        ``snap_m`` is its distance to the road it was attached to, missing if no road was near
        enough to use it.
        """
        table = self.facilities.table
        weight = self.origins.table["population"].to_numpy(float)
        before, after = np.zeros(len(table)), np.zeros(len(table))
        for service in self.direction:
            near = self._nearest_before[service]
            before += np.bincount(near[near >= 0], weight[near >= 0], len(table))
            near = self._nearest_after[service]
            people = np.broadcast_to(weight, near.shape)
            after += np.bincount(near[near >= 0], people[near >= 0], len(table)) / self.runs
        return table.assign(snap_m=self._facility_snap_m, people_before=before, people_after=after)

    # --- words --------------------------------------------------------------

    def summary(self) -> str:
        """The headline numbers for each service, then the sources and their ages."""
        runs = self.runs_frame()
        weight = self.origins.table["population"].to_numpy(float)
        off_map = weight[~np.isfinite(self._origin_snap_m)].sum()
        lines = []
        if self.runs > 1:
            lines.append(f"Averages over {self.runs} random runs; ranges cover the middle 80%.")
        for service, r in runs.groupby("service", sort=False):
            people = r["people"].iloc[0]
            way = ("traveling to the nearest listed one" if self.direction[service] == "to"
                   else "reached from the nearest listed one")
            lines.append(f"{service}: {people:,.0f} people, {way}")
            if people > 0:
                lines.append(f"  cut off: {self._count(r['cut_off'], people)}")
                if r["added_median"].notna().any():
                    lines.append(
                        f"  everyone else: {r['added_median'].mean():.1f} minutes longer at the "
                        f"median, {r['added_p90'].mean():.1f} at the 90th percentile, "
                        f"{r['added_max'].max():.0f} at worst; "
                        f"{r['time_ratio'].mean():.2f} times the total travel time"
                    )
                for limit in self.time_limits:
                    was, now = r[f"within_{limit:g}_before"], r[f"within_{limit:g}_after"]
                    lines.append(
                        f"  within {limit:g} minutes: {was.iloc[0] / people:.1%} before, "
                        f"{now.mean() / people:.1%} after"
                    )
                lines.append(f"  nearest one changed: {self._count(r['switched'], people)}")
            stuck = weight[np.isfinite(self._origin_snap_m)
                           & ~np.isfinite(self.minutes_before[service])].sum()
            if stuck:
                lines.append(f"  not counted: {stuck:,.0f} with no route even before, often because "
                             "their road leaves the map")
        if off_map:
            lines.append(f"Not counted: {off_map:,.0f} people too far from any road on the map.")
        lines.extend(f"Note: {note}" for note in self.notes)
        lines.append("Travel times use the speeds in the road map, not measured traffic.")
        return "\n".join([
            *lines, "", "Facilities:", self.facilities.summary(), "", "People:",
            self.origins.summary(),
        ])

    @staticmethod
    def _count(values, people) -> str:
        text = f"{values.mean():,.0f} ({values.mean() / people:.1%})"
        if len(values) > 1:
            low, high = np.quantile(values, [0.1, 0.9])
            text += f", from {low:,.0f} to {high:,.0f}"
        return text

    def __repr__(self) -> str:
        return (f"<AccessResult: {', '.join(self.direction)}; {len(self.origins):,} places, "
                f"{self.runs} run{'s' if self.runs != 1 else ''}>")


def access(
    graph: Graph,
    facilities: Facilities,
    origins: Population,
    *,
    closed=None,
    edge_probabilities=None,
    slowdown=None,
    closed_facilities: Iterable[str] = (),
    runs: int = 100,
    seed: int = 42,
    time_limits: Iterable[float] = (15, 30, 60),
    direction: str | Mapping[str, str] | None = None,
    max_snap_m: float = 2000.0,
    max_facility_snap_m: float = 500.0,
    pair_directions: bool = True,
) -> AccessResult:
    """Compare access to services with every road open, and after roads close or slow down.

    Each type of service in ``facilities`` is analyzed on its own: the nearest hospital and the
    nearest fire station are separate questions.

    ``graph`` needs node coordinates and travel times in seconds, which is what
    ``gravel.datasets.osm.load`` gives. Use the full road map, not a simplified one, and make both
    the map and the facility list larger than the area you are studying.

    What goes wrong is any mix of the following. Arrays have one value per directed edge, in
    ``graph.to_coo()`` order.

    - ``closed``: True where a road is closed in every run.
    - ``edge_probabilities``: the chance that each edge closes, drawn afresh in each of ``runs``
      runs. One random number is drawn per road, from junction to junction, so pieces of a road at
      equal risk close together however many pieces the map draws it in. The two directions of a
      road close together unless ``pair_directions`` is off. The same ``seed`` gives each road the
      same numbers whatever the probabilities, so scenarios can be compared run by run.
    - ``slowdown``: how many times longer each road takes, 1 or more. Roads that slow stay open.
    - ``closed_facilities``: ids of facilities that stop operating.

    ``time_limits`` are in minutes. ``direction`` is ``"to"`` when people travel to the service and
    ``"from"`` when it travels to them, for all services or as ``{service: direction}``. By default
    ambulances, fire stations and police travel to people, and people travel to everything else.

    A place is attached to the nearest road and depends on it: if it closes, the place is cut off.
    People may be up to ``max_snap_m`` meters from a road, because the center of a rural block group
    often is, and facilities up to ``max_facility_snap_m``. The distance to the road is not added to
    the travel time.

    Warns if a facility that could not be placed on the map is closer to some people than the one
    they were matched with, a sign that the map is too small.
    """
    edges = graph.edge_count
    closed = _edge_array(closed, edges, "closed", bool)
    chance = _edge_array(edge_probabilities, edges, "edge_probabilities", float)
    slowdown = _edge_array(slowdown, edges, "slowdown", float)
    if slowdown is not None and not (np.isfinite(slowdown).all() and (slowdown >= 1).all()):
        raise ValueError("slowdown must be 1 or more everywhere; use closed for closed roads")
    if int(seed) < 0:
        raise ValueError("seed must not be negative")
    limits = tuple(sorted({float(v) for v in time_limits}))
    if any(not v > 0 for v in limits):
        raise ValueError("time_limits must be above zero")
    if int(runs) < 1:
        raise ValueError("runs must be at least 1")
    if not len(facilities):
        raise ValueError("the facility list is empty")
    if not len(origins):
        raise ValueError("the population list is empty")
    if not graph.has_coordinates:
        raise ValueError("the graph has no node coordinates, so places cannot be put on it")
    services = facilities.services
    ways = _directions(direction, services)

    table, people = facilities.table, origins.table
    shut = np.zeros(len(table), bool)
    shut[[facilities._row(i) for i in closed_facilities]] = True

    # One attachment list: facilities first, then people.
    snapper = RoadSnapper(graph)
    spots = (snapper.attach(table["lat"], table["lon"], max_facility_snap_m)
             + snapper.attach(people["lat"], people["lon"], max_snap_m))
    placed = spots.ok
    kinds = table["service"].to_numpy(object)
    groups = [np.flatnonzero((kinds == s) & placed[:len(table)]) for s in services]
    for service, group in zip(services, groups, strict=True):
        if not group.size:
            raise ValueError(
                f"no {service} is within {max_facility_snap_m:g} m of a road on this map; "
                "check that the map and the facility list cover the same area"
            )
    here = np.flatnonzero(placed[len(table):])
    if not here.size:
        raise ValueError(f"nobody in the population list is within {max_snap_m:g} m of a road "
                         "on this map")

    random = chance is not None and bool(((chance > 0) & (chance < 1)).any())
    runs = int(runs) if random else 1
    twins = np.asarray(FailureSampler(graph, np.zeros(edges), pair_directions=True).twins)
    closures = None if chance is None else RoadClosures(graph, twins, chance, pair_directions)
    network = ServiceNetwork(
        graph, twins, spots, groups, [ways[s] == "from" for s in services])
    wanted = len(table) + here

    def one_run(run: int):
        failed = closed
        if closures is not None:
            failed = closures.draw(int(seed), run)
            if closed is not None:
                failed = failed | closed
        return network.search(wanted, failed, slowdown, shut)

    time, near = network.search(wanted)
    before = np.full((len(services), len(people)), np.inf)
    near_before = np.full((len(services), len(people)), -1, np.int64)
    before[:, here], near_before[:, here] = time / 60, near
    after = np.full((len(services), runs, len(people)), np.inf)
    near_after = np.full((len(services), runs, len(people)), -1, np.int64)
    with ThreadPoolExecutor(max(1, min(max_threads(), runs))) as pool:
        for run, (time, near) in enumerate(pool.map(one_run, range(runs))):
            after[:, run, here], near_after[:, run, here] = time / 60, near

    notes = _map_edge_notes(graph, table, people, services, groups, near_before)
    far = people["population"].to_numpy(float)[spots.distance_m[len(table):] > _FAR_M].sum()
    if far:
        notes.append((
            f"{far:,.0f} people are placed more than {_FAR_M} m from a road, and that distance is "
            "not in their travel time.", False))
    for note, serious in notes:
        if serious:
            warnings.warn(note, stacklevel=2)
    return AccessResult(
        facilities=facilities, origins=origins, seed=int(seed), runs=runs, time_limits=limits,
        direction=ways,
        minutes_before=dict(zip(services, before, strict=True)),
        minutes_after=dict(zip(services, after, strict=True)),
        notes=tuple(note for note, _ in notes),
        _nearest_before=dict(zip(services, near_before, strict=True)),
        _nearest_after=dict(zip(services, near_after, strict=True)),
        _origin_snap_m=spots.distance_m[len(table):],
        _facility_snap_m=spots.distance_m[:len(table)],
    )


def _edge_array(values, edges: int, name: str, kind):
    if values is None:
        return None
    array = np.asarray(values)
    if array.shape != (edges,):
        raise ValueError(
            f"{name} must have one value per directed edge ({edges:,}), got shape {array.shape}")
    if kind is bool:
        if array.dtype != bool:
            raise ValueError(f"{name} must be True/False per edge, got {array.dtype}")
        return array
    array = array.astype(float)
    if np.isnan(array).any():
        raise ValueError(f"{name} contains NaN")
    if name == "edge_probabilities" and not ((array >= 0) & (array <= 1)).all():
        raise ValueError("edge_probabilities must be between 0 and 1")
    return array


def _directions(direction, services) -> dict[str, str]:
    ways = {s: "from" if s in COMES_TO_PEOPLE else "to" for s in services}
    if isinstance(direction, str):
        ways = dict.fromkeys(services, direction)
    elif direction is not None:
        unknown = sorted(set(direction) - set(services))
        if unknown:
            raise ValueError(f"direction names {', '.join(unknown)}, which is not in the list")
        ways.update(direction)
    for way in ways.values():
        if way not in ("to", "from"):
            raise ValueError(f'direction must be "to" or "from", got {way!r}')
    return ways


def _map_edge_notes(graph, table, people, services, groups, nearest):
    """Signs that the map or the facility list stops too close to the people in it."""
    notes = []
    lat, lon = people["lat"].to_numpy(), people["lon"].to_numpy()
    weight = people["population"].to_numpy(float)
    f_lat, f_lon = table["lat"].to_numpy(), table["lon"].to_numpy()
    kinds = table["service"].to_numpy(object)
    south, west = np.asarray(graph.node_coordinates()).min(axis=0)
    north, east = np.asarray(graph.node_coordinates()).max(axis=0)
    to_edge = np.minimum.reduce([
        _distance_m(lat, lon, south, lon), _distance_m(lat, lon, north, lon),
        _distance_m(lat, lon, lat, west), _distance_m(lat, lon, lat, east),
    ])
    inside = (lat >= south) & (lat <= north) & (lon >= west) & (lon <= east)
    for service, group, near in zip(services, groups, nearest, strict=True):
        found = near >= 0
        gap = np.full(len(people), np.inf)
        gap[found] = _distance_m(lat[found], lon[found], f_lat[near[found]], f_lon[near[found]])
        missing = np.setdiff1d(np.flatnonzero(kinds == service), group)
        if missing.size:
            closer = np.zeros(len(people), bool)
            for i in missing:
                closer |= _distance_m(lat, lon, f_lat[i], f_lon[i]) < gap
            affected = weight[closer & found].sum()
            if affected:
                notes.append((
                    f"{affected:,.0f} people live closer to a listed {service} that is not on this "
                    "road map than to the one they were matched with. Use a larger map.", True))
        beyond = ((f_lat < south) | (f_lat > north) | (f_lon < west) | (f_lon > east))
        if not (beyond & (kinds == service)).any():
            unsure = weight[found & inside & (to_edge < gap)].sum()
            if unsure:
                notes.append((
                    f"{unsure:,.0f} people live closer to the edge of the map than to their nearest "
                    f"{service}, and the list has none beyond it, so a closer one could be missing.",
                    False))
    return notes


def _weighted_quantile(values, weight, q: float) -> float:
    """The smallest value that at least a share ``q`` of the weight is at or below."""
    use = weight > 0
    values, weight = values[use], weight[use]
    if not values.size:
        return float("nan")
    order = np.argsort(values, kind="stable")
    total = np.cumsum(weight[order])
    return float(values[order][np.searchsorted(total, q * total[-1])])
