"""gravel.services.Facilities: every location has a source, and nothing is lost silently."""

import warnings

import numpy as np
import pytest

pd = pytest.importorskip("pandas")

from gravel import services  # noqa: E402
from gravel.services import Facilities, combine  # noqa: E402

GOOD = {"id": "a", "service": "hospital", "name": "General", "lat": 35.4, "lon": -83.4,
        "source": "County list", "date": "2024-05-01"}


def _list(n=3):
    return Facilities.from_records(
        [{**GOOD, "id": f"h{i}", "lat": 35 + i, "date": f"202{i}-01-01"} for i in range(n)]
    )


def test_a_complete_row_is_kept():
    f = Facilities.from_records([GOOD])
    row = f.table.iloc[0]
    assert (row["id"], row["lat"], row["lon"]) == ("a", 35.4, -83.4)
    assert row["originator"] == "County list"  # the source, unless given
    assert row["date"] == pd.Timestamp("2024-05-01")
    assert len(f) == 1 and f.services == ("hospital",)
    assert not len(f.rejected) and not len(f.corrections)


@pytest.mark.parametrize("change, reason", [
    ({"source": None}, "no source"),
    ({"source": "  "}, "no source"),
    ({"id": None}, "no id"),
    ({"service": ""}, "no service"),
    ({"date": None}, "no date"),
    ({"date": ""}, "no date"),
    ({"date": "last spring"}, "date not readable"),
    ({"date": "2999-01-01"}, "date in the future"),
    ({"lat": None}, "no location"),
    ({"lon": "west"}, "location not readable"),
    ({"source": "nan"}, "no source"),
    ({"source": "None"}, "no source"),
    ({"lat": 135.0}, "location out of range"),
    ({"lat": np.inf}, "location out of range"),
    ({"lat": 0, "lon": 0}, "location is 0, 0"),
    ({}, "id already used by an earlier row"),
])
def test_bad_rows_are_set_aside_with_the_reason(change, reason):
    f = Facilities.from_records([GOOD, {**GOOD, **({"id": "b"} if change else {}), **change}])
    assert len(f) == 1
    assert f.rejected["reason"].tolist() == [reason]
    assert reason in f.summary()


def test_arguments_fill_gaps_but_do_not_overwrite():
    rows = [{"lat": 35, "lon": -83, "source": "Mine"}, {"lat": 36, "lon": -83}]
    f = Facilities.from_records(rows, service="pharmacy", source="Board", date="2026-01-02")
    assert f.table["source"].tolist() == ["Mine", "Board"]
    assert f.table["id"].tolist() == ["row 1", "row 2"]
    assert set(f.table["date"]) == {pd.Timestamp("2026-01-02")}


def test_an_unreadable_date_is_not_papered_over_by_the_default():
    f = Facilities.from_records([GOOD, {**GOOD, "id": "b", "date": "??"}], date="2026-01-01")
    assert f.rejected["reason"].tolist() == ["date not readable"]


@pytest.mark.parametrize("value, want", [
    (2023, "2023-01-01"),
    (2023.0, "2023-01-01"),
    ("2023", "2023-01-01"),
    ("8/1/2023", "2023-08-01"),
    ("2023-08-01T23:30:00-04:00", "2023-08-02 03:30"),
    (pd.Timestamp("2023-08-01", tz="UTC"), "2023-08-01"),
    (np.datetime64("2023-08-01"), "2023-08-01"),
    (1690848000000, None),  # a raw machine timestamp is refused, not read as 1970
    (True, None),
    ("00:00.0", None),  # a time alone is not today, nor are "now" and "today"
    ("10:30", None),
    ("12:00 AM", None),
    ("now", None),
    ("today", None),
    ("2021.5", None),
    ("May 2021", "2021-05-01"),
    ("1-Aug-2023", "2023-08-01"),
    ("20230801", "2023-08-01"),
    ("8/1/23", "2023-08-01"),
])
def test_dates_in_many_forms(value, want):
    f = Facilities.from_records([GOOD, {**GOOD, "id": "b", "date": value}])
    if want is None:
        assert f.rejected["reason"].tolist() == ["date not readable"]
    else:
        assert f.table.loc[1, "date"] == pd.Timestamp(want)


