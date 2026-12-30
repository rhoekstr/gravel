"""gravel.services — who can still reach a hospital, fire station or other service.

::

    from gravel import services
    from gravel.datasets import osm
    from gravel.services import us

    graph = osm.load("region.osm.pbf")
    area = (-84.4, 35.0, -82.7, 35.8)
    result = services.access(
        graph, us.facilities(area, ["hospital", "fire_station"]), us.population(area),
        edge_probabilities=chance_of_closing,
    )
    print(result.summary())

``rank_roads`` takes the same graph and lists, and says which single road matters most to them.

A consumer layer built on Gravel's public API; nothing else in Gravel depends on it. It works for
any road graph and any list of facilities.

Every facility location has a source and a date. Rows without them are set aside with a reason,
corrections keep the original beside them, and ``summary()`` shows how old the records are::

    from gravel import services

    places = services.Facilities.from_csv(
        "pharmacies.csv", service="pharmacy", source="State pharmacy board", date="2026-11-01"
    )
    print(places.summary())

US hospitals, fire stations and population come from :mod:`gravel.services.us`.

Needs pandas: ``pip install gravel-fragility[datasets]``.
"""

from __future__ import annotations

from ._access import AccessResult, access
from ._facilities import Facilities, combine
from ._population import Population
from ._ranking import RoadRanking, rank_roads

__all__ = [
    "AccessResult", "Facilities", "Population", "RoadRanking", "access", "combine", "rank_roads",
]
