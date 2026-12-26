"""The facility table: where services are, and where each location came from."""

from __future__ import annotations

import datetime
import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:  # pragma: no cover - typing only
    import pandas as pd

    from ..datasets._provenance import Provenance

COLUMNS = ("id", "service", "name", "lat", "lon", "source", "originator", "date", "address")
_TEXT = ("id", "service", "name", "source", "originator", "address")
_CORRECTION_COLUMNS = (
    "id", "action", "service", "name", "lat", "lon", "source", "date", "note",
    "original_lat", "original_lon", "original_source", "original_date", "original_originator",
    "original_address",
)
_MISSING = frozenset({"", "nan", "none", "null", "nat", "<na>"})  # how tables spell "no value"
_DAY_OR_MONTH = re.compile(r"(\d{1,2})[/.-](\d{1,2})[/.-](?:\d{4}|\d{2})(?!\d)")
_YEAR = re.compile(r"(?<![\d.:])(?:1[7-9]|2\d)\d\d")
_EARTH_RADIUS_M = 6_371_008.8


def _pandas():
    try:
        import pandas
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise ImportError(
            "gravel.services needs pandas: pip install gravel-fragility[datasets]"
        ) from exc
    return pandas


def _parse_date(pd, value, day_first: bool = False):
    """A timezone-free UTC timestamp, or NaT if the value is missing or unreadable."""
    if isinstance(value, (float, np.floating)):
        value = int(value) if np.isfinite(value) and value == int(value) else None
    if isinstance(value, (int, np.integer)):
        value = str(value)  # 2023 is a year; pandas would read a bare number as nanoseconds
    if value is None or value is pd.NA or value is pd.NaT:
        return pd.NaT
    try:
        if isinstance(value, str):
            value = re.sub(r"^(\d{4})\.0+$", r"\1", value.strip())
            numeric = _DAY_OR_MONTH.match(value)
            # Without a year, pandas fills in today: "00:00.0" and "now" are not dates.
            if not (numeric or _YEAR.match(value) or _YEAR.search(value)) or re.fullmatch(
                    r"\d+\.\d+", value):
                return pd.NaT
            if numeric and day_first:
                value = pd.to_datetime(value, dayfirst=True)
        stamp = pd.Timestamp(value)
    except (ValueError, TypeError, OverflowError):
        return pd.NaT
    if pd.isna(stamp) or stamp.year < 1700:
        return pd.NaT
    if stamp.year > 2200:
        return pd.Timestamp(year=2200, month=1, day=1)  # keeps "in the future", avoids overflow
    return stamp.tz_convert("UTC").tz_localize(None) if stamp.tzinfo else stamp


def _dates(pd, values):
    """Read a column of dates, taking 03/12/2021 the same way throughout.

    That is month first, unless another value in the column can only be day first. If some can only
    be one and some only the other, the ones that could be either are unreadable.
    """
    numeric = {v: _DAY_OR_MONTH.match(v.strip()) for v in values.dropna().unique()
               if isinstance(v, str)}
    parts = {v: (int(m[1]), int(m[2])) for v, m in numeric.items() if m}
    day_first = any(a > 12 for a, _ in parts.values())
    unclear = set()
    if day_first and any(b > 12 for _, b in parts.values()):
        unclear = {v for v, (a, b) in parts.items() if a <= 12 and b <= 12 and a != b}
    known = {v: pd.NaT if v in unclear
             else _parse_date(pd, v, day_first and parts.get(v, (0, 13))[1] <= 12)
             for v in values.dropna().unique()}
    parsed = [known.get(v, pd.NaT) if not pd.isna(v) else pd.NaT for v in values]
    return pd.Series(pd.DatetimeIndex(parsed, dtype="datetime64[ns]"), values.index)


def _one_date(pd, value, what: str):
    stamp = _parse_date(pd, value)
    if pd.isna(stamp):
        raise ValueError(f"{what} is not a readable date: {value!r}")
    return stamp


def _latest_allowed(pd):
    """Dates past this are in the future (one day of slack covers time zones)."""
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    return pd.Timestamp(now) + pd.Timedelta(days=1)


def _need_text(value, what: str) -> str:
    text = "" if value is None else str(value).strip()
    if text.lower() in _MISSING:
        raise ValueError(f"{what} is required")
    return text


def _need_location(lat, lon) -> tuple[float, float]:
    lat, lon = float(lat), float(lon)
    if not (abs(lat) <= 90 and abs(lon) <= 180) or (lat == 0 and lon == 0):
        raise ValueError(f"not a usable location: lat={lat}, lon={lon}")
    return lat, lon


