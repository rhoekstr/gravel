"""gravel.services.access, checked against hand arithmetic and an independent all-pairs search."""

import warnings

import numpy as np
import pytest

pd = pytest.importorskip("pandas")

import gravel  # noqa: E402
from gravel import services  # noqa: E402
from gravel.services._access import _weighted_quantile  # noqa: E402
from gravel.services._network import (  # noqa: E402
    Attached,
    RoadSnapper,
    ServiceNetwork,
    road_arrays,
    usable_edges,
)

STEP = 0.01  # degrees between junctions
MINUTE = 60.0


def make_graph(n, edges, coords):
    s, t, w = (np.array(x) for x in zip(*edges, strict=True))
    return gravel.Graph.from_coo(n, s.astype(np.uint32), t.astype(np.uint32), w.astype(float),
                                 np.asarray(coords, float))


def street(n=6, minutes=10.0):
    """Junctions 0..n-1 in a west-east line, each block taking ``minutes`` both ways."""
    edges = [e for i in range(n - 1)
             for e in ((i, i + 1, minutes * MINUTE), (i + 1, i, minutes * MINUTE))]
    return make_graph(n, edges, [(35.0, -83.0 + STEP * i) for i in range(n)])


def facilities(*places, service="hospital"):
    """Each place is ``(id, position along the street in blocks)``, optionally with a service."""
    return services.Facilities.from_records([
        {"id": p[0], "service": p[2] if len(p) > 2 else service, "name": p[0].title(),
         "lat": 35.0, "lon": -83.0 + STEP * p[1], "source": "Test", "date": "2024-01-01"}
        for p in places])


def people(*places):
    return services.Population.from_records([
        {"id": f"p{i}", "population": count, "lat": 35.0, "lon": -83.0 + STEP * at}
        for i, (at, count) in enumerate(places)], source="Test", date="2020-04-01")


def edge_mask(graph, *pairs, value=True, default=False):
    s, t, _ = road_arrays(graph)
    out = np.full(graph.edge_count, default)
    for u, v in pairs:
        out[((s == u) & (t == v)) | ((s == v) & (t == u))] = value
    return out


def run(*args, **kw):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        return services.access(*args, **kw)


# --- by hand ----------------------------------------------------------------


def test_a_street_by_hand():
    # Hospital at 0.5 blocks; people at 0.25, 2.5 and 4.5. Close the block between 3 and 4.
    g = street()
    r = run(g, facilities(("general", 0.5)), people((0.25, 100), (2.5, 200), (4.5, 700)),
            closed=edge_mask(g, (3, 4)), time_limits=[5, 20])
    np.testing.assert_allclose(r.minutes_before["hospital"], [2.5, 20, 40], rtol=1e-6)
    np.testing.assert_allclose(r.minutes_after["hospital"][0], [2.5, 20, np.inf], rtol=1e-6)
    row = r.runs_frame().iloc[0]
    assert r.runs == 1  # nothing random, so one run
    assert (row["people"], row["cut_off"]) == (1000, 700)
    assert (row["within_5_before"], row["within_5_after"]) == (100, 100)
    assert row["added_max"] == 0 and row["time_ratio"] == pytest.approx(1)
    assert r.facility_frame()["people_before"].tolist() == [1000]
    assert r.facility_frame()["people_after"].tolist() == [300]


def test_place_on_a_closed_road_is_cut_off():
    g = street()
    r = run(g, facilities(("general", 0.5)), people((0.25, 1), (2.5, 1)),
            closed=edge_mask(g, (0, 1)))
    assert np.isinf(r.minutes_after["hospital"]).all()  # the hospital's own road is closed
    r = run(g, facilities(("general", 0.0)), people((2.5, 1), (4.0, 1)),
            closed=edge_mask(g, (2, 3)))
    assert np.isinf(r.minutes_after["hospital"][0]).tolist() == [True, True]
    r = run(g, facilities(("general", 0.0)), people((2.5, 1), (2.0, 1)),
            closed=edge_mask(g, (2, 3)))
    assert np.isinf(r.minutes_after["hospital"][0]).tolist() == [True, False]


def test_slowdown_stretches_time_but_cuts_nobody_off():
    g = street()
    slow = edge_mask(g, (1, 2), value=3.0, default=1.0)
    r = run(g, facilities(("general", 0.5)), people((2.5, 10)), slowdown=slow, time_limits=[30])
    np.testing.assert_allclose(r.minutes_after["hospital"], [[40]], rtol=1e-6)
    row = r.runs_frame().iloc[0]
    assert row["cut_off"] == 0
    assert row["added_median"] == pytest.approx(20) and row["time_ratio"] == pytest.approx(2)
    assert (row["within_30_before"], row["within_30_after"]) == (10, 0)


