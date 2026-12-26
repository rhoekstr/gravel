"""gravel.services.us and Population. The network is always mocked."""

import importlib.util
import io
import json
from urllib.error import URLError
from urllib.parse import parse_qs, urlparse

import pytest

pd = pytest.importorskip("pandas")

from gravel.datasets import _arcgis  # noqa: E402
from gravel.services import Population, us  # noqa: E402

requires_geopandas = pytest.mark.skipif(
    importlib.util.find_spec("geopandas") is None, reason="geopandas not installed"
)
BOX = (-84.4, 35.0, -82.7, 35.8)


def _feature(n, **changes):
    row = {"permanent_identifier": f"id-{n}", "name": f"Place {n}", "address": "1 Main St",
           "source_originator": "U.S. Geological Survey", "loaddate": 1690848000000,
           "city": "Sylva", "state": "NC", "zipcode": "28779", **changes}
    return {"type": "Feature", "properties": row,
            "geometry": {"type": "Point", "coordinates": [-83.2, 35.3 + n / 100]}}


@pytest.fixture
def usgs(monkeypatch):
    """Serve ``layers`` ({layer number: features}); ``count`` overrides the claimed count."""
    state = {"layers": {}, "count": None, "asked": [], "names": {}}

    def urlopen(request, timeout):
        url = urlparse(request.full_url)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        if not url.path.endswith("/query"):
            layer = int(url.path.split("/")[-1])
            service = next(s for s, number in us._LAYERS.items() if number == layer)
            return io.BytesIO(json.dumps(
                {"name": state["names"].get(layer, us.SERVICES[service])}).encode())
        layer = int(url.path.split("/")[-2])
        state["asked"].append((layer, query))
        rows = state["layers"].get(layer, [])
        if "returnCountOnly" in query:
            reply = {"count": len(rows) if state["count"] is None else state["count"]}
        else:
            start = int(query["resultOffset"])
            reply = {"type": "FeatureCollection",
                     "features": rows[start:start + int(query["resultRecordCount"])]}
        return io.BytesIO(json.dumps(reply).encode())

    monkeypatch.setattr(_arcgis, "urlopen", urlopen)
    return state


@requires_geopandas
def test_facilities_carry_source_id_and_date(usgs):
    usgs["layers"] = {14: [_feature(1)], 16: [_feature(2), _feature(3)]}
    f = us.facilities(BOX, ["hospital", "fire_station"])
    assert f.services == ("fire_station", "hospital")
    row = f.table.iloc[0]
    assert (row["id"], row["source"], row["originator"]) == ("id-1", us.SOURCE, "U.S. Geological Survey")
    assert row["date"] == pd.Timestamp("2023-08-01")
    assert (row["lat"], row["lon"]) == (pytest.approx(35.31), -83.2)
    assert row["address"] == "1 Main St, Sylva, NC 28779"
    assert len(f.provenance) == 2
    assert "newest record 2023-08-01" in f.provenance[0].resolved_version
    sent = usgs["asked"][0][1]
    assert sent["geometry"] == "-84.4,35.0,-82.7,35.8" and sent["inSR"] == "4326"


@requires_geopandas
def test_many_pages(usgs):
    usgs["layers"] = {23: [_feature(n) for n in range(2300)]}
    assert len(us.facilities(BOX, "school")) == 2300


@requires_geopandas
def test_records_without_an_origin_or_date_are_set_aside(usgs):
    usgs["layers"] = {14: [_feature(1), _feature(2, source_originator=" "), _feature(3, loaddate=None)]}
    f = us.facilities(BOX)
    assert f.table["id"].tolist() == ["id-1"]
    assert f.rejected["reason"].tolist() == ["no source", "no date"]


@requires_geopandas
def test_a_short_answer_is_an_error_not_a_short_list(usgs):
    usgs["layers"], usgs["count"] = {14: [_feature(1)]}, 5
    with pytest.raises(RuntimeError, match="5 hospital records here but sent 1"):
        us.facilities(BOX)


def test_a_renumbered_usgs_layer_is_an_error(usgs):
    usgs["layers"], usgs["names"] = {14: [_feature(1)]}, {14: "Ambulance Services"}
    with pytest.raises(RuntimeError, match="layer 14 holds 'Ambulance Services'"):
        us.facilities(BOX)


def test_none_in_the_area_warns(usgs):
    with pytest.warns(UserWarning, match="lists no police"):
        assert len(us.facilities(BOX, "police")) == 0


@pytest.mark.parametrize("reply", [{"error": {"code": 400}}, {}])
def test_an_error_reply_is_not_read_as_none(monkeypatch, reply):
    monkeypatch.setattr(_arcgis, "urlopen", lambda *a, **k: io.BytesIO(json.dumps(reply).encode()))
    with pytest.raises(RuntimeError, match="did not return a count"):
        us.facilities(BOX)


