"""Where people live: the origins of an access analysis, with their source."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np

from ._facilities import (
    _first_reason,
    _location_checks,
    _need_text,
    _nothing_usable,
    _number_column,
    _one_date,
    _pandas,
    _row_ids,
    _text_column,
    _tidy,
    _unreadable,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    import pandas as pd

    from ..datasets._provenance import Provenance


@dataclass(frozen=True, repr=False, eq=False)
class Population:
    """Places and how many people live at each.

    Build one with :meth:`from_records`, :meth:`from_csv` or
    ``gravel.services.us.population``.
    """

    #: One row per place: id, lat, lon, population.
    table: pd.DataFrame
    #: Rows that were set aside, as they arrived, with a ``reason``.
    rejected: pd.DataFrame
    #: Where the counts came from.
    source: str
    #: The date the counts describe.
    date: pd.Timestamp
    #: One stamp per download, for counts that were fetched.
    provenance: tuple[Provenance, ...] = field(default=())

    @classmethod
    def from_records(
        cls,
        records,
        *,
        source: str,
        date,
        columns: dict[str, str] | None = None,
        provenance: Iterable[Provenance] = (),
    ) -> Population:
        """Build from a DataFrame, a GeoDataFrame of points, or a list of dicts.

        Each row needs ``lat``, ``lon`` and ``population``; ``id`` is optional. ``source`` and
        ``date`` describe the whole list. ``columns`` renames your columns, as
        ``{"yours": "ours"}``. Unusable rows go to :attr:`rejected` with the reason.
        """
        pd = _pandas()
        source, date = _need_text(source, "source"), _one_date(pd, date, "date")
        raw = _tidy(pd, records, columns, ("lat", "lon", "population"),
                    ("id", "lat", "lon", "population"))
        if "population" in raw.columns:  # exported tables often write 1,234
            text = _text_column(pd, raw, "population")
            grouped = text.str.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?").fillna(False).astype(bool)
            raw["population"] = text.where(~grouped, text.str.replace(",", ""))
        out = pd.DataFrame({"id": _row_ids(pd, raw)}, index=raw.index)
        for name in ("lat", "lon", "population"):
            out[name] = _number_column(pd, raw, name)
        people = out["population"]
        reason = _first_reason(pd, (
            ("no id", out["id"].isna()),
            *_location_checks(pd, raw, out),
            ("population not readable", _unreadable(pd, raw, "population", people)),
            ("no population", people.isna()),
            ("population below zero or infinite", (people < 0) | np.isinf(people)),
            ("id already used by an earlier row", out["id"].duplicated()),
        ), raw.index)
        usable = reason.isna()
        if len(raw) and not usable.any():
            raise _nothing_usable("places", reason)
        return cls(
            table=out[usable].reset_index(drop=True),
            rejected=raw[~usable].assign(reason=reason[~usable]).reset_index(drop=True),
            source=source, date=date, provenance=tuple(provenance),
        )

    @classmethod
    def from_csv(cls, path, **kwargs) -> Population:
        """Read a CSV file. Takes the same arguments as :meth:`from_records`."""
        return cls.from_records(_pandas().read_csv(path, dtype="string"), **kwargs)

    @property
    def total(self) -> float:
        """Everyone in the list."""
        return float(self.table["population"].sum())

    def summary(self) -> str:
        """How many people, where the counts came from and how old they are, as plain text."""
        lines = [
            f"{self.total:,.0f} people in {len(self):,} places, "
            f"from {self.source}, {self.date.date()}"
        ]
        if len(self.rejected):
            counts = self.rejected["reason"].value_counts()
            lines.append("  set aside: " + ", ".join(f"{n:,} {r}" for r, n in counts.items()))
        lines.extend(f"  fetched: {p.summary()}" for p in self.provenance)
        return "\n".join(lines)

    def __len__(self) -> int:
        return len(self.table)

    def __repr__(self) -> str:
        return f"<Population: {self.total:,.0f} people in {len(self):,} places>"