def test_slowdown_of_one_changes_nothing():
    g = street()
    args = g, facilities(("a", 0.5), ("b", 4.7)), people((1.2, 1), (3.3, 1))
    plain, slow = run(*args), run(*args, slowdown=np.ones(g.edge_count))
    np.testing.assert_array_equal(plain.minutes_after["hospital"], slow.minutes_after["hospital"])
    np.testing.assert_array_equal(plain.minutes_after["hospital"][0],
                                  plain.minutes_before["hospital"])


def test_slowdown_applies_to_part_of_a_road():
    g = street()
    slow = edge_mask(g, (0, 1), value=2.0, default=1.0)
    r = run(g, facilities(("general", 0.25)), people((0.75, 1)), slowdown=slow)
    np.testing.assert_allclose(r.minutes_after["hospital"], [[10]], rtol=1e-6)


def test_closing_a_facility_sends_people_to_the_next():
    g = street()
    fs = facilities(("west", 0.0), ("east", 5.0))
    r = run(g, fs, people((1.0, 100), (4.0, 50)), closed_facilities=["west"])
    np.testing.assert_allclose(r.minutes_after["hospital"], [[40, 10]], rtol=1e-6)
    frame = r.to_frame()
    assert frame["facility"].tolist() == ["West", "East"]
    assert frame["switched"].tolist() == [1, 0]
    assert r.facility_frame()["people_after"].tolist() == [0, 150]
    r = run(g, fs, people((1.0, 1)), closed_facilities=["west", "east"])
    assert np.isinf(r.minutes_after["hospital"]).all()
    with pytest.raises(KeyError):
        run(g, fs, people((1.0, 1)), closed_facilities=["nowhere"])


def test_services_are_analyzed_separately():
    g = street()
    fs = facilities(("general", 0.0), ("station", 5.0, "fire_station"))
    r = run(g, fs, people((1.0, 1)))
    assert r.minutes_before["hospital"] == pytest.approx([10])
    assert r.minutes_before["fire_station"] == pytest.approx([40])
    assert r.direction == {"hospital": "to", "fire_station": "from"}
    assert r.to_frame()["service"].tolist() == list(fs.services)


def test_direction_matters_on_one_way_roads():
    # A one-way loop 0→1→2→0, five minutes a side.
    side = 5 * MINUTE
    g = make_graph(3, [(0, 1, side), (1, 2, side), (2, 0, side)],
                   [(35, -83), (35, -83 + STEP), (35 + STEP, -83)])
    f, p = facilities(("x", 0.0)), people((1.0, 1))
    assert run(g, f, p, direction="to").minutes_before["hospital"] == pytest.approx([10])
    assert run(g, f, p, direction="from").minutes_before["hospital"] == pytest.approx([5])
    assert run(g, f, p, direction={"hospital": "from"}).minutes_before["hospital"][0] < 6


def test_people_off_the_map_are_reported_not_dropped():
    g = street()
    far = services.Population.from_records([
        {"id": "near", "population": 10, "lat": 35, "lon": -83},
        {"id": "far", "population": 90, "lat": 36, "lon": -83}],
        source="T", date="2020")
    r = run(g, facilities(("general", 1.0)), far)
    assert r.to_frame()["status"].tolist() == ["counted", "off the map"]
    assert r.runs_frame()["people"].tolist() == [10]
    assert "90 people too far from any road" in r.summary()


def test_summary_says_what_it_should():
    g = street()
    r = run(g, facilities(("general", 0.5)), people((0.25, 300), (4.5, 700)),
            closed=edge_mask(g, (3, 4)), time_limits=[15])
    text = r.summary()
    for part in ("hospital: 1,000 people", "cut off: 700 (70.0%)", "within 15 minutes: 30.0%",
                 "Test", "not measured traffic"):
        assert part in text, part


def test_everyone_cut_off_still_summarizes():
    g = street()
    r = run(g, facilities(("general", 0.5)), people((2.0, 5)), closed=np.ones(g.edge_count, bool))
    assert "cut off: 5 (100.0%)" in r.summary()
    assert np.isnan(r.runs_frame()["time_ratio"][0])
    assert r.to_frame()["cut_off"].tolist() == [1]


# --- random runs ------------------------------------------------------------


def test_runs_use_the_same_draws_as_stochastic_fragility():
    g = street()
    p = np.full(g.edge_count, 0.3)
    r = run(g, facilities(("general", 0.5)), people((4.5, 1)), edge_probabilities=p, runs=40,
            seed=7)
    s, t, _ = road_arrays(g)
    draw = gravel.FailureSampler(g, p).draw
    for k in range(40):
        needed = draw(7 + k + 1)[(s < t) & (s < 5)]
        assert np.isinf(r.minutes_after["hospital"][k, 0]) == needed.any()


