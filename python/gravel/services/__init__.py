"""gravel.services — who can still reach a hospital, fire station or other service.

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

from ._facilities import Facilities, combine
from ._population import Population

__all__ = ["Facilities", "Population", "combine"]
