"""The access guide, the reference samples and the ten-road example all run and give the right numbers."""

import importlib.util
import re
import runpy
import warnings
from pathlib import Path

import numpy as np
import pytest

pd = pytest.importorskip("pandas")
gpd = pytest.importorskip("geopandas")

from gravel import services  # noqa: E402
from gravel.datasets import nfhl, osm  # noqa: E402
from gravel.services import us  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples/python/11_access_by_hand.py"

pytestmark = pytest.mark.skipif(not EXAMPLE.exists(), reason="examples/ not present")


@pytest.fixture
def town():
    spec = importlib.util.spec_from_file_location("access_by_hand", EXAMPLE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- ten roads, by hand -----------------------------------------------------


def _after(town, result):
    after = result.to_frame().set_index("id")["minutes_after"].to_dict()
    assert list(after) == list(town.PEOPLE)
    return [after[k] for k in town.PEOPLE]


def _clinics(town):
    import io

    return services.Facilities.from_csv(io.StringIO(town.CLINICS))


def test_ten_roads_with_the_north_clinic_only(town):
    graph = town.road_map()
    r = services.access(graph, _clinics(town), town.people(), time_limits=[10, 20])
    # A-B; D-C-B; E-A-B or E-F-B; F-B; H-G-C-B; I-H-G-C-B
    np.testing.assert_allclose(r.minutes_before["clinic"], [5, 15, 10, 5, 20, 25])
    row = r.runs_frame().iloc[0]
    assert (row["within_10_before"], row["within_20_before"]) == (400, 700)


def test_ten_roads_in_the_flood(town):
    graph = town.road_map()
    flood = {
        "closed": [town.road("AE"), town.road("BF"), town.road("GH")],
        "slowdown": {town.road("CG"): 3},
    }
    clinics = _clinics(town)
    assert clinics.rejected["reason"].tolist() == ["no source"]
    r = services.access(graph, clinics, town.people(), **flood)
    # F-G-C-B is 5 + 15 + 5; E is 5 more; H and I have no way out.
    np.testing.assert_allclose(_after(town, r), [5, 15, 30, 25, np.nan, np.nan])
    assert r.runs_frame()["cut_off"].tolist() == [500]
    both = clinics.add("clinic", "South", *town.WHERE["G"], source="Visit", date="2026-12-01")
    np.testing.assert_allclose(
        _after(town, services.access(graph, both, town.people(), **flood)),
        [5, 15, 10, 5, np.nan, np.nan])


def test_ten_roads_by_chance(town):
    graph = town.road_map()
    chance = {town.road(name): 0.5 for name in ("AE", "BF", "CG")}
    r = services.access(graph, _clinics(town), town.people(), edge_probabilities=chance, runs=8000)
    table = r.to_frame().set_index("id")
    np.testing.assert_allclose(table["cut_off"], [0, 0, 1 / 8, 1 / 8, 1 / 8, 1 / 8], atol=0.012)
    # F: 5 minutes if BF is open (4 of 8 cases), otherwise 15 (3 of 8).
    assert table["minutes_after"]["F"] == pytest.approx((4 * 5 + 3 * 15) / 7, abs=0.2)


def test_the_example_itself_runs(town, capsys):
    town.main()
    assert "South Bank Clinic no source" in capsys.readouterr().out


# --- samples in the docs ----------------------------------------------------


def _samples(text):
    return "\n".join(re.findall(r"```python\n(.*?)```", text, re.S))


@pytest.fixture
def offline(town, monkeypatch, tmp_path):
    """Stand-ins for the downloads: the ten-road town, with a hospital, a station and a flood."""
    from shapely.geometry import box

    def facilities(area, services=("hospital",), **_):
        assert len(area) == 4
        wanted = [services] if isinstance(services, str) else services
        assert set(wanted) <= set(us.SERVICES)
        return _facilities([
            {"id": "52ee0be4-1d20-4c3b-bccf-cd14c476e8f7" if k == "hospital" else k,
             "service": k, "name": k, "lat": 35.01, "lon": -83.02,
             "address": "1 Main Street, Sylva, NC 28779"} for k in wanted])

    def _facilities(rows):
        return services.Facilities.from_records(rows, source="Test", date="2026-01-01")

    zones = gpd.GeoDataFrame({"FLD_ZONE": ["AE"], "ZONE_SUBTY": [None]},
                             geometry=[box(-83.021, 35.004, -83.019, 35.006)], crs=4326)
    class Tags:  # the flooded road is a bridge called Main Street
        def get(self, key):
            source, target, _ = town.road_map().to_coo()
            on = [{a, b} == set(town.road("BF")) for a, b in zip(source, target, strict=True)]
            values = {"bridge": ("yes", ""), "name": ("Main Street", ""),
                      "highway": ("primary", "residential")}[key]
            return [values[0] if hit else values[1] for hit in on]

    def emergency_departments(hospitals, medicare, *, released, visits=None):
        assert medicare.endswith(".csv") and visits.endswith(".csv")
        same = {"Facility Name": "hospital", "State": "NC", "Hospital Type": "Acute Care Hospitals",
                "Emergency Services": "No"}
        records = [
            {**same, "Facility ID": "340001", "Address": "1 Main St", "City/Town": "Sylva",
             "ZIP Code": "28779"},
            {**same, "Facility ID": "340002", "Address": "124 CENTER COURT", "City/Town": "FRANKLIN",
             "ZIP Code": "28734"}]
        volumes = [{"Facility ID": r["Facility ID"], "Measure ID": "EDV", "Score": "low"}
                   for r in records]
        return real(hospitals, pd.DataFrame(records), released=released, visits=pd.DataFrame(volumes))

    real = us.emergency_departments
    monkeypatch.setattr(us, "emergency_departments", emergency_departments)
    monkeypatch.setattr(osm, "load", lambda path: town.road_map())
    monkeypatch.setattr(osm, "load_with_metadata", lambda path: (town.road_map(), Tags()))
    monkeypatch.setattr(us, "facilities", facilities)
    monkeypatch.setattr(us, "population", lambda area: town.people())
    monkeypatch.setattr(nfhl, "fetch", lambda area: (zones, None))
    monkeypatch.chdir(tmp_path)
    Path("pharmacies.csv").write_text("name,Latitude,Longitude,lat,lon\nP,35.01,-83.02,35.01,-83.02\n")


def _run(code, **given):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        exec(compile(code, "docs", "exec"), given)
    return given


def test_the_first_readme_sample_runs_and_prints_what_it_says(capsys):
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    first = re.search(r"```python\n(.*?)```\n+```text\n(.*?)```", text, re.S)
    _run(first[1])
    assert capsys.readouterr().out.split() == first[2].split()


def test_the_road_ranking_example_agrees_with_closing_each_road(capsys):
    name = ROOT / "examples/python/16_which_road_matters_most.py"
    runpy.run_path(str(name), run_name="__main__")
    out = capsys.readouterr().out
    assert "2-4       10     3 junctions stranded" in out and "Checked" in out
    assert out.split("By people")[1].split("\n")[2] == "4-5    1,150 people cut off"


def test_a_place_at_a_junction_needs_every_road_there_closed(town):
    graph, clinic = town.road_map(), services.Facilities.from_records(
        [{"id": "b", "lat": 35.01, "lon": -83.02}], service="clinic", source="x", date="2026-01-01")
    for shut, minutes in ((["BF"], 15), (["EF", "FG"], 5), (["BF", "EF", "FG"], np.inf)):
        closed = [town.road(name) for name in shut]
        result = services.access(graph, clinic, town.people(), closed=closed)
        at_f = result.minutes_after["clinic"][0][list(town.PEOPLE).index("F")]
        assert at_f == pytest.approx(minutes)


def test_the_guide_runs(offline, capsys):
    code = _samples((ROOT / "docs/ACCESS_GUIDE.md").read_text(encoding="utf-8"))
    # The correction in the guide is for a real hospital, far outside the ten-road town.
    code = code.replace("35.19275, -83.35977", "35.01, -83.02")
    out = _run(code)
    assert out["found"].matches["medicare_id"].tolist() == ["340002"]
    assert out["emergency_rooms"].services == ("emergency_department",)
    assert len(out["worst"]) == 6 and out["bridges_flood"].runs == 200
    assert out["ranking"].roads == 7 and out["roads"]["name"].isin(["Main Street", ""]).all()
    assert out["closed"].sum() == 2 and set(out["slowdown"]) == {1.2, 1.5}
    # Main Street is the bridge from B to F, and 200 people live at F: 15 minutes icy, 5 plowed.
    # The 100 at A and the 100 at E are within 10 minutes either way.
    assert out["now"] == 200 and out["gain"] == {"Main Street": 200, "Mill Road": 0}
    # H and I are always more than 15 minutes from B. When all three bridges close (1 in 8), so are E
    # and F, and when only C-G is left (1 in 8), so is E: 500 + 300 / 8 + 100 / 8.
    assert out["storm"].mean() == pytest.approx(550, abs=6) and out["storm"].quantile(0.95) == 800
    # Keeping A-E or B-F open saves them all. Keeping C-G leaves the 100 at E, 1 time in 4.
    saved = [out["fewer"][pair] for pair in ((0, 4), (1, 5), (2, 6))]
    assert saved == pytest.approx([50, 50, 25], abs=6)
    printed = capsys.readouterr().out
    assert "Plow Main Street: 200 more people within 10 minutes" in printed
    assert "800 in a bad storm" in printed
    # The only flooded road is a bridge, so it closes in the second run of the guide and not the first.
    assert not (out["chance"] > 0).any()
    flooded = out["bridges_flood"].minutes_after["hospital"]
    assert (flooded >= out["result"].minutes_after["hospital"]).all()
    assert (flooded > out["result"].minutes_after["hospital"]).any()


def test_the_reference_samples_run(offline, town):
    text = (ROOT / "REFERENCE.md").read_text(encoding="utf-8")
    section = text[text.index("## 39. Access to services (`gravel.services`)"):]
    code = _samples(section[:section.find("\n## 40.")] if "\n## 40." in section else section)
    code = code.replace('columns={"Latitude": "lat", "Longitude": "lon"},', "")
    edges = town.road_map().edge_count
    out = _run(code, chance_of_closing=np.full(edges, 0.1), times_longer=np.full(edges, 2.0))
    assert out["result"].runs == 200
    assert out["roads"]["cut_off"].max() > 0
    assert len(out["emergency_rooms"]) == 1