def test_an_unreachable_source_raises(monkeypatch):
    def down(*args, **kwargs):
        raise URLError("down")

    monkeypatch.setattr(_arcgis, "urlopen", down)
    with pytest.raises(URLError):
        us.facilities(BOX)
    with pytest.raises(URLError):
        us.population(BOX)


@pytest.mark.parametrize("box", [
    (35.0, -84.4, 35.8, -82.7),   # latitude first
    (-82.7, 35.0, -84.4, 35.8),   # east and west swapped
    (-84.4, 35.0, -82.7),
    None,
])
def test_a_bad_box_is_explained(box):
    for load in (us.facilities, us.population):
        with pytest.raises(ValueError, match="west, south, east, north"):
            load(box)


def test_unknown_services_list_the_choices():
    with pytest.raises(ValueError, match="'shelter'.*hospital, ambulance"):
        us.facilities(BOX, ["hospital", "shelter"])
    with pytest.raises(ValueError, match="at least one"):
        us.facilities(BOX, [])


CENSUS = """\ufeffSTATEFP,COUNTYFP,TRACTCE,BLKGRPCE,POPULATION,LATITUDE,LONGITUDE
37,099,950100,1,1200,+35.370000,-083.220000
37,099,950100,2,800,+35.310000,-083.180000
37,183,050100,1,5000,+35.780000,-078.640000
"""


def test_population_reads_the_states_the_box_touches(monkeypatch):
    asked = []

    def urlopen(request, timeout):
        asked.append(request.full_url[-6:-4])
        text = CENSUS if asked[-1] == "37" else CENSUS.split("\n")[0] + "\n"
        return io.BytesIO(text.encode())

    monkeypatch.setattr(_arcgis, "urlopen", urlopen)
    people = us.population((-83.5, 35.2, -83.0, 35.5))
    assert "37" in asked and set(asked) <= {"13", "37", "45", "47"}
    assert people.table["id"].tolist() == ["370999501001", "370999501002"]
    assert people.total == 2000
    assert people.date == pd.Timestamp("2020-04-01")
    assert "2,000 people in 2 places" in people.summary()
    assert len(people.provenance) == 1  # only the file that supplied rows


def test_population_outside_the_us():
    with pytest.raises(ValueError, match="no US Census block groups"):
        us.population((2.0, 48.0, 3.0, 49.0))


def test_an_unexpected_census_page_is_an_error(monkeypatch):
    monkeypatch.setattr(_arcgis, "urlopen", lambda *a, **k: io.BytesIO(b"<html>moved</html>\n"))
    with pytest.raises(RuntimeError, match="unexpected contents"):
        us.population(BOX)


@pytest.mark.parametrize("text, message", [
    (CENSUS[:-30], "incomplete file"),                      # cut short
    (CENSUS.replace("+35.310000", ""), "incomplete file"),  # a place with no latitude
    (CENSUS.replace("LONGITUDE", "LON"), "unexpected contents"),
])
def test_a_damaged_census_file_is_an_error(monkeypatch, text, message):
    monkeypatch.setattr(_arcgis, "urlopen", lambda *a, **k: io.BytesIO(text.encode()))
    with pytest.raises(RuntimeError, match=message):
        us.population(BOX)


def test_population_with_thousands_separators():
    rows = [{"lat": 35, "lon": -83, "population": v} for v in ("950", "1,234", "2,410,000", "12,34")]
    p = Population.from_records(rows, source="Census", date=2020)
    assert p.table["population"].tolist() == [950, 1234, 2410000]
    assert p.rejected["reason"].tolist() == ["population not readable"]


def test_population_from_your_own_list():
    rows = [
        {"lat": 35, "lng": -83, "population": 10}, {"lat": 36, "lng": -83, "population": -1},
        {"lat": 36, "lng": -83, "population": None}, {"lat": 99, "lng": -83, "population": 4},
        {"lat": 36, "lng": -83, "population": float("inf")}, {"lat": 36, "lng": -83, "population": 0},
    ]
    p = Population.from_records(rows, source="Survey", date=2024, columns={"lng": "lon"})
    assert p.table["population"].tolist() == [10, 0]
    assert p.rejected["reason"].tolist() == [
        "population below zero or infinite", "no population", "location out of range",
        "population below zero or infinite"]
    assert p.table["id"].tolist() == ["row 1", "row 6"]
    with pytest.raises(ValueError, match="source is required"):
        Population.from_records(rows, source="", date=2024)
    with pytest.raises(ValueError, match="no 'population' column"):
        Population.from_records([{"lat": 35, "lon": -83}], source="Survey", date=2024)
