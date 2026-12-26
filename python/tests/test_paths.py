"""Every function and setting that takes a file path accepts text or a ``pathlib.Path``."""

import re
from pathlib import Path

import gravel
import numpy as np
import pytest
from gravel import _gravel
from gravel.datasets import caida, gridsfm, gtfs, openflights, opfdata, osm, tiger

DATA = Path(__file__).resolve().parents[2] / "tests/data"
source_checkout = pytest.mark.skipif(not DATA.exists(), reason="not a source checkout")


def graph():
    return gravel.make_grid_graph(3, 3)


def test_no_function_takes_a_path_as_text_only():
    docs = [getattr(_gravel, name).__doc__ or "" for name in dir(_gravel)]
    docs += [getattr(cls, name).__doc__ or "" for cls in (gravel.Graph, gravel.CH)
             for name in dir(cls)]
    kinds = re.findall(r"\b(\w*path|\w*_dir): ([^,)=]+)", "\n".join(docs))
    files = [(name, kind.strip()) for name, kind in kinds if not kind.startswith("list[")]  # a route, not a file
    assert len(files) > 15
    assert [f for f in files if "PathLike" not in f[1]] == []


@pytest.mark.parametrize("kind", [str, Path])
def test_saving_and_loading(tmp_path, kind):
    g = graph()
    file = kind(tmp_path / "out.bin")

    g.save(file)
    assert gravel.Graph.load(file).edge_count == g.edge_count

    ch = gravel.build_ch(g)
    ch.save(file)
    assert gravel.CHQuery(gravel.CH.load(file)).distance(0, 8) == gravel.CHQuery(ch).distance(0, 8)

    gravel.save_elevation(gravel.elevation_from_array(np.arange(9.0)), file)
    assert gravel.load_elevation(file).edge_max_elevation(0, 8) == 8

    route = gravel.route_fragility(ch, gravel.ShortcutIndex(ch), g, 0, 8)
    gravel.write_fragility_jsonl([route], [(0, 8)], file)
    assert Path(file).read_text().count("\n") == 1


@source_checkout
@pytest.mark.parametrize("load", [
    lambda k: gravel.Graph.from_csv(k(DATA / "small_graph.csv")).edge_count,
    lambda k: len(gravel.load_regions_geojson(k(DATA / "wnc_counties.geojson"))),
    lambda k: len(tiger.counties(k(DATA / "wnc_counties.geojson"))),
    lambda k: gridsfm.load(k(DATA / "net_gridsfm_sample.json"))[0].edge_count,
    lambda k: opfdata.load(k(DATA / "net_opfdata_sample.json"))[0].edge_count,
    lambda k: openflights.load(k(DATA / "net_openflights_airports.dat"),
                               k(DATA / "net_openflights_routes.dat"))[0].edge_count,
    lambda k: gtfs.load(k(DATA / "net_gtfs_sample"))[0].edge_count,
])
def test_loaders_read_the_same_from_text_and_path(load):
    assert load(Path) == load(str) > 0


@source_checkout
def test_caida_accepts_paths():
    nodes, links = (next((DATA / "net_caida_sample").glob(p)) for p in ("*.nodes", "*.links"))
    assert caida.load(nodes, links)[0].edge_count == caida.load(str(nodes), str(links))[0].edge_count > 0


@pytest.mark.skipif(not gravel.HAS_OSM, reason="built without OSM")
@pytest.mark.parametrize("load", [osm.load, osm.load_with_metadata])
def test_osm_accepts_a_path(tmp_path, load):
    missing = tmp_path / "missing.osm.pbf"
    for path in (missing, str(missing)):
        with pytest.raises(RuntimeError, match=re.escape("missing.osm.pbf")):
            load(path)


def test_settings_accept_a_path_and_read_back_as_text(tmp_path):
    cfg = _gravel.GtfsConfig()
    cfg.dir = tmp_path
    assert cfg.dir == str(tmp_path)
    itdk = _gravel.ItdkConfig()
    for name in ("nodes_path", "links_path", "nodes_geo_path"):
        setattr(itdk, name, tmp_path)
        assert getattr(itdk, name) == str(tmp_path)


def test_names_with_accents(tmp_path):
    file = tmp_path / "réseau.bin"
    graph().save(file)
    assert gravel.Graph.load(str(file)).node_count == 9


@pytest.mark.parametrize("wrong", [None, 3, ["a"]])
def test_other_types_are_still_refused(wrong):
    with pytest.raises(TypeError, match="incompatible function arguments"):
        gravel.Graph.load(wrong)