@pytest.mark.parametrize("given, want", [
    (["25/11/2021", "03/12/2021", "2022-01-12"], ["2021-11-25", "2021-12-03", "2022-01-12"]),
    (["11/25/2021", "03/12/2021", "2022-01-12"], ["2021-11-25", "2021-03-12", "2022-01-12"]),
    (["25/11/2021", "11/25/2021", "03/12/2021", "4/4/2021"],
     ["2021-11-25", "2021-11-25", None, "2021-04-04"]),
])
def test_slash_dates_are_read_the_same_way_down_a_column(given, want):
    f = Facilities.from_records([{**GOOD, "id": i, "date": d} for i, d in enumerate(given)])
    assert f.table["date"].tolist() == [pd.Timestamp(d) for d in want if d]
    assert f.rejected["reason"].tolist() == ["date not readable"] * want.count(None)


def test_nothing_usable_is_an_error_but_an_empty_list_is_not():
    with pytest.raises(ValueError, match="2 with no source"):
        Facilities.from_records([{**GOOD, "source": None}] * 2)
    empty = Facilities.from_records([])
    assert len(empty) == 0 and empty.services == ()
    assert len(empty.possible_duplicates()) == 0
    assert "0 listed facilities" in empty.summary()


def test_missing_and_repeated_columns_are_named():
    with pytest.raises(ValueError, match="no 'lat' column.*latitude"):
        Facilities.from_records([{"latitude": 35, "lon": -83}])
    with pytest.raises(ValueError, match="more than one column is called lat"):
        Facilities.from_records([{**GOOD, "y": 1}], columns={"y": "lat"})


def test_csv_keeps_leading_zeros_and_renames(tmp_path):
    path = tmp_path / "list.csv"
    path.write_text("code,Latitude,Longitude,checked\n00012,35.1,-83.2,2025-03-04\n")
    f = Facilities.from_csv(
        path, service="clinic", source="Health dept",
        columns={"code": "id", "Latitude": "lat", "Longitude": "lon", "checked": "date"},
    )
    assert f.table.loc[0, "id"] == "00012"
    assert f.table.loc[0, "lat"] == 35.1


def test_a_misspelled_rename_is_an_error():
    rows = [{"lat": 35, "lon": -83, "Recorded_By": "County"}]
    with pytest.raises(ValueError, match="Recorded By, which is not in the data.*Recorded_By"):
        Facilities.from_records(rows, columns={"Recorded By": "source"}, service="hospital",
                                source="My list", date="2026-12-01")


def test_headers_match_whatever_their_case():
    f = Facilities.from_records([{"ID": 1, "Lat": 35, "LON": -83, "Source": "County", "Date": 2009}],
                                service="hospital", source="My list", date="2026-12-01")
    assert f.table.loc[0, ["id", "source"]].tolist() == ["1", "County"]
    assert f.table.loc[0, "date"] == pd.Timestamp("2009-01-01")


def test_a_plain_table_may_have_a_geometry_column():
    assert len(Facilities.from_records([{**GOOD, "geometry": "POINT (-83 35)"}])) == 1


def test_lists_compare_by_identity():
    a, b = Facilities.from_records([GOOD]), Facilities.from_records([GOOD])
    assert a != b and a in [b, a] and len({a, b}) == 2


def test_geodataframe_points_are_converted():
    gpd = pytest.importorskip("geopandas")
    data = {k: [v] for k, v in GOOD.items() if k not in ("lat", "lon")}
    frame = gpd.GeoDataFrame(data, geometry=gpd.points_from_xy([-83.4], [35.4]), crs="EPSG:4326")
    f = Facilities.from_records(frame.to_crs("EPSG:3857"))
    assert f.table.loc[0, "lat"] == pytest.approx(35.4)
    assert f.table.loc[0, "lon"] == pytest.approx(-83.4)
    with pytest.raises(ValueError, match="no CRS"):
        Facilities.from_records(frame.set_crs(None, allow_override=True))
    with pytest.raises(ValueError, match="must be points"):
        Facilities.from_records(frame.set_geometry([frame.geometry[0].buffer(1)]))


def test_moving_keeps_the_original():
    before = _list()
    after = before.correct("h1", 35.5, -83.1, source="Hospital website", date="2026-12-25",
                           note="new building")
    row = after.table.set_index("id").loc["h1"]
    assert (row["lat"], row["lon"], row["source"]) == (35.5, -83.1, "Hospital website")
    assert row["date"] == pd.Timestamp("2026-12-25")
    entry = after.corrections.iloc[0]
    assert (entry["action"], entry["original_lat"], entry["original_source"]) == (
        "moved", 36.0, "County list")
    assert entry["original_date"] == pd.Timestamp("2021-01-01")
    assert before.table.set_index("id").loc["h1", "lat"] == 36.0  # the input is untouched
    assert "1 moved" in after.summary()