def _location_checks(pd, raw, table):
    """Reasons a ``lat`` / ``lon`` pair cannot be used, with the rows each applies to."""
    lat, lon = table["lat"], table["lon"]
    return (
        ("location not readable",
         _unreadable(pd, raw, "lat", lat) | _unreadable(pd, raw, "lon", lon)),
        ("no location", lat.isna() | lon.isna()),
        ("location out of range", (lat.abs() > 90) | (lon.abs() > 180)),
        ("location is 0, 0", (lat == 0) & (lon == 0)),
    )


def _first_reason(pd, checks, index):
    """The first reason that applies to each row; missing where the row is fine."""
    reason = pd.Series(pd.NA, index, dtype="string")
    for text, bad in checks:
        reason = reason.mask(reason.isna() & bad.fillna(False).astype(bool), text)
    return reason


def _nothing_usable(what: str, reason) -> ValueError:
    counts = reason.value_counts()
    detail = "; ".join(f"{n:,} with {text}" for text, n in counts.items())
    return ValueError(f"no usable {what}: {detail}")


def _tidy(pd, records, columns, required, known):
    """Rename to our column names, and say plainly which required one is missing.

    ``Source`` or ``DATE`` counts as ours unless the exact name is there too.
    """
    is_geo = hasattr(records, "crs") and hasattr(records, "geometry")
    raw = _points_to_columns(records) if is_geo else pd.DataFrame(records)
    absent = sorted(str(c) for c in columns or {} if c not in raw.columns)
    if absent and len(raw.columns):
        raise ValueError(
            f"columns= names {', '.join(absent)}, which is not in the data; "
            f"found {sorted(map(str, raw.columns))}")
    raw = raw.rename(columns=columns or {}).reset_index(drop=True)
    ours = {c: str(c).strip().lower() for c in raw.columns}
    raw = raw.rename(columns={
        c: name for c, name in ours.items() if name in known and name not in raw.columns})
    if raw.columns.duplicated().any():
        repeated = sorted({str(c) for c in raw.columns[raw.columns.duplicated()]})
        raise ValueError(f"more than one column is called {', '.join(repeated)}")
    for name in required:
        if len(raw) and name not in raw.columns:
            raise ValueError(
                f"no {name!r} column; found {sorted(map(str, raw.columns))}. "
                'Rename yours with columns={"your_column": "' + name + '"}'
            )
    return raw


def _text_column(pd, raw, name):
    values = raw[name] if name in raw.columns else pd.Series(None, raw.index, dtype=object)
    text = values.astype("string").str.strip()
    blank = {""} if name == "name" else _MISSING  # a place may really be called None
    return text.mask(text.str.lower().isin(blank))


def _number_column(pd, raw, name):
    values = raw[name] if name in raw.columns else pd.Series(np.nan, raw.index)
    return pd.to_numeric(values, errors="coerce").astype(float)


def _unreadable(pd, raw, name, parsed):
    """Rows where something was given but could not be read as a number."""
    return parsed.isna() & _text_column(pd, raw, name).notna()


def _row_ids(pd, raw):
    if "id" in raw.columns:
        return _text_column(pd, raw, "id")
    return pd.Series([f"row {i + 1}" for i in raw.index], raw.index, dtype="string")


def _distance_m(lat1, lon1, lat2, lon2):
    """Great-circle distance in meters (haversine)."""
    lat1, lon1, lat2, lon2 = (np.radians(np.asarray(v, float)) for v in (lat1, lon1, lat2, lon2))
    h = (np.sin((lat2 - lat1) / 2) ** 2
         + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2)
    return 2 * _EARTH_RADIUS_M * np.arcsin(np.sqrt(np.clip(h, 0, 1)))