def test_same_seed_same_answer_at_any_thread_count():
    g = street(30)
    kw = dict(edge_probabilities=np.full(g.edge_count, 0.05), runs=32)
    args = g, facilities(("a", 3.2), ("b", 21.7)), people(*[(k + 0.4, 10) for k in range(29)])
    before = gravel.max_threads()
    try:
        results = []
        for threads in (1, 4):
            gravel.set_max_threads(threads)
            results.append(run(*args, **kw).minutes_after["hospital"])
    finally:
        gravel.set_max_threads(before)
    np.testing.assert_array_equal(*results)
    assert not np.array_equal(results[0], run(*args, **kw, seed=1).minutes_after["hospital"])


def test_certain_probabilities_need_one_run():
    g = street()
    r = run(g, facilities(("general", 0.5)), people((4.5, 1)),
            edge_probabilities=edge_mask(g, (2, 3)).astype(float))
    assert r.runs == 1 and np.isinf(r.minutes_after["hospital"]).all()


def test_unpaired_directions_can_fail_alone():
    g = street(3)
    args = g, facilities(("general", 0.0)), people((2.0, 1))
    p = np.full(g.edge_count, 0.5)
    alone = run(*args, edge_probabilities=p, runs=400, pair_directions=False)
    both = [np.isinf(run(*args, edge_probabilities=p, runs=400, direction=way,
                         pair_directions=False).minutes_after["hospital"]) for way in ("to", "from")]
    assert np.mean(both[0] != both[1]) > 0.2
    assert np.isinf(alone.minutes_after["hospital"]).mean() == pytest.approx(0.75, abs=0.07)


# --- against an independent all-pairs search --------------------------------


def _brute(graph, twins, weight, edge, along, sources, goals):
    """Minutes from each source place to each goal place, by Floyd–Warshall and cases."""
    s, t, _ = road_arrays(graph)
    n = graph.node_count
    d = np.full((n, n), np.inf)
    np.fill_diagonal(d, 0)
    np.minimum.at(d, (s, t), weight)
    for k in range(n):
        d = np.minimum(d, d[:, [k]] + d[[k], :])

    def ends(i):  # (junction, time to leave the place for it, time to arrive from it)
        e, x = edge[i], along[i]
        back = weight[twins[e]] if twins[e] >= 0 else np.inf

        def part(share, w):
            return share * w if share > 0 else 0.0

        return [(s[e], part(x, back), part(x, weight[e])),
                (t[e], part(1 - x, weight[e]), part(1 - x, back))]

    out = np.full((len(sources), len(goals)), np.inf)
    for a, i in enumerate(sources):
        for b, j in enumerate(goals):
            best = min(leave + d[u, v] + arrive
                       for u, leave, _ in ends(i) for v, _, arrive in ends(j))
            xi, xj, e, f = along[i], along[j], edge[i], edge[j]
            if f == twins[e] and twins[e] >= 0:
                f, xj = e, 1 - xj
            if e == f:
                w = weight[e] if xj > xi else weight[twins[e]] if twins[e] >= 0 else np.inf
                best = min(best, abs(xj - xi) * w if xj != xi else 0.0)
            out[a, b] = best
    return out


@pytest.mark.parametrize("seed", range(60))
def test_matches_an_independent_search_on_random_networks(seed):
    rng = np.random.default_rng(seed)
    n = int(rng.integers(3, 14))
    edges = []
    for _ in range(int(rng.integers(n, 3 * n))):
        u, v = rng.choice(n, 2, replace=False)
        w = float(rng.integers(1, 20))
        edges.append((u, v, w))
        if rng.random() < 0.7:  # the way back, sometimes at another speed
            edges.append((v, u, w if rng.random() < 0.7 else float(rng.integers(1, 20))))
    g = make_graph(n, edges, rng.random((n, 2)) + [35, -83])
    twins = gravel.FailureSampler(g, np.zeros(g.edge_count)).twins
    places = 9
    edge = rng.integers(0, g.edge_count, places)
    along = rng.choice([0.0, 0.25, 0.5, 0.5, 0.8, 1.0], places)
    groups = [np.array([0, 1, 2]), np.array([3, 4])]
    network = ServiceNetwork(g, twins, Attached(edge, along, np.zeros(places)), groups,
                             [False, True])
    wanted = np.arange(5, places)
    for _ in range(4):
        closed = rng.random(g.edge_count) < 0.15
        closed |= np.where(twins >= 0, closed[twins], False)
        slow = 1 + rng.random(g.edge_count) * 2
        shut = rng.random(places) < 0.2
        time, near = network.search(wanted, closed, slow, shut)
        weight = np.where(closed, np.inf, road_arrays(g)[2] * slow)
        for k, group in enumerate(groups):
            table = (_brute(g, twins, weight, edge, along, wanted, group) if k == 0
                     else _brute(g, twins, weight, edge, along, group, wanted).T)
            table[:, shut[group]] = np.inf
            np.testing.assert_allclose(time[k], table.min(axis=1), rtol=1e-9)
            for row, chosen in zip(table, near[k], strict=True):
                if np.isinf(row.min()):
                    assert chosen == -1
                else:
                    assert row[list(group).index(chosen)] == pytest.approx(row.min(), rel=1e-9)


