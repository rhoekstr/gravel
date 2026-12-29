"""Which listed US hospitals have an emergency department, according to Medicare."""

from __future__ import annotations

import re
import unicodedata
import warnings
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from math import log
from pathlib import Path
from statistics import median
from typing import TYPE_CHECKING, NamedTuple

from ..datasets._provenance import Provenance
from ._facilities import (
    Facilities,
    _distance_m,
    _latest_allowed,
    _one_date,
    _pandas,
    _stack,
    _text_column,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    import pandas as pd

DOWNLOAD_PAGE = "https://data.cms.gov/provider-data/dataset/xubh-q36u"
VISITS_PAGE = "https://data.cms.gov/provider-data/dataset/yv7e-xc69"
SERVICE = "emergency_department"

# Our name for each column, and what Medicare has called it over the years.
_COLUMNS = {
    "medicare_id": ("facility id", "facility_id", "provider id", "provider_id"),
    "medicare_name": ("facility name", "facility_name", "hospital name", "hospital_name"),
    "street": ("address",),
    "city": ("city/town", "citytown", "city"),
    "state": ("state",),
    "zip": ("zip code", "zip_code"),
    "hospital_type": ("hospital type", "hospital_type"),
    "emergency_services": ("emergency services", "emergency_services"),
}

_VISIT_COLUMNS = {
    "medicare_id": ("facility id", "facility_id", "provider id", "provider_id"),
    "measure": ("measure id", "measure_id"),
    "score": ("score",),
}
# Emergency department volume, waiting times and people who left unseen. A hospital with a value for
# any of them has had emergency visits.
_VISIT_MEASURES = ("edv", "op_18a", "op_18b", "op_18c", "op_18d", "op_22")
# Medicare pays hospitals of these types on the condition that they provide emergency care.
_MUST_HAVE = ("Critical Access Hospitals", "Rural Emergency Hospital")
# A "no" from one of these needs no checking.
_NEVER = ("Long-term", "Dedicated Cancer Care", "Psychiatric")
_TYPES = (*_MUST_HAVE, *_NEVER, "Acute Care Hospitals", "Childrens",
          "Acute Care - Veterans Administration", "Acute Care - Department of Defense")

_SHORT = {
    "street": "st", "road": "rd", "avenue": "ave", "av": "ave", "boulevard": "blvd",
    "drive": "dr", "highway": "hwy", "lane": "ln", "parkway": "pkwy", "pky": "pkwy", "court": "ct",
    "place": "pl", "circle": "cir", "square": "sq", "terrace": "ter", "trail": "trl",
    "turnpike": "tpke", "expressway": "expy", "freeway": "fwy", "route": "rte", "plaza": "plz",
    "north": "n", "south": "s", "east": "e", "west": "w", "northeast": "ne", "northwest": "nw",
    "southeast": "se", "southwest": "sw", "saint": "st", "sainte": "ste", "mount": "mt",
    "fort": "ft", "first": "1st", "second": "2nd", "third": "3rd", "fourth": "4th",
    "fifth": "5th", "sixth": "6th", "seventh": "7th", "eighth": "8th", "ninth": "9th",
    "tenth": "10th", "eleventh": "11th", "twelfth": "12th", "thirteenth": "13th",
    "doctor": "dr", "martin": "m", "luther": "l", "junior": "jr", "alternate": "alt",
    "extension": "ext", "crossing": "xing", "center": "ctr", "centre": "ctr", "medical": "med",
    "mountain": "mt", "interstate": "i", "ih": "i",
}
_NUMBERS = {w: str(n) for n, w in enumerate(
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty".split(), 1)}
_DIRECTIONS = frozenset("n s e w ne nw se sw".split())
# Left out when comparing streets, since the two lists often disagree on them.
_STREET_FILLER = frozenset(
    "st rd ave blvd dr hwy ln pkwy ct pl cir sq ter trl tpke expy fwy rte plz way loop "
    "ext xing n s e w ne nw se sw i".split())
_NAME_FILLER = frozenset("the of and at a an for in inc llc lp corp co de del el la y".split())
_NAME_SHORT = {"ctr": "center", "hosp": "hospital", "med": "medical", "mem": "memorial",
               "reg": "regional", "comm": "community", "saint": "st", "mount": "mt", "fort": "ft",
               "univ": "university", "healthcare": "health", "centre": "center",
               "childrens": "children", "tx": "texas"}
# A building of one of these kinds is not the general hospital it shares a name with.
_KINDS = {
    "rehabilitation": "rehab", "rehab": "rehab", "psychiatric": "mental", "behavioral": "mental",
    "mental": "mental", "psychiatry": "mental", "hospice": "hospice", "surgical": "surgery",
    "surgery": "surgery", "specialty": "specialty", "select": "specialty",
    "kindred": "specialty", "ltac": "specialty", "ltach": "specialty", "extended": "specialty",
    "children": "children", "childrens": "children", "pediatric": "children",
    "women": "women", "womens": "women", "cancer": "cancer", "heart": "heart",
    "orthopedic": "orthopedic", "orthopaedic": "orthopedic", "recovery": "mental",
    "addiction": "mental", "detox": "mental", "treatment": "mental", "transitional": "specialty",
    "continuecare": "specialty", "noland": "specialty", "ltc": "specialty", "nursing": "nursing",
    "neurosciences": "neuro",
    "veterans": "veterans", "va": "veterans",
}
_PO_BOX = re.compile(r"\b(?:p\s*o|post office)\s*box\s*\w+")
# Words that say a place is not a general hospital, for one Medicare's list does not settle.
_SPECIALIZED = frozenset(
    {"rehab", "mental", "hospice", "surgery", "specialty", "cancer", "orthopedic", "nursing"})
_ADDRESS = re.compile(r"^(?:(.*), )?([^,]+), ([A-Za-z]{2})\b\s*(\d{5})?")


def _words(text) -> list[str]:
    text = unicodedata.normalize("NFKD", str(text).lower())  # so accents can be dropped
    text = re.sub(r"['’`.\u0300-\u036f]", "", text)
    return re.sub(r"[^a-z0-9]+", " ", text).split()


class _Street(NamedTuple):
    number: str
    name: tuple[str, ...]        # the words that identify it
    directions: frozenset[str]   # such as "n"


def _street(text) -> _Street | None:
    """A street address in parts, or None without a house number."""
    words = _PO_BOX.sub(" ", " ".join(_words(text)))
    words = re.sub(r"\bfarm to market\b", "fm", words)
    words = re.sub(r"\b(us|state|county) (highway|hwy|road|rd|route|rte)\b", "hwy", words)
    words = re.sub(r"\b(i|ih|fm)(\d+)\b", r"\1 \2", words).split()  # I35 and I 35
    words = [_SHORT.get(_NUMBERS.get(w, w), _NUMBERS.get(w, w)) for w in words]
    words = re.sub(r"\b([ns]) ([ew])\b", r"\1\2", " ".join(words)).split()  # N W and NW
    if not words or not re.search(r"\d", words[0]):
        return None
    rest = words[1:]
    for stop in ("suite", "ste", "unit", "floor", "bldg", "building", "box"):
        if stop in rest[1:]:
            rest = rest[:rest.index(stop, 1)]
    named = tuple(w for w in rest if w not in _STREET_FILLER) or tuple(rest)
    return _Street(words[0], named, frozenset(rest) & _DIRECTIONS) if named else None


def _city(text) -> str:
    return " ".join(_SHORT.get(w, w) for w in _words(text))


def _name(text) -> frozenset[str]:
    return frozenset(_NAME_SHORT.get(w, w) for w in _words(text)) - _NAME_FILLER


def _kinds(text) -> frozenset[str]:
    return frozenset(_KINDS[w] for w in _words(text) if w in _KINDS)


def _same_street(a, b) -> bool:
    """The same house number, and street names that agree apart from extra words or a misspelling."""
    if a is None or b is None or a.number != b.number:
        return False
    if set(a.name) <= set(b.name) or set(b.name) <= set(a.name):
        return True
    one, two = "".join(a.name), "".join(b.name)
    # A misspelled name is fine; a different number is a different street.
    return (re.findall(r"\d+", one) == re.findall(r"\d+", two)
            and SequenceMatcher(None, one, two).ratio() >= 0.85)


def _directions_differ(a, b) -> bool:
    """North against South. Fine if either address leaves it out."""
    return bool(a.directions and b.directions and not a.directions & b.directions)


def _city_of(address) -> tuple[str, str]:
    parts = _ADDRESS.match(address)
    return (_city(parts[2]), parts[3].upper()) if parts else ("", "")


def _is_guest(ours, theirs) -> bool:
    """Whether yours is a specialty hospital, and Medicare's the one whose address it shares."""
    return (bool(_kinds(ours) & (_SPECIALIZED - {"nursing"})) and not _kinds(ours) & _kinds(theirs)
            and "".join(_words(theirs)) not in "".join(_words(ours)))


@dataclass(frozen=True, repr=False, eq=False)
class EmergencyDepartments:
    """Which listed hospitals have an emergency department, and how each was matched to Medicare.

    Returned by :func:`gravel.services.us.emergency_departments`.
    """

    #: The hospitals with one, as service type ``emergency_department``, ready for ``access``. The
    #: others are in its ``rejected`` table with the reason.
    facilities: Facilities
    #: Those, plus the hospitals Medicare's records could not settle: ones it does not list, other
    #: sites of ones it does, and a "no" that could not be checked. Hospitals with a specialty in
    #: their name, such as rehabilitation, stay out. Try both lists to see how much it matters.
    possible: Facilities
    #: One row per hospital in your list: what it was matched to, how, and the decision.
    matches: pd.DataFrame
    #: Hospitals Medicare says have emergency services that matched nothing in your list, in the
    #: ZIP code areas (first three digits) your list covers. Some may be missing from your list.
    missing: pd.DataFrame
    #: Release date of the Medicare list.
    released: pd.Timestamp

    def summary(self) -> str:
        """How many hospitals have an emergency department, and why the others were left out."""
        total, kept = len(self.matches), len(self.facilities)
        lines = [f"{kept:,} of {total:,} listed hospitals have an emergency department, "
                 f"by Medicare's records of {self.released.date()}"]
        how = self.matches.loc[self.matches["decision"] == _COUNTED, "matched_by"].value_counts()
        if len(how):
            lines.append("  matched by: " + ", ".join(f"{k} {n:,}" for k, n in how.items()))
        why = self.matches.loc[self.matches["decision"] == _COUNTED, "evidence"].value_counts()
        if len(why):
            lines.append("  evidence: " + ", ".join(f"{k} {n:,}" for k, n in why.items()))
        aside = self.matches.loc[self.matches["decision"] != _COUNTED, "decision"].value_counts()
        lines.extend(f"  left out: {n:,} {reason}" for reason, n in aside.items())
        unsettled = len(self.possible) - kept
        if unsettled:
            lines.append(f"  {unsettled:,} of those left out could have one; .possible includes them")
        if len(self.missing):
            lines.append(f"  {len(self.missing):,} more on Medicare's list nearby matched nothing in "
                         "yours; see .missing")
        return "\n".join(lines)

    def __repr__(self) -> str:
        return f"<EmergencyDepartments: {len(self.facilities):,} of {len(self.matches):,} hospitals>"


_COUNTED = "emergency department"
_TYPE = "of a type you left out ({})"
_NO = "without emergency services, by Medicare's list"
_SPECIAL = "not found on Medicare's list, with a specialty in the name"
_REPEAT = "at the same address as one already counted"
# Unsettled, so these are in ``possible``.
_UNCHECKED = "without emergency services, by a Medicare answer that could not be checked"
_BLANK = "with no answer on Medicare's list"
_NONE = "not found on Medicare's list"
_UNREAD = "with no address that could be read"
_SITE = "another site of a hospital already counted"
_APART = "at the address of one already counted, but placed over 1 km away"
_UNSETTLED = (_UNCHECKED, _BLANK, _NONE, _UNREAD, _SITE, _APART)


def _columns(pd, source, wanted, what, page):
    """The columns we use from a Medicare file, under our names, whichever release it is."""
    if isinstance(source, pd.DataFrame):
        raw = source.reset_index(drop=True)
    else:
        known = {name for names in wanted.values() for name in names}
        raw = pd.read_csv(source, dtype="string", encoding="utf-8-sig", encoding_errors="replace",
                          usecols=lambda c: str(c).strip().lower() in known)
    held = {str(c).strip().lower(): c for c in raw.columns}
    found = {}
    for ours, theirs in wanted.items():
        name = next((held[t] for t in theirs if t in held), None)
        if name is None:
            raise ValueError(f"no {theirs[0]!r} column, so this is not Medicare's {what} file. "
                             f"Download that from {page}")
        found[ours] = _text_column(pd, raw, name)
    table = pd.DataFrame(found)
    # Leading zeros, and the ".0" a spreadsheet or pandas adds to a number.
    table["medicare_id"] = table["medicare_id"].str.replace(r"^(\d+)\.0$", r"\1", regex=True).str.zfill(6)
    return table[table["medicare_id"].notna()]


def _read(pd, medicare, visits):
    """Medicare's list, with whether each hospital has an emergency department and how we know."""
    table = _columns(pd, medicare, _COLUMNS, "Hospital General Information", DOWNLOAD_PAGE)
    table = table[table["state"].notna()]
    blank = table["emergency_services"].isna()
    table = (table.assign(blank=blank).sort_values("blank", kind="stable").drop(columns="blank")
             .drop_duplicates("medicare_id").sort_index().reset_index(drop=True))
    table["zip"] = table["zip"].str.replace(r"\.0$", "", regex=True).str.split("-").str[0].str.zfill(5)
    table["state"] = table["state"].str.upper()
    answer = table["emergency_services"].str.lower().map(
        {"yes": True, "true": True, "no": False, "false": False}).astype("boolean")
    table["emergency_services"] = answer
    if answer.isna().all():
        raise ValueError("Medicare's list has no usable rows; download it again")
    if table["state"].nunique() == 1:
        warnings.warn("Medicare's list covers one state; use the whole national file, since names are "
                      "weighed by how common they are in it", stacklevel=3)

    evidence = pd.Series(pd.NA, table.index, dtype="string")
    evidence = evidence.mask(answer.fillna(False).astype(bool), "Medicare says yes")
    checked = pd.Series(False, table.index)
    if visits is not None:
        rows = _columns(pd, visits, _VISIT_COLUMNS, "Timely and Effective Care - Hospital",
                        VISITS_PAGE)
        rows = rows[rows["measure"].str.lower().isin(_VISIT_MEASURES).fillna(False)]
        if not len(rows):
            raise ValueError("the visits file has no emergency department measures; use Timely and "
                             f"Effective Care - Hospital from {VISITS_PAGE}")
        reported = rows.loc[rows["score"].notna()
                            & (rows["score"].str.lower() != "not available"), "medicare_id"]
        covered = table["medicare_id"].isin(rows["medicare_id"])
        if not covered.any():
            raise ValueError("the visits file has none of the hospitals on Medicare's list")
        # Some types, such as children's hospitals, never report: for them, nothing is not a no.
        reports = table["medicare_id"].isin(reported).groupby(table["hospital_type"]).transform("any")
        checked = covered & reports.fillna(False).astype(bool)
        evidence = evidence.mask(
            evidence.isna() & table["medicare_id"].isin(reported), "reported emergency visits")
    table["evidence"] = evidence.mask(
        evidence.isna() & table["hospital_type"].isin(_MUST_HAVE), "required for its type")
    table["checked"] = checked | table["hospital_type"].isin(_NEVER)
    return table


class _Matcher:
    """Finds the Medicare record for a hospital from its address, then its name."""

    #: Names must agree at least this much, on a scale of 0 to 1, when addresses do not.
    LEAST = 0.7
    #: And beat the next best name by this much.
    MARGIN = 0.1
    #: And not each have a word this telling that the other lacks: Methodist is not Baptist.
    TELLING = 3.5
    #: How much names must agree to settle an address that only partly does.
    SOME = 0.3

    def __init__(self, table):
        self.streets = [_street(v) for v in table["street"].fillna("")]
        self.names = [_name(v) for v in table["medicare_name"].fillna("")]
        self.never = table["hospital_type"].isin(_NEVER).tolist()
        self.listed = table["medicare_name"].fillna("").tolist()
        self.kinds = [_kinds(v) for v in table["medicare_name"].fillna("")]
        seen = Counter(w for name in self.names for w in name)
        self.weight = {w: log((len(self.names) + 1) / (n + 0.5)) for w, n in seen.items()}
        self.rare = log((len(self.names) + 1) / 0.5)
        self.near, self.around = defaultdict(set), defaultdict(set)
        for i, (state, city, code) in enumerate(
                zip(table["state"], table["city"].fillna(""), table["zip"].fillna(""), strict=True)):
            self.near[state, _city(city)].add(i)
            self.near[state, code].add(i)
            self.around[state, code[:3]].add(i)

    def alike(self, name, i) -> float:
        """How much two names agree, 0 to 1. Rare words count for more than common ones."""
        def total(words):
            return sum(self.weight.get(w, self.rare) for w in words)

        both = total(name) + total(self.names[i])
        return 2 * total(name & self.names[i]) / both if both else 0.0

    def _rivals(self, name, i) -> bool:
        """Whether each name has a telling word that the other lacks."""
        return all(any(self.weight.get(w, self.rare) >= self.TELLING for w in words)
                   for words in (name - self.names[i], self.names[i] - name))

    def find(self, name, address):
        """``(row, how, agreement)`` of the best match, with ``how`` None if none is good enough."""
        parts = _ADDRESS.match(address)
        if not parts:
            return None, None, 0.0
        street, city, state, code = parts.groups()
        state, code, words = state.upper(), code or "", _name(name)
        near = self.near[state, _city(city)] | self.near[state, code]
        here = _street(street or "")
        same = [i for i in near | self.around[state, code[:3]] if _same_street(here, self.streets[i])
                and (self.never[i] or not _is_guest(name, self.listed[i]))]
        if same:
            def partial(i):
                return i not in near or _directions_differ(here, self.streets[i])

            best = max(same, key=lambda i: (not partial(i), self.alike(words, i), -i))
            score, partly = self.alike(words, best), partial(best)
            if not partly or score >= self.SOME:
                return best, "address", score
        ranked = sorted(((self.alike(words, i), -i) for i in near), reverse=True)
        if not ranked:
            return (best, None, score) if same else (None, None, 0.0)
        score, closest = ranked[0][0], -ranked[0][1]
        clear = len(ranked) == 1 or score - ranked[1][0] >= self.MARGIN
        good = (score >= self.LEAST and clear and _kinds(name) == self.kinds[closest]
                and not self._rivals(words, closest))
        if good:
            return closest, "name", score
        return (best, None, self.alike(words, best)) if same else (closest, None, score)


def emergency_departments(
    hospitals: Facilities,
    medicare,
    *,
    released,
    visits=None,
    same_as: Mapping[str, str | None] | None = None,
    leave_out: Iterable[str] = ("Psychiatric",),
) -> EmergencyDepartments:
    """Keep the hospitals that have an emergency department, going by Medicare's records.

    Download two files, which Gravel cannot fetch because the site turns programs away:

    - ``medicare``: *Hospital General Information*,
      https://data.cms.gov/provider-data/dataset/xubh-q36u. Give its release date as ``released``.
    - ``visits``: *Timely and Effective Care - Hospital*,
      https://data.cms.gov/provider-data/dataset/yv7e-xc69. Optional, and worth having.

    Each is a path or a DataFrame; use the whole national file. The first has a yes or no for
    emergency services, and its "no" is often wrong: of 276 general hospitals with a "no" in October
    2026, 123 had reported their emergency department's volume in the second file. So a hospital
    counts if any of these is true: Medicare says yes, it reported emergency visits, or it is a
    critical access or rural emergency hospital, which must provide emergency care.

    The second file has no emergency figures for children's or veterans' hospitals, so a "no" from
    one of those cannot be checked. They are left out of ``facilities`` and included in ``possible``.

    ``hospitals`` is a list from :func:`facilities`, or your own with addresses written as
    ``street, city, ST 12345``. Medicare gives addresses but no coordinates, so each hospital is
    matched by address, or by name within the same city or ZIP code. Every match is in ``matches``.
    A hospital that cannot be matched is left out of ``facilities`` and counted, not guessed at.
    Many of those are second campuses that do have an emergency department, so ``possible`` includes
    them: run your analysis on both lists to see how much it matters. Settle one yourself with
    ``same_as={"your id": "medicare id"}``, or ``None`` for one that is not on the list. If a
    hospital has several sites with emergency departments, name each of them.

    ``leave_out`` names Medicare hospital types that never count. That is psychiatric hospitals
    unless you change it; ``()`` counts every type.

    Nothing here says whether a department is open now, open all day, or able to treat every
    emergency.
    """
    pd = _pandas()
    if not isinstance(hospitals, Facilities):
        raise TypeError(f"hospitals must be a Facilities list, not {type(hospitals).__name__}")
    if len(hospitals):
        hospitals = hospitals.only("hospital")
    stamp = _one_date(pd, released, "released")
    if stamp > _latest_allowed(pd):
        raise ValueError(f"released is in the future: {stamp.date()}")
    leave_out = [leave_out] if isinstance(leave_out, str) else list(leave_out)
    table = _read(pd, medicare, visits)
    types = set(table["hospital_type"].dropna())
    unknown = sorted(set(leave_out) - types - set(_TYPES))
    if unknown:
        raise ValueError(
            f"no hospital type {', '.join(unknown)}; choose from {sorted(types | set(_TYPES))}")
    rows_by_id = {k: i for i, k in enumerate(table["medicare_id"])}
    given = _given(hospitals, same_as or {}, rows_by_id)

    listed = hospitals.table
    matcher = _Matcher(table)
    found = []
    for id, name, address in zip(
            listed["id"], listed["name"].fillna(""), listed["address"].fillna(""), strict=True):
        if id in given:
            row = given[id]
            found.append((row, None if row is None else "you", 1.0 if row is not None else 0.0))
        else:
            found.append(matcher.find(name, address))

    special = [bool(_kinds(name) & _SPECIALIZED) for name in listed["name"].fillna("")]
    unread = [id not in given and not _ADDRESS.match(address) for id, address in zip(
        listed["id"], listed["address"].fillna(""), strict=True)]
    if any(unread):
        warnings.warn(f"{sum(unread):,} of {len(listed):,} hospitals have no address that could be "
                      "read as 'street, city, ST 12345', so they cannot be matched", stacklevel=2)
    decisions = _decide(table, listed, found, special, unread, leave_out)
    apart = listed["name"].fillna(listed["id"])[[d == _APART for d in decisions]].tolist()
    if apart:
        shown = ", ".join(apart[:5]) + (f" and {len(apart) - 5:,} more" if len(apart) > 5 else "")
        warnings.warn(f"listed more than once, over 1 km apart: {shown}. The one nearest the other "
                      "hospitals in its city was counted; check it, and use same_as to name the right "
                      "one", stacklevel=2)
    matched = pd.DataFrame({
        "id": listed["id"], "name": listed["name"], "address": listed["address"],
        "decision": pd.Series(decisions, listed.index, dtype="string"),
        "matched_by": pd.Series([how for _, how, _ in found], listed.index, dtype="string"),
        "name_agreement": pd.Series([round(s, 2) for *_, s in found], listed.index, dtype=float),
    })
    # For a hospital that was not matched, this is the closest record, for you to check.
    closest = table.reindex([-1 if row is None else row for row, *_ in found])
    closest.index = listed.index
    matched["medicare_id"], matched["medicare_name"] = closest["medicare_id"], closest["medicare_name"]
    where = closest[["street", "city", "state"]].fillna("")
    text = where["street"] + ", " + where["city"] + ", " + where["state"] + " " + closest["zip"].fillna("")
    matched["medicare_address"] = text.where(closest["medicare_id"].notna())
    matched["hospital_type"] = closest["hospital_type"]
    matched["emergency_services"] = closest["emergency_services"]
    matched["evidence"] = closest["evidence"].where(matched["matched_by"].notna())
    refused = matched["decision"] == _UNCHECKED
    if visits is None and refused.any():
        names = matched["name"].fillna(matched["id"])[refused].tolist()
        shown = ", ".join(names[:5]) + (f" and {len(names) - 5:,} more" if len(names) > 5 else "")
        warnings.warn(
            f"Medicare says no emergency services at {shown}. That answer is often wrong; pass "
            "visits= to check it against the emergency visits hospitals report", stacklevel=2)

    stamps = [Provenance.stamp("medicare_hospitals", _file_name(medicare), f"released {stamp.date()}")]
    if visits is not None:
        stamps.append(Provenance.stamp("medicare_visits", _file_name(visits), "emergency measures"))

    def only(*wanted):
        keep = matched["decision"].isin(wanted)
        aside = listed[~keep].assign(reason=matched.loc[~keep, "decision"])
        return replace(
            hospitals,
            table=listed[keep].assign(service=SERVICE).astype(listed.dtypes.to_dict())
            .reset_index(drop=True),
            rejected=_stack(pd, hospitals.rejected, aside.reset_index(drop=True)),
            provenance=(*hospitals.provenance, *stamps),
        )

    used = {row for row, how, _ in found if how}
    # Medicare sometimes has one hospital twice, under two ids.
    counted = defaultdict(list)
    for (row, _, _), decision in zip(found, decisions, strict=True):
        if decision == _COUNTED and matcher.streets[row]:
            counted[matcher.streets[row], table["zip"][row]].append(matcher.names[row])
    again = pd.Series([any(matcher.alike(name, i) >= 0.5 for name in counted.get((street, code), ()))
                       for i, (street, code) in enumerate(zip(
                           matcher.streets, table["zip"], strict=True))], table.index, dtype=bool)
    areas = set(listed["address"].fillna("").str.extract(_ADDRESS)[3].dropna().str[:3])
    near = (table["evidence"].notna() & ~table["hospital_type"].isin(leave_out)
            & ~table.index.isin(used) & ~again & table["zip"].str[:3].isin(areas))
    return EmergencyDepartments(
        facilities=only(_COUNTED), possible=only(_COUNTED, *_UNSETTLED),
        matches=matched.reset_index(drop=True),
        missing=table[near].drop(columns="checked").reset_index(drop=True), released=stamp)


def _file_name(source) -> str:
    """The file's name without its folder, which may be private."""
    return Path(source).name if isinstance(source, (str, Path)) else "a table you supplied"


def _given(hospitals, same_as, rows_by_id):
    """The user's own matches, as Medicare row numbers."""
    rows = {}
    for id, medicare_id in same_as.items():
        hospitals._row(id)  # raises if there is no such facility
        if medicare_id is None:
            rows[str(id)] = None
            continue
        key = str(medicare_id).strip().zfill(6)
        if key not in rows_by_id:
            raise ValueError(f"Medicare's list has no facility {medicare_id!r}")
        rows[str(id)] = rows_by_id[key]
    return rows


def _decide(table, listed, found, special, unread, leave_out):
    """What to do with each hospital, given its match."""
    names, addresses = listed["name"].fillna("").tolist(), listed["address"].fillna("").tolist()
    lat, lon = listed["lat"].to_numpy(), listed["lon"].to_numpy()
    newest = listed["date"].rank(method="dense").fillna(0).to_numpy()
    ids = listed["id"].rank(method="dense").to_numpy()

    def apart(j, k):
        return _distance_m(lat[j], lon[j], lat[k], lon[k])

    cities = defaultdict(list)
    for k, address in enumerate(addresses):
        cities[_city_of(address)].append(k)

    def out_of_place(k, group):
        """Median distance to the city's other hospitals, if the group is spread out."""
        if max(apart(k, j) for j in group) <= 1000 and max(apart(group[0], j) for j in group) <= 1000:
            return 0.0
        others = [apart(k, j) for j in cities[_city_of(addresses[k])] if j not in group]
        return median(others) if others else 0.0

    def best(group):
        """The one to count, whatever their order."""
        def rank(k):
            row, _, score = found[k]
            plain = -len(_kinds(names[k]) - _kinds(table["medicare_name"][row]))
            return -out_of_place(k, group), score, plain, newest[k], -ids[k]

        return max(group, key=rank)

    # One Medicare record can match several of yours: those you named, those at its address, and
    # others with its name.
    groups: dict[int, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for k, (row, how, _) in enumerate(found):
        if how:
            groups[row][how].append(k)
    counted, repeats = set(), {}
    for by in groups.values():
        named = by["you"]
        counted.update(named)
        streets = [_street(addresses[j]) for j in named]
        fresh = [k for k in by["address"]
                 if not any(_same_street(_street(addresses[k]), street) for street in streets)]
        # Another copy of one you named is a repeat, wherever it is placed.
        repeats.update({k: _REPEAT for k in by["address"] if k not in fresh})
        if fresh:
            main = best(fresh)
            counted.add(main)
            repeats.update({k: _APART if apart(k, main) > 1000 and not special[k] else _REPEAT
                            for k in fresh if k != main})
        elif by["name"] and not named:
            counted.add(best(by["name"]))

    has, checked = table["evidence"].notna().tolist(), table["checked"].tolist()
    unanswered = table["emergency_services"].isna().tolist()
    kinds = table["hospital_type"].fillna("").tolist()

    def decide(k):
        row, how, _ = found[k]
        if how is None:
            return _SPECIAL if special[k] else _UNREAD if unread[k] else _NONE
        if kinds[row] in leave_out:
            return _TYPE.format(kinds[row])
        if not has[row]:
            if unanswered[row]:
                return _BLANK
            return _NO if checked[row] or special[k] else _UNCHECKED
        return _COUNTED if k in counted else repeats.get(k, _SITE)

    return [decide(k) for k in range(len(found))]