@dataclass(frozen=True, repr=False, eq=False)
class Facilities:
    """A list of facilities in which every location has a source.

    Build one with :meth:`from_records`, :meth:`from_csv` or a loader such as
    ``gravel.services.us.facilities``. It never changes in place: methods that alter it return a
    new one.
    """

    #: One row per usable facility: id, service, name, lat, lon, source, originator, date,
    #: address.
    table: pd.DataFrame
    #: Rows that were set aside, as they arrived, with a ``reason``.
    rejected: pd.DataFrame
    #: Every correction made, with everything the original record said.
    corrections: pd.DataFrame
    #: One stamp per download, for facilities that were fetched.
    provenance: tuple[Provenance, ...] = field(default=())

    # --- building -----------------------------------------------------------

    @classmethod
    def from_records(
        cls,
        records,
        *,
        service: str | None = None,
        source: str | None = None,
        date=None,
        originator: str | None = None,
        columns: dict[str, str] | None = None,
        provenance: Iterable[Provenance] = (),
    ) -> Facilities:
        """Build from a DataFrame, a GeoDataFrame of points, or a list of dicts.

        Each row needs ``service``, ``lat``, ``lon``, ``source`` and ``date``. A value that is the
        same for the whole list can be given as an argument, which fills the rows that have none.
        ``columns`` renames your columns to these, as ``{"yours": "ours"}``. A GeoDataFrame's
        points supply ``lat`` and ``lon``.

        ``name``, ``address``, ``originator`` (who recorded the location; the source, if not given)
        and ``id`` are optional. Write dates as ``YYYY-MM-DD``: ``03/12/2021`` is read month first
        unless another date in the column can only be day first. Without an ``id`` column, rows are numbered ``row 1``, ``row 2`` and so on.

        A row that lacks a required value, or has an unusable one, goes to :attr:`rejected` with
        the reason. A list in which no row is usable raises ``ValueError``; an empty list does not.
        """
        pd = _pandas()
        raw = _tidy(pd, records, columns, ("lat", "lon"), COLUMNS)
        out = pd.DataFrame(index=raw.index)
        for name in _TEXT:
            out[name] = _text_column(pd, raw, name)
        out["id"] = _row_ids(pd, raw)
        for name, value in (("service", service), ("source", source), ("originator", originator)):
            if value is not None:
                out[name] = out[name].fillna(_need_text(value, name))
        out["originator"] = out["originator"].fillna(out["source"])
        for name in ("lat", "lon"):
            out[name] = _number_column(pd, raw, name)

        given = raw["date"] if "date" in raw.columns else pd.Series(None, raw.index, dtype=object)
        has_date = given.notna() & (given.astype("string").str.strip() != "").fillna(False)
        out["date"] = _dates(pd, given.where(has_date))
        if date is not None:
            out["date"] = out["date"].mask(~has_date, _one_date(pd, date, "date"))
            has_date = has_date | True

        # The first problem found is the one reported.
        checks = (
            ("no source", out["source"].isna()),
            ("no id", out["id"].isna()),
            ("no service", out["service"].isna()),
            ("no date", ~has_date),
            ("date not readable", out["date"].isna()),
            ("date in the future", out["date"] > _latest_allowed(pd)),
            *_location_checks(pd, raw, out),
        )
        reason = _first_reason(pd, checks, raw.index)
        usable = reason.isna()
        repeats = out["id"].where(usable).duplicated() & usable
        reason = reason.mask(repeats, "id already used by an earlier row")
        usable &= ~repeats
        if len(raw) and not usable.any():
            raise _nothing_usable("facilities", reason)
        return cls(
            table=out.loc[usable, list(COLUMNS)].reset_index(drop=True),
            rejected=raw.loc[~usable].assign(reason=reason[~usable]).reset_index(drop=True),
            corrections=_correction_rows(pd, []),
            provenance=tuple(provenance),
        )

    @classmethod
    def from_csv(cls, path, **kwargs) -> Facilities:
        """Read a CSV file. Takes the same arguments as :meth:`from_records`."""
        # Text stays text, so ids and zip codes keep their leading zeros.
        return cls.from_records(_pandas().read_csv(path, dtype="string"), **kwargs)

    # --- choosing -----------------------------------------------------------

    def only(self, *services: str) -> Facilities:
        """Just these service types."""
        unknown = sorted(set(services) - set(self.services))
        if unknown:
            raise ValueError(f"no {', '.join(unknown)} here; available: {', '.join(self.services)}")
        return self._keep(self.table["service"].isin(services))

    def since(self, date) -> Facilities:
        """Set aside records last updated before ``date``; they move to :attr:`rejected`."""
        pd = _pandas()
        cutoff = _one_date(pd, date, "date")
        old = self.table["date"] < cutoff
        aside = self.table[old].assign(reason=f"last updated before {cutoff.date()}")
        return replace(self._keep(~old), rejected=_stack(pd, self.rejected, aside))

    def without(self, *ids: str) -> Facilities:
        """Leave facilities out, to ask what happens if they close.

        This is for scenarios. If a facility really has closed, use :meth:`close`, which records
        the source.
        """
        rows = [self._row(i) for i in ids]
        return self._keep(~self.table.index.isin(rows))

    # --- correcting ---------------------------------------------------------

    def correct(self, id: str, lat: float, lon: float, *, source: str, date,
                address: str | None = None, note: str = "") -> Facilities:
        """Move a facility. ``source`` and ``date`` say how you know.

        The old address is dropped, since it belongs to the old location.
        """
        lat, lon = _need_location(lat, lon)
        row = self._row(id)
        source, date = self._evidence(source, date)
        table = self.table.copy()
        table.loc[row, ["lat", "lon"]] = lat, lon
        table.loc[row, ["source", "originator"]] = source
        table.loc[row, "date"] = date
        table.loc[row, "address"] = address or None
        return self._corrected(table, "moved", self.table.loc[row], lat, lon, source, date, note)

    def close(self, id: str, *, source: str, date, note: str = "") -> Facilities:
        """Remove a facility that no longer operates. ``source`` and ``date`` say how you know."""
        row = self._row(id)
        source, date = self._evidence(source, date)
        table = self.table.drop(index=row).reset_index(drop=True)
        return self._corrected(
            table, "closed", self.table.loc[row], np.nan, np.nan, source, date, note
        )

    def add(self, service: str, name: str, lat: float, lon: float, *, source: str, date,
            id: str | None = None, address: str | None = None, note: str = "") -> Facilities:
        """Add a facility the list is missing. ``source`` and ``date`` say how you know."""
        pd = _pandas()
        lat, lon = _need_location(lat, lon)
        source, date = self._evidence(source, date)
        service, name = _need_text(service, "service"), _need_text(name, "name")
        taken = set(self.table["id"])
        used = taken | set(self.corrections["id"])  # an automatic id is never given out twice
        if id is None:
            count = 1
            while f"added {count}" in used:
                count += 1
            id = f"added {count}"
        id = _need_text(id, "id")
        if id in taken:
            raise ValueError(f"id {id!r} is already in the list")
        row = pd.DataFrame([{
            "id": id, "service": service, "name": name, "lat": lat, "lon": lon,
            "source": source, "originator": source, "date": date, "address": address or None,
        }]).astype(self.table.dtypes.to_dict() if len(self.table) else {})
        table = _stack(pd, self.table, row)
        original = pd.Series({**dict.fromkeys(COLUMNS), "id": id, "service": service, "name": name})
        return self._corrected(table, "added", original, lat, lon, source, date, note)

    # --- describing ---------------------------------------------------------

    @property
    def services(self) -> tuple[str, ...]:
        """The service types present, in alphabetical order."""
        return tuple(sorted(self.table["service"].unique()))

    def possible_duplicates(self, within_m: float = 100.0) -> pd.DataFrame:
        """Pairs of the same service type within ``within_m`` meters of each other.

        They may be one place listed twice, or two buildings on one campus. Nothing is merged.
        """
        pd = _pandas()
        t = self.table.sort_values("lat", kind="stable").reset_index(drop=True)
        lat, lon = t["lat"].to_numpy(), t["lon"].to_numpy()
        kind = pd.factorize(t["service"])[0]
        band = np.degrees(within_m / _EARTH_RADIUS_M) * 1.001
        first, second, gap = [], [], []
        for step in range(1, len(t)):
            near = np.flatnonzero(lat[step:] - lat[:-step] <= band)
            if not near.size:
                break  # sorted by latitude, so no wider step can be close either
            near = near[kind[near] == kind[near + step]]
            d = _distance_m(lat[near], lon[near], lat[near + step], lon[near + step])
            hit = d <= within_m
            first.extend(near[hit])
            second.extend(near[hit] + step)
            gap.extend(d[hit])
        a, b = t.iloc[first].reset_index(drop=True), t.iloc[second].reset_index(drop=True)
        return pd.DataFrame({
            "service": a["service"], "id_a": a["id"], "name_a": a["name"],
            "id_b": b["id"], "name_b": b["name"], "distance_m": np.asarray(gap, float),
        }).sort_values("distance_m", kind="stable", ignore_index=True)

    def summary(self) -> str:
        """What is in the list, where it came from and how old it is, as plain text.

        Counts records more than five years old, which are the likeliest to be out of date.
        """
        five_years_ago = _pandas().Timestamp.now() - _pandas().DateOffset(years=5)
        lines = [f"{len(self):,} listed {'facility' if len(self) == 1 else 'facilities'}"]
        for (service, source), rows in self.table.groupby(["service", "source"], sort=True):
            oldest, newest = rows["date"].min().date(), rows["date"].max().date()
            lines.append(f"  {service}: {len(rows):,} from {source}, last updated {oldest}")
            if newest != oldest:
                lines[-1] += f" to {newest} (median {rows['date'].median().date()})"
            old = int((rows["date"] < five_years_ago).sum())
            if old:
                lines[-1] += f"; {old:,} over five years old"
        if len(self.corrections):
            counts = self.corrections["action"].value_counts()
            lines.append("  corrections: " + ", ".join(f"{n} {a}" for a, n in counts.items()))
        if len(self.rejected):
            counts = self.rejected["reason"].value_counts()
            lines.append("  set aside: " + ", ".join(f"{n:,} {r}" for r, n in counts.items()))
        lines.extend(f"  fetched: {p.summary()}" for p in self.provenance)
        return "\n".join(lines)

    def __len__(self) -> int:
        return len(self.table)

    def __repr__(self) -> str:
        return f"<Facilities: {len(self):,} ({', '.join(self.services) or 'none'})>"

    # --- internals ----------------------------------------------------------

    def _keep(self, mask) -> Facilities:
        return replace(self, table=self.table[mask].reset_index(drop=True))

    def _row(self, id: str) -> int:
        rows = np.flatnonzero((self.table["id"] == str(id)).to_numpy())
        if not rows.size:
            raise KeyError(f"no facility with id {id!r}")
        return int(rows[0])

    def _evidence(self, source, date):
        pd = _pandas()
        stamp = _one_date(pd, date, "date")
        if stamp > _latest_allowed(pd):
            raise ValueError(f"date is in the future: {stamp.date()}")
        return _need_text(source, "source"), stamp

    def _corrected(self, table, action, original, lat, lon, source, date, note) -> Facilities:
        pd = _pandas()
        entry = _correction_rows(pd, [{
            "id": original["id"], "action": action, "service": original["service"],
            "name": original["name"], "lat": lat, "lon": lon, "source": source, "date": date,
            "note": note, "original_lat": original["lat"], "original_lon": original["lon"],
            "original_source": original["source"], "original_date": original["date"],
            "original_originator": original["originator"],
            "original_address": original["address"],
        }])
        return replace(self, table=table, corrections=_stack(pd, self.corrections, entry))