# --- attaching places to roads ----------------------------------------------


def test_map_fragments_are_not_attached_to():
    # A 150-junction street, plus a separate 2-junction scrap right beside the place.
    edges = [e for i in range(149) for e in ((i, i + 1, 1.0), (i + 1, i, 1.0))]
    edges += [(150, 151, 1.0), (151, 150, 1.0)]
    coords = [(35.0, -83 + STEP * i) for i in range(150)]
    coords += [(35.0010, -83.0), (35.0010, -83.0 + STEP)]
    g = make_graph(152, edges, coords)
    assert usable_edges(g).sum() == 298
    hit = RoadSnapper(g).attach([35.0009], [-83 + STEP / 2], 500.0)
    s, t, _ = road_arrays(g)
    assert {s[hit.edge[0]], t[hit.edge[0]]} == {0, 1}
    assert hit.distance_m[0] == pytest.approx(100, abs=2)


def test_one_way_stub_is_not_attached_to():
    edges = [e for i in range(9) for e in ((i, i + 1, 1.0), (i + 1, i, 1.0))] + [(4, 10, 1.0)]
    g = make_graph(11, edges, [(35.0, -83 + STEP * i) for i in range(10)] + [(35.01, -82.96)])
    s, t, _ = road_arrays(g)
    assert not usable_edges(g)[(s == 4) & (t == 10)].any()
    assert usable_edges(g).sum() == 18


# --- warnings and errors ----------------------------------------------------


def test_warns_when_a_closer_facility_is_off_the_map():
    g = street()
    fs = facilities(("east", 5.0), ("over_the_line", -1.0))
    with pytest.warns(UserWarning, match="70 people live closer to a listed hospital"):
        r = services.access(g, fs, people((0.0, 70), (4.0, 30)))
    assert "Use a larger map" in r.summary()


@pytest.mark.parametrize("change, message", [
    ({"slowdown": 0.5}, "slowdown must be 1 or more"),
    ({"slowdown": np.inf}, "slowdown must be 1 or more"),
    ({"slowdown": np.nan}, "NaN"),
    ({"edge_probabilities": 1.5}, "between 0 and 1"),
    ({"edge_probabilities": np.nan}, "NaN"),
    ({"closed": 1.0}, "True/False"),
])
def test_bad_edge_values_are_refused(change, message):
    g = street()
    (name, value), = change.items()
    with pytest.raises(ValueError, match=message):
        run(g, facilities(("a", 0.5)), people((1, 1)), **{name: np.full(g.edge_count, value)})


@pytest.mark.parametrize("kw, message", [
    ({"closed": np.zeros(3, bool)}, "one value per directed edge"),
    ({"runs": 0}, "runs"),
    ({"time_limits": [0]}, "time_limits"),
    ({"direction": "sideways"}, "direction"),
    ({"direction": {"school": "to"}}, "school"),
])
def test_bad_options_are_refused(kw, message):
    with pytest.raises(ValueError, match=message):
        run(street(), facilities(("a", 0.5)), people((1, 1)), **kw)


def test_nothing_near_a_road_is_an_error():
    g = street()
    with pytest.raises(ValueError, match="no hospital is within"):
        run(g, facilities(("a", 500.0)), people((1, 1)))
    with pytest.raises(ValueError, match="nobody"):
        run(g, facilities(("a", 1.0)), people((500.0, 1)))
    bare = gravel.Graph.from_edges(2, [(0, 1, 1.0)])
    with pytest.raises(ValueError, match="no node coordinates"):
        run(bare, facilities(("a", 0.5)), people((1, 1)))


def test_weighted_quantile():
    v, w = np.array([1.0, 2.0, 3.0]), np.array([1.0, 1.0, 8.0])
    assert _weighted_quantile(v, w, 0.5) == 3
    assert _weighted_quantile(v, w, 0.1) == 1
    assert _weighted_quantile(v, np.array([1.0, 0, 0]), 0.9) == 1
    assert np.isnan(_weighted_quantile(v, np.zeros(3), 0.5))
