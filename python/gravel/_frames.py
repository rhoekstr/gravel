"""``to_frame()`` on the result objects: pandas DataFrames for analysis and export.

Importing this module attaches the methods to the compiled result classes. pandas is
imported only when one is called, so it stays an optional dependency.

Infinite values are kept: a severed edge or run is a result, not a gap. Values a run does
not produce (spreads of a greedy strategy, the edge removed at step 0) are missing (NaN / NA)
rather than zero.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

from ._gravel import (
    CountyFragilityResult,
    EdgeFragilityResult,
    LocationFragilityResult,
    ProgressiveFragilityResult,
    SelectionStrategy,
    StochasticFragilityResult,
    TiledFragilityResult,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    import pandas as pd

    from ._gravel import Graph

_INVALID_NODE = 2**32 - 1


def _pandas():
    try:
        import pandas
    except ImportError as exc:
        raise ImportError(
            "to_frame() needs the optional dependency 'pandas'. "
            "Install it with:  pip install gravel-fragility[interop]"
        ) from exc
    return pandas


def _node_column(pd, nodes):
    """Node IDs as nullable integers; ``None`` and the invalid-node marker become NA."""
    return pd.array(
        [None if n is None or n == _INVALID_NODE else int(n) for n in nodes], dtype="Int64"
    )


def _edge_frame(graph: Graph, columns: dict[str, np.ndarray]) -> pd.DataFrame:
    """One row per directed edge, in ``graph.to_coo()`` order."""
    pd = _pandas()
    source, target, weight = graph.to_coo()
    for name, values in columns.items():
        if len(values) != len(source):
            raise ValueError(
                f"{name} has {len(values)} entries but the graph has {len(source)} edges; "
                "pass the graph the analysis ran on"
            )
    return pd.DataFrame({"source": source, "target": target, "weight": weight, **columns})


def _location_to_frame(self) -> pd.DataFrame:
    """The degradation curve, one row per number of removed edges ``k``, from ``k = 0`` up.

    ``runs`` is the number of Monte Carlo trials behind the row; ``std_isolation_risk``,
    ``p50`` and ``p90`` are missing for the greedy strategies. ``removed_source`` /
    ``removed_target`` name the edge removed at step ``k`` (greedy strategies only).
    """
    pd = _pandas()
    levels = sorted(self.curve, key=lambda level: level.k)
    monte_carlo = self.strategy_used == SelectionStrategy.MONTE_CARLO
    order = self.removal_sequence
    removed = [order[v.k - 1] if 0 < v.k <= len(order) else (None, None) for v in levels]

    def spread(name):
        return [getattr(v, name) if monte_carlo else np.nan for v in levels]

    return pd.DataFrame({
        "k": np.array([v.k for v in levels], dtype=np.int64),
        "mean_isolation_risk": np.array([v.mean_isolation_risk for v in levels], dtype=float),
        "std_isolation_risk": np.array(spread("std_isolation_risk"), dtype=float),
        "p50": np.array(spread("p50"), dtype=float),
        "p90": np.array(spread("p90"), dtype=float),
        "runs": np.array([len(v.run_values) if monte_carlo else 1 for v in levels], dtype=np.int64),
        "removed_source": _node_column(pd, [e[0] for e in removed]),
        "removed_target": _node_column(pd, [e[1] for e in removed]),
    })


def _progressive_to_frame(self) -> pd.DataFrame:
    """The degradation curve, one row per number of removed edges ``k``, from ``k = 0`` up.

    The spread columns (``std_composite``, ``p25`` … ``iqr``) and ``fraction_disconnected``
    are missing for the greedy strategies. ``removed_source`` / ``removed_target`` name the
    edge removed at step ``k`` (greedy strategies only).
    """
    pd = _pandas()
    monte_carlo = self.strategy_used == SelectionStrategy.MONTE_CARLO
    columns = {
        "k": np.array([v.k for v in self.curve], dtype=np.int64),
        "mean_composite": np.array([v.mean_composite for v in self.curve], dtype=float),
    }
    for name in ("std_composite", "p25", "p50", "p75", "p90", "iqr", "fraction_disconnected"):
        columns[name] = np.array(
            [getattr(v, name) if monte_carlo else np.nan for v in self.curve], dtype=float
        )
    columns["removed_source"] = _node_column(pd, [v.removed_edge[0] for v in self.curve])
    columns["removed_target"] = _node_column(pd, [v.removed_edge[1] for v in self.curve])
    return pd.DataFrame(columns)


_COUNTY_FIELDS = (
    "composite_index", "algebraic_connectivity", "kirchhoff_index_value",
    "fragility_p25", "fragility_p50", "fragility_p75", "fragility_p90", "fragility_p99",
    "no_detour_fraction", "dead_end_fraction",
    "entry_point_count", "subgraph_nodes", "subgraph_edges",
)


def _county_to_frame(self) -> pd.DataFrame:
    """A single row of scores, made to be stacked: ``pd.concat`` one per county."""
    row = {name: getattr(self, name) for name in _COUNTY_FIELDS}
    row["bridge_count"] = len(self.bridges.bridges)
    return _pandas().DataFrame([row])


def _edge_fragility_to_frame(self, graph: Graph) -> pd.DataFrame:
    """One row per directed edge, in ``graph.to_coo()`` order. ``graph`` is the one analyzed.

    Bridges have an infinite ``fragility_ratio`` and ``replacement_distance``. A metric
    switched off in ``EdgeFragilityConfig`` holds placeholder values.
    """
    return _edge_frame(graph, {
        "fragility_ratio": self.fragility_ratio,
        "replacement_distance": self.replacement_distance,
        "is_bridge": self.is_bridge.astype(bool),
        "stranded_count": self.stranded_count,
    })


def _stochastic_to_frame(self) -> pd.DataFrame:
    """One row per Monte Carlo run. ``mean_inflation`` is infinite where every pair was cut off."""
    values = np.asarray(self.run_values, dtype=float)
    return _pandas().DataFrame({
        "run": np.arange(len(values)),
        "mean_inflation": values,
        "disconnected_fraction": np.asarray(self.run_disconnected, dtype=float),
    })


def _stochastic_edge_frame(self, graph: Graph) -> pd.DataFrame:
    """How often each edge failed: one row per directed edge, in ``graph.to_coo()`` order."""
    return _edge_frame(
        graph, {"failure_frequency": np.asarray(self.edge_failure_frequency, dtype=float)}
    )


_TILE_FIELDS = (
    "isolation_risk", "baseline_isolation_risk", "auc_normalized", "directional_coverage",
    "directional_asymmetry", "reachable_nodes", "sp_edges_total", "sp_edges_removed",
    "subgraph_nodes", "subgraph_edges",
)


def _tiled_to_frame(self) -> pd.DataFrame:
    """One row per tile: grid ``row`` (south to north) and ``col`` (west to east), center, scores."""
    tiles = self.tiles
    index = np.arange(len(tiles))
    cols = max(self.cols, 1)
    results = [t.fragility for t in tiles]
    return _pandas().DataFrame({
        "row": index // cols,
        "col": index % cols,
        "lat": np.array([t.center.lat for t in tiles], dtype=float),
        "lon": np.array([t.center.lon for t in tiles], dtype=float),
        **{name: [getattr(r, name) for r in results] for name in _TILE_FIELDS},
    })


for _cls, _name, _method in (
    (LocationFragilityResult, "to_frame", _location_to_frame),
    (ProgressiveFragilityResult, "to_frame", _progressive_to_frame),
    (CountyFragilityResult, "to_frame", _county_to_frame),
    (EdgeFragilityResult, "to_frame", _edge_fragility_to_frame),
    (StochasticFragilityResult, "to_frame", _stochastic_to_frame),
    (StochasticFragilityResult, "edge_frame", _stochastic_edge_frame),
    (TiledFragilityResult, "to_frame", _tiled_to_frame),
):
    _method.__name__ = _name
    _method.__qualname__ = f"{_cls.__name__}.{_name}"
    setattr(_cls, _name, _method)