def combine(*lists: Facilities) -> Facilities:
    """Join several lists into one. Ids must not repeat across them; nothing is merged."""
    if not lists:
        raise ValueError("combine needs at least one list")
    for f in lists:
        if not isinstance(f, Facilities):
            raise TypeError(f"combine takes Facilities one by one, combine(a, b), not {type(f)}")
    pd = _pandas()
    table = _stack(pd, *(f.table for f in lists))
    repeated = table["id"][table["id"].duplicated()]
    if len(repeated):
        raise ValueError(f"id {repeated.iloc[0]!r} is in more than one list")
    return Facilities(
        table=table,
        rejected=_stack(pd, *(f.rejected for f in lists)),
        corrections=_stack(pd, *(f.corrections for f in lists)),
        provenance=tuple(p for f in lists for p in f.provenance),
    )


def _correction_rows(pd, rows):
    """Rows for the corrections table, with the same column types however many there are."""
    table = pd.DataFrame(rows, columns=list(_CORRECTION_COLUMNS))
    types = {c: "float64" if c.endswith(("lat", "lon")) else
             "datetime64[ns]" if c.endswith("date") else "string" for c in _CORRECTION_COLUMNS}
    return table.astype(types)


def _stack(pd, *frames):
    """Concatenate, skipping empty frames so their column types cannot leak in."""
    full = [f for f in frames if len(f)]
    return pd.concat(full, ignore_index=True) if full else frames[0].copy()


def _points_to_columns(frame):
    """A GeoDataFrame's points as plain ``lat`` / ``lon`` columns, in WGS 84."""
    if frame.crs is None:
        raise ValueError("the GeoDataFrame has no CRS; set one with set_crs(...)")
    points = frame.geometry.to_crs("EPSG:4326")
    kinds = set(points[points.notna() & ~points.is_empty].geom_type)
    if kinds - {"Point"}:
        raise ValueError(f"facilities must be points, found {', '.join(sorted(kinds))}")
    table = _pandas().DataFrame(frame.drop(columns=frame.geometry.name))
    return table.assign(lat=points.y, lon=points.x)
