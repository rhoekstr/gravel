"""Shared hazard-overlay core: hazard polygons -> per-edge failure probabilities.

Every hazard dataset (flood, earthquake, drought, multi-hazard risk) reduces to
the same step: a GeoDataFrame of polygons carrying a severity/zone code, mapped
to per-edge failure probabilities via the shipped C++ point-in-polygon kernel.
The derivation lives in Python — the sub-library DAG keeps ``gravel-fragility``
hazard-agnostic (probabilities enter the kernel as a plain array) — and the
spatial predicate reuses the tested :func:`gravel.edges_in_polygon`.

Caveats (disclosed): an edge is "in" a zone when any part of it touches the zone.
This is a plan-view test, so it also flags a bridge that spans a flood zone unless
``elevated`` marks it as one the water passes under. Polygon holes are ignored
(slightly over-inclusive).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING

import numpy as np

from .. import _gravel
from .._gravel import Coord, HazardRule, Polygon

if TYPE_CHECKING:  # pragma: no cover - typing only

    pass


def hazard_edge_probabilities(
    graph,
    zones,
    *,
    baseline: float = 0.0,
    rule: HazardRule = HazardRule.INTERSECTS,
    geometry=None,
    elevated=None,
) -> np.ndarray:
    """Per-edge failure probability from ``(gravel.Polygon, probability)`` zones.

    An edge takes a zone's probability when ``rule`` places it inside the ring;
    where zones overlap, the **maximum** wins. ``baseline`` is the least any edge gets, so a zone
    cannot lower it.
    The default rule flags every edge that touches the zone, using the real road
    shapes when a ``geometry`` (:class:`gravel.EdgeGeometry` aligned with ``graph``,
    e.g. ``simplify_graph(...).edge_geometry``) is given and straight segments
    otherwise. ``HazardRule.BOTH_ENDPOINTS`` needs both ends inside.

    ``elevated`` marks roads the hazard passes under, such as road bridges in a flood;
    they stay at ``baseline``. Pass one bool per edge
    (:func:`gravel.datasets.osm.elevated_edges`), or ``geometry.elevated`` on a graph
    simplified with ``SimplificationConfig.elevated_edges``, where one edge can be part
    bridge and part ordinary road. Returns a float64 array in CSR edge order, ready for
    :func:`gravel.stochastic_fragility`.

    Raises ``ValueError`` if a probability is outside 0 to 1, or if the graph has no node
    coordinates, since then nothing can be placed in a zone.
    """
    zones = list(zones)
    if not all(0 <= p <= 1 for p in (baseline, *(p for _, p in zones))):
        raise ValueError("probabilities must be between 0 and 1")
    if zones and not graph.has_coordinates:
        raise ValueError("the graph has no node coordinates, so roads cannot be placed in a zone")
    if elevated is not None and np.asarray(elevated).dtype.kind not in "buif":
        raise ValueError(f"elevated must be True/False, got {np.asarray(elevated).dtype}")
    return np.asarray(
        _gravel.hazard_edge_probabilities(
            graph, zones, float(baseline), rule, geometry, elevated
        ),
        dtype=np.float64,
    )


def rings_from_geometry(geom) -> Iterable[Polygon]:
    """Yield ``gravel.Polygon`` exterior rings (lat/lon) from a shapely (Multi)Polygon."""
    parts = geom.geoms if geom.geom_type == "MultiPolygon" else [geom]
    for part in parts:
        if part.is_empty:
            continue
        poly = Polygon()
        # shapely stores (x=lon, y=lat); gravel.Coord is (lat, lon).
        poly.vertices = [Coord(float(y), float(x)) for x, y in part.exterior.coords]
        yield poly


def edge_probabilities_from_frame(
    graph,
    footprint,
    *,
    code_field: str,
    code_probabilities: Mapping[str, float],
    baseline: float = 0.0,
    default_probability: float | None = None,
    rule: HazardRule = HazardRule.INTERSECTS,
    geometry=None,
    elevated=None,
) -> np.ndarray:
    """Per-edge failure probability from a hazard ``GeoDataFrame``.

    Reprojects to WGS84, maps each polygon's ``code_field`` value through
    ``code_probabilities`` (severity/zone code -> probability in ``[0, 1]``), and
    marks the edges inside it. Shared by every hazard dataset's
    ``edge_probabilities``. Polygons whose code is absent from the table take
    ``default_probability`` (``None`` skips them). ``rule``, ``geometry`` and
    ``elevated`` are as in :func:`hazard_edge_probabilities`. Requires geopandas.
    """
    try:
        import geopandas  # noqa: F401
    except ImportError as exc:  # pragma: no cover - exercised only without the dep
        raise ImportError(
            "hazard edge_probabilities requires geopandas — install with "
            "`pip install gravel-fragility[datasets]`."
        ) from exc

    gdf = footprint
    if gdf.crs is not None and gdf.crs.to_epsg() != 4326:
        gdf = gdf.to_crs(4326)

    zones: list[tuple[Polygon, float]] = []
    for geom, code in zip(gdf.geometry, gdf[code_field], strict=True):
        if geom is None or geom.is_empty:
            continue
        prob = code_probabilities.get(str(code).strip(), default_probability)
        if prob is None or prob <= 0.0:
            continue
        for ring in rings_from_geometry(geom):
            zones.append((ring, float(prob)))
    return hazard_edge_probabilities(
        graph, zones, baseline=baseline, rule=rule, geometry=geometry, elevated=elevated
    )
