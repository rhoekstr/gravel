"""Who can still reach a service when roads close or slow down, and how much longer it takes."""

from __future__ import annotations

import warnings
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from .._gravel import FailureSampler, Graph, max_threads
from ._facilities import Facilities, _distance_m, _pandas
from ._network import RoadClosures, RoadSnapper, ServiceNetwork
from ._population import Population

if TYPE_CHECKING:  # pragma: no cover - typing only
    import pandas as pd

#: Services that travel to people. Everything else is somewhere people travel to.
COMES_TO_PEOPLE = frozenset({"ambulance", "fire_station", "police"})

_FAR_M = 500  # places attached to a road farther away than this are mentioned in the notes
_SPEED_KMH = (5, 250)  # a map whose typical road is outside this is probably not in seconds
_MAX_RESULT_BYTES = 32e9
_PAIRS = "{}: name each road by the numbers of its two ends, such as (10, 12)"


@dataclass(frozen=True, repr=False, eq=False)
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
    #: What was changed, in words: how many road links, and which facilities. A link joins two
    #: points of the graph directly, and its two directions count once.
    scenario: tuple[str, ...]
    _nearest_before: dict[str, np.ndarray]
    _nearest_after: dict[str, np.ndarray]
    _origin_snap_m: np.ndarray
    _facility_snap_m: np.ndarray

    # --- tables -------------------------------------------------------------

    def to_frame(self) -> pd.DataFrame:
        """One row per place and service.

        ``status`` is ``counted``, ``already unreachable`` (no route even with every road open) or
        ``off the map`` (too far from any road, not counting scraps of map that join nothing).
        ``cut_off`` is the share of runs in which the service could not be reached;
        ``minutes_after`` and ``minutes_added`` are averages over the other runs. ``switched`` is
        the share of runs in which a different facility was nearest.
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

        ``people`` had access with every road open; every other count is out of them, so anyone who
        had no route to begin with is in none of these columns. ``to_frame()`` lists them. The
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
        lines = list(self.scenario)
        if self.runs > 1:
            lines.append(f"Averages over {self.runs} random runs; ranges cover the middle 80%.")
        for service, r in runs.groupby("service", sort=False):
            people = r["people"].iloc[0]
            way = ("traveling to the nearest listed one" if self.direction[service] == "to"
                   else "reached from the nearest listed one")
            lines.append(f"{service}: {people:,.0f} people, {way}")
            if people > 0:
                lines.append(f"  cut off: {self._count(r['cut_off'], people)}")
                some = r["cut_off"] > 0
                if some.any() and not some.all():
                    lines.append(f"  anyone cut off: in {_share(some.mean())} of runs, and then "
                                 f"{r['cut_off'][some].mean():,.0f} people on average")
                if r["added_median"].notna().any():
                    ratio = r["time_ratio"].mean()  # missing if every trip left starts at the door
                    lines.append(
                        f"  everyone else: {r['added_median'].mean():.1f} minutes longer at the "
                        f"median, {r['added_p90'].mean():.1f} at the 90th percentile, "
                        f"{r['added_max'].max():.0f} at worst"
                        + (f"; {ratio:.2f} times the total travel time" if ratio == ratio else "")
                    )
                for limit in self.time_limits:
                    was, now = r[f"within_{limit:g}_before"], r[f"within_{limit:g}_after"]
                    lines.append(
                        f"  within {limit:g} minutes: {was.iloc[0] / people:.1%} before, "
                        f"{now.mean() / people:.1%} after; farther or cut off: "
                        f"{people - was.iloc[0]:,.0f} people before, {people - now.mean():,.0f} after"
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
    closed_facilities: str | Iterable[str] = (),
    runs: int = 100,
    seed: int = 42,
    time_limits: float | Iterable[float] = (15, 30, 60),
    direction: str | Mapping[str, str] | None = None,
    max_snap_m: float = 2000.0,
    max_facility_snap_m: float = 500.0,
    pair_directions: bool = True,
    whole_roads: bool | None = None,
) -> AccessResult:
    """Compare access to services with every road open, and after roads close or slow down.

    Each type of service in ``facilities`` is analyzed on its own: the nearest hospital and the
    nearest fire station are separate questions.

    ``graph`` needs node coordinates and travel times in seconds, which is what
    ``gravel.datasets.osm.load`` gives. Use the full road map, not a simplified one, and make both
    the map and the facility list larger than the area you are studying.

    What goes wrong is any mix of the following. Name roads by the junctions at their ends, or give
    an array with one value per directed edge.

    - ``closed``: roads closed in every run, as ``[(10, 12), (3, 4)]`` or True/False per edge.
    - ``edge_probabilities``: the chance that each edge closes, as ``{(10, 12): 0.5}`` or per edge,
      drawn afresh in each of ``runs`` runs. Roads named by their ends each close on their own. In an
      array, everything from one junction to the next is one road, because a map draws a road in many
      pieces: pieces at equal risk close together. ``whole_roads`` set to True or False chooses
      either way for both. The two directions of a road close together, at the larger of their two
      probabilities, unless ``pair_directions`` is off. The same ``seed`` gives each road the same
      numbers whatever the probabilities, so scenarios can be compared run by run. Compare like with
      like: named roads with named roads, and arrays with arrays.
    - ``slowdown``: how many times longer each road takes, 1 or more, as ``{(10, 12): 3}`` or per
      edge. Roads that slow stay open.
    - ``closed_facilities``: ids of facilities that stop operating.

    A pair covers both directions, unless ``pair_directions`` is off, and every road that joins
    those two points directly. Arrays follow ``graph.to_coo()``, which is the graph's own order, not
    the order in which you listed the roads for ``Graph.from_coo``.

    ``time_limits`` are in minutes, and exactly at the limit counts as within it. ``direction`` is
    ``"to"`` when people travel to the service and ``"from"`` when it travels to them, for all
    services or as ``{service: direction}``. By default ambulances, fire stations and police travel
    to people, and people travel to everything else.

    A place is attached to the nearest road and depends on it: if it closes, the place is cut off.
    A place exactly at a junction is cut off only if every road there closes. People at the same
    point as a facility are already there, so they are cut off from it only if it stops operating.
    People may be up to ``max_snap_m`` meters from a road, because the center of a rural block group
    often is, and facilities up to ``max_facility_snap_m``. The distance to the road is not added to
    the travel time.

    Facilities that could not be placed on the map are counted in the result's ``notes``. Warns if
    one of them is closer to some people than the facility they were matched with, and if the
    graph's weights do not look like seconds.
    """
    _check_types(graph, facilities, origins)
    max_snap_m, max_facility_snap_m = float(max_snap_m), float(max_facility_snap_m)
    if isinstance(closed_facilities, str):
        closed_facilities = [closed_facilities]
    if isinstance(time_limits, str):
        raise ValueError(f"time_limits must be numbers of minutes, got {time_limits!r}")
    if np.ndim(time_limits) == 0 and not isinstance(time_limits, Iterable):
        time_limits = [time_limits]
    edges = graph.edge_count
    if whole_roads is None:
        whole_roads = not isinstance(edge_probabilities, Mapping)
    closed = _edge_array(closed, graph, "closed", False, pair_directions)
    chance = _edge_array(edge_probabilities, graph, "edge_probabilities", 0.0, pair_directions)
    slowdown = _edge_array(slowdown, graph, "slowdown", 1.0, pair_directions)
    if slowdown is not None and not (np.isfinite(slowdown).all() and (slowdown >= 1).all()):
        raise ValueError("slowdown must be 1 or more everywhere; use closed for closed roads")
    if int(seed) < 0:
        raise ValueError("seed must not be negative")
    limits = tuple(sorted({float(v) for v in time_limits}))
    if any(not 0 < v < np.inf for v in limits):
        raise ValueError("time_limits must be above zero and finite")
    if int(runs) < 1:
        raise ValueError("runs must be at least 1")
    _check_contents(graph, facilities, origins)
    services = facilities.services
    ways = _directions(direction, services)

    table, people = facilities.table, origins.table
    shut = np.zeros(len(table), bool)
    shut[[facilities._row(i) for i in closed_facilities]] = True

    spots, groups, here = _attach(
        graph, table, people, services, max_facility_snap_m, max_snap_m)

    random = chance is not None and bool(((chance > 0) & (chance < 1)).any())
    runs = int(runs) if random else 1
    size = 2 * 8 * len(services) * runs * len(people)
    if size > _MAX_RESULT_BYTES:
        raise ValueError(f"{runs:,} runs for {len(people):,} places and {len(services)} services "
                         f"would need {size / 1e9:,.0f} GB; use fewer runs")
    # What happens to each road tells apart two that share both ends and take equally long.
    fate = np.zeros(edges) if chance is None else chance
    twins = np.asarray(FailureSampler(
        graph, fate if closed is None else np.where(closed, 1.0, fate), pair_directions=True).twins)
    closures = None if chance is None else RoadClosures(
        graph, twins, chance, pair_directions, bool(whole_roads))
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
    workers = max(1, min(max_threads(), runs))
    with ThreadPoolExecutor(workers) as pool:
        for first in range(0, runs, 4 * workers):  # in batches, so few results wait in memory
            batch = range(first, min(first + 4 * workers, runs))
            for run, (time, near) in zip(batch, pool.map(one_run, batch), strict=True):
                after[:, run, here], near_after[:, run, here] = time / 60, near

    scenario, notes = _scenario(closed, chance, slowdown, twins, table, shut, spots.ok,
                                closures.at_risk if random and whole_roads else None)
    notes += _map_notes(
        graph, table, people, services, groups, near_before, spots, max_facility_snap_m)
    for note, serious in notes:
        if serious:
            warnings.warn(note, stacklevel=2)
    return AccessResult(
        facilities=facilities, origins=origins, seed=int(seed), runs=runs, time_limits=limits,
        direction=ways,
        minutes_before=dict(zip(services, before, strict=True)),
        minutes_after=dict(zip(services, after, strict=True)),
        notes=tuple(note for note, _ in notes), scenario=tuple(scenario),
        _nearest_before=dict(zip(services, near_before, strict=True)),
        _nearest_after=dict(zip(services, near_after, strict=True)),
        _origin_snap_m=spots.distance_m[len(table):],
        _facility_snap_m=spots.distance_m[:len(table)],
    )


def _check_types(graph, facilities, origins):
    for value, kind, name in ((graph, Graph, "graph"), (facilities, Facilities, "facilities"),
                              (origins, Population, "origins")):
        if not isinstance(value, kind):
            hint = "; pass the first item of what load_with_metadata returns" if (
                kind is Graph and isinstance(value, tuple)) else ""
            raise TypeError(f"{name} must be a {kind.__name__}, not {type(value).__name__}{hint}")


def _check_contents(graph, facilities, origins):
    if not len(facilities):
        raise ValueError("the facility list is empty")
    if not len(origins):
        raise ValueError("the population list is empty")
    if not graph.has_coordinates:
        raise ValueError("the graph has no node coordinates, so places cannot be put on it")
    unusable = int((~(np.asarray(graph.to_coo()[2]) >= 0)).sum())
    if unusable:
        raise ValueError(f"road edges with a negative or missing travel time: {unusable:,}")


def _attach(graph, table, people, services, max_facility_snap_m, max_snap_m):
    """Put everything on the map: ``(spots, facilities of each service, people who are on it)``.

    ``spots`` lists facilities first, then people.
    """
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
    return spots, groups, here


def _edge_array(values, graph, name: str, normal, both_ways: bool):
    """One value per edge, from an array of them or from the roads named by their two ends.

    Roads that are not named get ``normal``.
    """
    if values is None:
        return None
    both_ways = bool(both_ways)
    if isinstance(values, Mapping):
        named = list(values)
        try:
            given = np.asarray(list(values.values()))
        except ValueError:  # values of different lengths
            given = np.empty(0, object)
        if given.dtype.kind not in "biuf" or given.shape != (len(named),):
            raise ValueError(f"{name}: the value for each road must be "
                             + ("True or False" if normal is False else "a number"))
        array = _named_roads(graph, named, given, name, normal, both_ways)
    else:
        try:
            array = np.asarray(list(values) if isinstance(values, (set, frozenset)) else values)
        except ValueError:  # rows of different lengths
            raise ValueError(_PAIRS.format(name)) from None
        if normal is False and (
                array.shape == (0,) or array.ndim == 2 and array.dtype != bool):
            array = _named_roads(graph, array, True, name, normal, both_ways)
    if array.shape != (graph.edge_count,):
        hint = ('; to name roads by their ends, give a list of pairs, such as closed=[(10, 12)]'
                if normal is False else
                f"; to name roads by their ends, give a dict, such as {name}={{(10, 12): "
                f"{0.5 if normal == 0 else 2}}}")
        raise ValueError(f"{name} must have one value per directed edge ({graph.edge_count:,}), "
                         f"got shape {array.shape}{hint}")
    if normal is False:
        if array.dtype != bool:
            raise ValueError(f"{name} must be True/False for each road, not numbers")
        return array
    array = array.astype(float)
    if np.isnan(array).any():
        raise ValueError(f"{name} contains NaN")
    if name == "edge_probabilities" and not ((array >= 0) & (array <= 1)).all():
        raise ValueError("edge_probabilities must be between 0 and 1")
    return array


def _named_roads(graph, pairs, given, name, normal, both_ways):
    """One value per edge, where ``pairs`` lists roads by their two ends and ``given`` has theirs."""
    out = np.full(graph.edge_count, normal)
    if not len(pairs):
        return out
    try:
        pairs = np.asarray(pairs)
    except ValueError:  # pairs of different lengths
        raise ValueError(_PAIRS.format(name)) from None
    if pairs.ndim != 2 or pairs.shape[1] != 2 or pairs.dtype.kind not in "iu":
        raise ValueError(_PAIRS.format(name))
    pairs = pairs.astype(np.int64)
    n = graph.node_count
    off = pairs[((pairs < 0) | (pairs >= n)).any(axis=1)]
    source, target, _ = (np.asarray(v, np.int64) for v in graph.to_coo())
    keys = source * n + target
    ahead, back = pairs[:, 0] * n + pairs[:, 1], pairs[:, 1] * n + pairs[:, 0]
    found = np.isin(ahead, keys) | (both_ways & np.isin(back, keys))
    missing = off if len(off) else pairs[~found]
    if len(missing):
        shown = ", ".join(f"({a}, {b})" for a, b in missing[:5].tolist())
        more = f" and {len(missing) - 5:,} more" if len(missing) > 5 else ""
        raise ValueError(f"{name}: no road on this map joins {shown}{more}")
    given = np.broadcast_to(given, len(pairs))
    if given.dtype.kind != "b" or normal is not False:
        out = out.astype(float)
    # A direction that is named keeps its own value; the other one copies it.
    for wanted in ([back, ahead] if both_ways else [ahead]):
        order = np.argsort(wanted, kind="stable")
        spot = np.minimum(np.searchsorted(wanted[order], keys), len(order) - 1)
        hit = wanted[order][spot] == keys
        out[hit] = given[order][spot[hit]]
    return out


def _plain(service: str) -> str:
    """``Fire Station`` and ``fire-station`` are both ``fire_station``."""
    return "_".join(service.lower().replace("-", " ").replace("_", " ").split())


def _directions(direction, services) -> dict[str, str]:
    ways = {s: "from" if _plain(s) in COMES_TO_PEOPLE else "to" for s in services}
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


def _scenario(closed, chance, slowdown, twins, table, shut, placed, whole=None):
    """What was changed, in words, and notes on changes that had no effect.

    The two directions of a road count once. ``whole`` is how many roads the links at risk make up,
    if links between the same two junctions close together.
    """
    lines, notes = [], []
    edges = np.arange(len(twins))
    link = np.where(twins >= 0, np.minimum(twins, edges), edges)
    given = [
        (name, what, touched)
        for name, what, touched in (
            ("closed", "closed", None if closed is None else closed),
            ("edge_probabilities", "at risk of closing", None if chance is None else chance > 0),
            ("slowdown", "slowed", None if slowdown is None else slowdown > 1),
        ) if touched is not None
    ]
    if given:
        lines.append(f"Of {np.unique(link).size:,} road links: " + ", ".join(
            f"{np.unique(link[touched]).size:,} {what}" for _, what, touched in given) + ".")
        if whole is not None and whole < np.unique(link[chance > 0]).size:
            lines.append(f"Those at risk make up {whole:,} road{'s' * (whole != 1)} from junction to "
                         "junction. Links of one road at equal risk close together.")
        idle = [name for name, _, touched in given if not touched.any()]
        if idle:
            notes.append((f"{' and '.join(idle)} did not affect any road. If that is unexpected, "
                          "check that the hazard and the map cover the same area.", False))
    if shut.any():
        lines.append(f"Facilities closed: {', '.join(_labels(table, shut))}.")
        unused = shut & ~placed[:len(table)]
        if unused.any():
            notes.append((f"closing {', '.join(_labels(table, unused))} changes nothing, because "
                          "no road on this map is near enough to use it.", False))
    return lines, notes


def _labels(table, rows, most: int = 5) -> list[str]:
    chosen = table.loc[rows, ["name", "id"]]
    labels = chosen["name"].fillna(chosen["id"]).astype(str).tolist()
    return labels if len(labels) <= most else [*labels[:most], f"{len(labels) - most:,} more"]


def _map_notes(graph, table, people, services, groups, nearest, spots, max_facility_snap_m):
    """Notes on how well the map, the facilities and the people fit together."""
    notes = _unit_notes(graph) + _service_name_notes(services)
    notes += _map_edge_notes(graph, table, people, services, groups, nearest, max_facility_snap_m)
    adrift = int((spots.distance_m[:len(table)] > _FAR_M).sum())
    if adrift:
        notes.append((
            f"facilities placed more than {_FAR_M} m from a road: {adrift:,}. That distance is not "
            "in the travel time; snap_m in facility_frame() says how far.", False))
    far = people["population"].to_numpy(float)[spots.distance_m[len(table):] > _FAR_M].sum()
    if far:
        notes.append((
            f"{far:,.0f} people are placed more than {_FAR_M} m from a road, and that distance is "
            "not in their travel time.", False))
    return notes


def _unit_notes(graph):
    """A note if the travel times cannot be seconds, judged by the speeds they imply."""
    source, target, weight = (np.asarray(v) for v in graph.to_coo())
    where = np.asarray(graph.node_coordinates())
    pick = np.flatnonzero((weight > 0) & np.isfinite(weight) & (source != target))
    pick = pick[::max(1, pick.size // 20_000)]
    if not pick.size:
        return []
    a, b = where[source[pick]], where[target[pick]]
    kmh = 3.6 * float(np.median(
        _distance_m(a[:, 0], a[:, 1], b[:, 0], b[:, 1]) / weight[pick]))
    slowest, fastest = _SPEED_KMH
    if slowest <= kmh <= fastest or not kmh > 0:
        return []
    return [(f"the typical road on this map would be driven at {kmh:,.3g} km/h if its weights were "
             "seconds, which access() needs. Check their units.", True)]


def _service_name_notes(services):
    alike = {}
    for service in services:
        alike.setdefault(_plain(service), []).append(service)
    return [(f"{' and '.join(map(repr, names))} are treated as different services.", True)
            for names in alike.values() if len(names) > 1]


def _map_edge_notes(graph, table, people, services, groups, nearest, max_snap_m):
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
    beyond = (f_lat < south) | (f_lat > north) | (f_lon < west) | (f_lon > east)
    # A facility half a world away says nothing about whether the list covers the surroundings.
    tall, wide = north - south, east - west
    nearby = beyond & ((f_lat >= south - tall) & (f_lat <= north + tall)
                       & (f_lon >= west - wide) & (f_lon <= east + wide))
    for service, group, near in zip(services, groups, nearest, strict=True):
        found = near >= 0
        gap = np.full(len(people), np.inf)
        gap[found] = _distance_m(lat[found], lon[found], f_lat[near[found]], f_lon[near[found]])
        missing = np.setdiff1d(np.flatnonzero(kinds == service), group)
        if missing.size:
            closer, fixes = np.zeros(len(people), bool), set()
            for i in missing:
                rivals = found & (_distance_m(lat, lon, f_lat[i], f_lon[i]) < gap)
                if weight[rivals].sum():
                    closer |= rivals
                    fixes.add("use a larger map" if beyond[i] else "raise max_facility_snap_m")
            off = int(beyond[missing].sum())
            parts = ([f"{off:,} outside this road map"] if off else []) + (
                [f"{missing.size - off:,} more than {max_snap_m:g} m from a road on it"]
                if off < missing.size else [])
            text = (f"{missing.size:,} of the {missing.size + group.size:,} facilities listed as "
                    f"{service} were not used: {' and '.join(parts)}.")
            affected = weight[closer].sum()
            if affected:
                text += (f" {affected:,.0f} people live closer to one of them than to the one they "
                         f"were matched with; {' or '.join(sorted(fixes, reverse=True))}.")
            notes.append((text, bool(affected)))
        if not (nearby & (kinds == service)).any():
            unsure = weight[found & inside & (to_edge < gap)].sum()
            if unsure:
                notes.append((
                    f"{unsure:,.0f} people live closer to the edge of the map than to their nearest "
                    f"{service}. If there could be a closer one outside, use a larger map and "
                    "list. If the map shows every road there is, this does not matter.",
                    False))
    return notes


def _share(value: float) -> str:
    """A share strictly between 0 and 1 as a whole percentage, never rounded to 0% or 100%."""
    if value < 0.01:
        return "under 1%"
    return "over 99%" if value > 0.99 else f"{value:.0%}"


def _weighted_quantile(values, weight, q: float) -> float:
    """The smallest value that at least a share ``q`` of the weight is at or below."""
    use = weight > 0
    values, weight = values[use], weight[use]
    if not values.size:
        return float("nan")
    order = np.argsort(values, kind="stable")
    total = np.cumsum(weight[order])
    return float(values[order][np.searchsorted(total, q * total[-1])])