def test_closing_and_adding():
    f = _list().close("h0", source="News", date="2026-01-01")
    f = f.add("clinic", "New clinic", 35.2, -83.3, source="Permit", date="2026-02-01")
    assert f.table["id"].tolist() == ["h1", "h2", "added 1"]
    assert f.corrections["action"].tolist() == ["closed", "added"]
    assert f.services == ("clinic", "hospital")
    with pytest.raises(ValueError, match="already in the list"):
        f.add("clinic", "Again", 35, -83, source="x", date="2026-01-01", id="h1")


@pytest.mark.parametrize("kwargs, message", [
    ({"source": "", "date": "2026-01-01"}, "source is required"),
    ({"source": "x", "date": "someday"}, "not a readable date"),
    ({"source": "x", "date": "2999-01-01"}, "in the future"),
])
def test_corrections_need_evidence(kwargs, message):
    with pytest.raises(ValueError, match=message):
        _list().correct("h0", 35, -83, **kwargs)
    with pytest.raises(ValueError, match=message):
        _list().close("h0", **kwargs)


def test_corrections_keep_everything_the_record_said():
    f = Facilities.from_records([{**GOOD, "originator": "County GIS", "address": "1 Old St"}])
    moved = f.correct(GOOD["id"], 35.1, -83.1, source="Visit", date="2025-01-01")
    row = moved.corrections.iloc[0]
    assert (row["original_originator"], row["original_address"]) == ("County GIS", "1 Old St")


def test_automatic_ids_are_not_reused_and_types_hold():
    how = {"source": "Visit", "date": "2025-01-01"}
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        f = (Facilities.from_records([GOOD]).add("hospital", "First", 35, -83, **how)
             .close("added 1", **how).add("hospital", "Second", 35, -83, **how))
    assert f.corrections["id"].tolist() == ["added 1", "added 1", "added 2"]
    assert f.corrections["original_date"].dt.year.fillna(0).tolist() == [0, 2025, 0]
    assert f.corrections["original_lat"].dtype == float


def test_combine_takes_lists_one_by_one():
    f = Facilities.from_records([GOOD])
    with pytest.raises(TypeError, match=r"combine\(a, b\)"):
        combine([f, f])


def test_corrections_reject_unknown_ids_and_places():
    with pytest.raises(KeyError, match="zzz"):
        _list().close("zzz", source="x", date="2026-01-01")
    with pytest.raises(ValueError, match="usable location"):
        _list().correct("h0", 95, -83, source="x", date="2026-01-01")
    with pytest.raises(ValueError, match="usable location"):
        _list().correct("h0", np.nan, -83, source="x", date="2026-01-01")


def test_since_sets_old_records_aside():
    f = _list().since("2021-06-01")
    assert f.table["id"].tolist() == ["h2"]
    assert f.rejected["reason"].tolist() == ["last updated before 2021-06-01"] * 2


def test_summary_counts_old_records():
    now = pd.Timestamp.now()
    rows = [{**GOOD, "id": str(i), "date": now - pd.DateOffset(years=i)} for i in (1, 4, 6, 9)]
    assert "2 over five years old" in Facilities.from_records(rows).summary()
    assert "five years" not in Facilities.from_records(rows[:2]).summary()


def test_only_and_without():
    f = services.combine(_list(), Facilities.from_records([{**GOOD, "service": "police"}]))
    assert f.only("police").table["id"].tolist() == ["a"]
    assert f.without("h0", "h2").table["id"].tolist() == ["h1", "a"]
    assert not len(f.without("h0").corrections)  # a scenario, not a correction
    with pytest.raises(ValueError, match="no school here; available: hospital, police"):
        f.only("school")
    with pytest.raises(ValueError, match="more than one list"):
        services.combine(_list(), _list())


def test_possible_duplicates_match_brute_force():
    rng = np.random.default_rng(4)
    n = 400
    f = Facilities.from_records(pd.DataFrame({
        "id": [str(i) for i in range(n)], "service": rng.choice(["fire", "police"], n),
        "lat": 35 + rng.uniform(0, 0.02, n), "lon": -83 + rng.uniform(0, 0.02, n),
    }), source="made up", date="2026-01-01")
    got = {frozenset(p) for p in f.possible_duplicates(100)[["id_a", "id_b"]].to_numpy()}
    from gravel.services._facilities import _distance_m
    t = f.table
    want = {
        frozenset((t["id"][i], t["id"][j]))
        for i in range(n) for j in range(i)
        if t["service"][i] == t["service"][j]
        and _distance_m(t["lat"][i], t["lon"][i], t["lat"][j], t["lon"][j]) <= 100
    }
    assert want and got == want
