"""gravel.services.access, checked against hand arithmetic and an independent all-pairs search."""

import warnings

import numpy as np
import pytest

pd = pytest.importorskip("pandas")

import gravel  # noqa: E402
from gravel import services  # noqa: E402
from gravel.services._access import _share, _weighted_quantile  # noqa: E402
from gravel.services._network import (  # noqa: E402
    Attached,
    RoadClosures,
    RoadSnapper,
    ServiceNetwork,
    road_arrays,
    road_ids,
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


@pytest.mark.parametrize("at, roads", [(0.5, [(0, 1)]), (0.0, [(0, 1)]), (2.0, [(1, 2), (2, 3)])])
@pytest.mark.parametrize("direction", ["to", "from"])
def test_people_at_a_facility_are_cut_off_only_if_it_stops_operating(at, roads, direction):
    g = street()
    fs, who = facilities(("same", at), ("far", 5.0)), people((at, 10), (4.0, 10))
    flood = {"closed": edge_mask(g, *roads), "direction": direction}
    r = run(g, fs, who, **flood)
    assert r.minutes_before["hospital"].tolist() == pytest.approx([0, 10])
    assert r.minutes_after["hospital"][0].tolist() == pytest.approx([0, 10])
    assert r.runs_frame()["cut_off"].tolist() == [0]
    assert r.to_frame()["switched"].tolist() == [0, 0]
    r = run(g, fs, who, **flood, closed_facilities="same")
    assert r.minutes_after["hospital"][0].tolist() == pytest.approx([np.inf, 10])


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
    for part in ("hospital: 1,000 people", "cut off: 700 (70.0%)", "within 15 minutes: 30.0% before, 30.0% after; "
                 "farther or cut off: 700 people before, 700 after",
                 "Of 5 road links: 1 closed.",
                 "Test", "not measured traffic"):
        assert part in text, part


def test_summary_says_how_often_anyone_is_cut_off():
    # 700 people beyond a bridge that may close: every run cuts off all of them or nobody.
    g, who = street(), people((0.25, 300), (4.5, 700))
    r = run(g, facilities(("general", 0.5)), who, edge_probabilities={(3, 4): 0.3}, runs=200)
    cut = r.runs_frame()["cut_off"]
    assert set(cut) == {0, 700}
    share = (cut > 0).mean()
    assert f"anyone cut off: in {share:.0%} of runs, and then 700 people on average" in r.summary()
    # Not said when every run is alike.
    for chance in (0.3, 0.0):
        same = run(g, facilities(("general", 0.5)), who, edge_probabilities={(0, 1): chance},
                   closed=[(3, 4)] if chance else None, runs=20)
        cut = same.runs_frame()["cut_off"]
        assert ("anyone cut off" in same.summary()) == (0 < (cut > 0).mean() < 1)


@pytest.mark.parametrize("value, text", [(0.004, "under 1%"), (0.01, "1%"), (0.31, "31%"),
                                         (0.99, "99%"), (0.996, "over 99%")])
def test_shares_are_never_rounded_to_none_or_all(value, text):
    assert _share(value) == text


def test_the_scenario_counts_a_road_once():
    g = street()
    who = facilities(("a", 0.5)), people((1, 1))
    r = run(g, *who, slowdown={(1, 2): 3, (2, 3): 2, (3, 4): 2}, edge_probabilities={(4, 5): 0.3})
    assert r.scenario == ("Of 5 road links: 1 at risk of closing, 3 slowed.",)
    # One direction is enough to count, and two roads side by side are two.
    s, t, _ = road_arrays(g)
    assert run(g, *who, closed=(s == 3) & (t == 4)).scenario == ("Of 5 road links: 1 closed.",)
    double = make_graph(2, [(0, 1, 60), (1, 0, 60), (0, 1, 90), (1, 0, 90)],
                        [(35.0, -83.0), (35.0, -83.0 + STEP)])
    assert run(double, facilities(("a", 0.0)), people((1, 1)), closed=[(0, 1)]).scenario == (
        "Of 2 road links: 2 closed.",)


def test_everyone_cut_off_still_summarizes():
    g = street()
    r = run(g, facilities(("general", 0.5)), people((2.0, 5)), closed=np.ones(g.edge_count, bool))
    assert "cut off: 5 (100.0%)" in r.summary()
    assert np.isnan(r.runs_frame()["time_ratio"][0])
    assert r.to_frame()["cut_off"].tolist() == [1]


# --- random runs ------------------------------------------------------------


def twins_of(graph):
    zero = np.zeros(graph.edge_count)
    return np.asarray(gravel.FailureSampler(graph, zero, pair_directions=True).twins)


def cut_off(graph, chance, at=4.5, runs=3000, **kw):
    r = run(graph, facilities(("general", 0.0)), people((at, 1)), edge_probabilities=chance,
            runs=runs, **kw)
    return np.isinf(r.minutes_after["hospital"][:, 0])


@pytest.mark.parametrize("pieces", [5, 60])
def test_a_road_closes_as_often_however_finely_it_is_drawn(pieces):
    n = pieces + 1
    edges = [e for i in range(pieces) for e in ((i, i + 1, 60.0), (i + 1, i, 60.0))]
    g = make_graph(n, edges, [(35.0, -83.0 + STEP * 5 * i / pieces) for i in range(n)])
    assert cut_off(g, np.full(g.edge_count, 0.3)).mean() == pytest.approx(0.3, abs=0.03)


def test_roads_named_by_their_ends_close_on_their_own():
    # Three blocks in a row, with nothing else at the junctions between them.
    g, pairs = street(4), [(0, 1), (1, 2), (2, 3)]
    named = dict(zip(pairs, (0.5, 0.2, 0.4), strict=True))
    array = sum(edge_mask(g, pair, value=p, default=0.0) for pair, p in named.items())
    alone, together = 1 - 0.5 * 0.8 * 0.6, 0.5
    for chance, kw, share in ((named, {}, alone), (array, {}, together),
                              (named, {"whole_roads": True}, together),
                              (array, {"whole_roads": False}, alone)):
        assert cut_off(g, chance, at=3, runs=8000, **kw).mean() == pytest.approx(share, abs=0.02)
    # Naming the roads is just another way to write the array.
    np.testing.assert_array_equal(cut_off(g, named, at=3), cut_off(g, array, at=3, whole_roads=False))
    np.testing.assert_array_equal(cut_off(g, named, at=3, whole_roads=True), cut_off(g, array, at=3))


def test_the_summary_says_when_links_close_together():
    g = street(4)
    who = facilities(("a", 0)), people((3, 1))
    chance = {(0, 1): 0.5, (1, 2): 0.5}
    line = ("Those at risk make up 1 road from junction to junction. Links of one road at equal risk "
            "close together.")
    assert run(g, *who, edge_probabilities=chance, whole_roads=True).scenario == (
        "Of 3 road links: 2 at risk of closing.", line)
    assert len(run(g, *who, edge_probabilities=chance).scenario) == 1
    # One link at risk, or nothing left to chance: there is nothing to say.
    for sure in ({(0, 1): 0.5}, {(0, 1): 1, (1, 2): 1}):
        assert len(run(g, *who, edge_probabilities=sure, whole_roads=True).scenario) == 1


def test_a_junction_starts_a_new_road():
    # The same street with a side road at junction 2: now two roads, each closing on its own.
    edges = [e for i in range(5) for e in ((i, i + 1, 600.0), (i + 1, i, 600.0))]
    edges += [(2, 6, 600.0), (6, 2, 600.0)]
    g = make_graph(7, edges, [(35.0, -83.0 + STEP * i) for i in range(6)]
                   + [(35.0 + STEP, -83.0 + STEP * 2)])
    assert len(np.unique(road_ids(g, twins_of(g)))) == 3
    closed = cut_off(g, np.full(g.edge_count, 0.3))
    assert closed.mean() == pytest.approx(1 - 0.7**2, abs=0.03)


def test_pieces_of_a_road_keep_their_own_probability():
    g = street()
    chance = edge_mask(g, (1, 2), value=0.6, default=0.2)
    chance[edge_mask(g, (3, 4))] = 0.0  # a bridge
    closures = RoadClosures(g, twins_of(g), chance)
    drawn = np.array([closures.draw(3, k) for k in range(4000)])
    np.testing.assert_allclose(drawn.mean(axis=0), chance, atol=0.03)
    risky, mild, bridge = edge_mask(g, (1, 2)), edge_mask(g, (0, 1), (2, 3)), chance == 0
    assert not drawn[:, bridge].any()
    # Whenever the milder pieces close, so does the riskier one.
    assert drawn[drawn[:, mild].any(axis=1)][:, risky].all()


def test_raising_a_probability_only_closes_more():
    rng = np.random.default_rng(0)
    s, t = rng.integers(0, 40, (2, 90))
    edges = [e for u, v in zip(s, t, strict=True) if u != v for e in ((u, v, 1.0), (v, u, 1.0))]
    g = make_graph(40, edges, rng.random((40, 2)))
    low = rng.random(g.edge_count) * (rng.random(g.edge_count) < 0.5)
    high = np.clip(low + 0.2, 0, 1)
    twins = twins_of(g)
    a, b = RoadClosures(g, twins, low), RoadClosures(g, twins, high)
    assert all((a.draw(9, k) <= b.draw(9, k)).all() for k in range(50))


def _roads_by_walking(graph, twins, pair):
    """The same numbering by a plain search over edges, for comparison."""
    s, t, _ = road_arrays(graph)
    m = len(s)
    touching = [set() for _ in range(graph.node_count)]
    ends = [0] * graph.node_count
    for e in range(m):
        piece = min(e, twins[e]) if twins[e] >= 0 else e
        if piece == e:
            ends[s[e]] += 1
            ends[t[e]] += 1
        touching[s[e]].add(e)
    links = [set() for _ in range(m)]
    for e in range(m):
        if ends[t[e]] == 2:
            for f in touching[t[e]] - {e, twins[e]}:
                links[e].add(f)
                links[f].add(e)
        if pair and twins[e] >= 0:
            links[e].add(int(twins[e]))
    out = [-1] * m
    for e in range(m):
        if out[e] < 0:
            out[e], todo = e, [e]
            while todo:
                for f in links[todo.pop()]:
                    if out[f] < 0:
                        out[f] = e
                        todo.append(f)
    return np.unique(out, return_inverse=True)[1]


@pytest.mark.parametrize("pair", [True, False])
def test_road_numbers_match_a_plain_search(pair):
    rng = np.random.default_rng(11)
    for _ in range(150):
        # Sparse, so many junctions join only two pieces, with loops, one-way and parallel roads.
        n = int(rng.integers(2, 25))
        edges = []
        for _ in range(int(rng.integers(1, 2 * n))):
            u, v = rng.integers(0, n, 2)
            w = float(rng.integers(1, 5))
            edges.append((u, v, w))
            if rng.random() < 0.7:
                edges.append((v, u, w))
        g = make_graph(n, edges, rng.random((n, 2)) * 0.1 + [35, -83])
        twins = twins_of(g)
        np.testing.assert_array_equal(road_ids(g, twins, pair), _roads_by_walking(g, twins, pair))


def test_parallel_roads_close_separately():
    g = make_graph(4, [(0, 1, 60.0), (1, 0, 60.0), (1, 2, 60.0), (2, 1, 60.0), (1, 2, 90.0),
                       (2, 1, 90.0), (2, 3, 60.0), (3, 2, 60.0)],
                   [(35.0, -83.0 + STEP * i) for i in range(4)])
    assert len(np.unique(road_ids(g, twins_of(g)))) == 4


def test_a_negative_seed_is_refused():
    with pytest.raises(ValueError, match="seed"):
        run(street(), facilities(("a", 0.0)), people((1.0, 1)), seed=-1)


def test_people_may_be_farther_from_a_road_than_facilities():
    g = street()
    north = 1000 / 111_195  # about 1 km
    remote = services.Population.from_records(
        [{"id": "p", "population": 7, "lat": 35 + north, "lon": -83 + STEP}],
        source="T", date="2020")
    r = run(g, facilities(("general", 0.0)), remote)
    assert r.to_frame()["status"].tolist() == ["counted"]
    assert "7 people are placed more than 500 m from a road" in r.summary()
    assert "from a road" not in run(g, facilities(("general", 0.0)), people((1.0, 7))).summary()
    with pytest.raises(ValueError, match="nobody"):
        run(g, facilities(("general", 0.0)), remote, max_snap_m=900)
    clinic = services.Facilities.from_records([
        {"id": "c", "service": "clinic", "name": "C", "lat": 35 + north, "lon": -83,
         "source": "T", "date": "2024-01-01"}])
    with pytest.raises(ValueError, match="no clinic is within 500 m"):
        run(g, clinic, people((1.0, 1)))
    assert run(g, clinic, people((1.0, 1)), max_facility_snap_m=1100).runs == 1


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
    assert np.isinf(alone.minutes_after["hospital"]).mean() == pytest.approx(0.5, abs=0.07)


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
    # A 300-junction street, plus a separate 2-junction scrap right beside the place.
    edges = [e for i in range(299) for e in ((i, i + 1, 1.0), (i + 1, i, 1.0))]
    edges += [(300, 301, 1.0), (301, 300, 1.0)]
    coords = [(35.0, -83 + STEP * i) for i in range(300)]
    coords += [(35.0010, -83.0), (35.0010, -83.0 + STEP)]
    g = make_graph(302, edges, coords)
    assert usable_edges(g).sum() == 598
    hit = RoadSnapper(g).attach([35.0009], [-83 + STEP / 2], 500.0)
    s, t, _ = road_arrays(g)
    assert {s[hit.edge[0]], t[hit.edge[0]]} == {0, 1}
    assert hit.distance_m[0] == pytest.approx(100, abs=2)


@pytest.mark.parametrize("gap_km", [0.1, 1, 5])
@pytest.mark.parametrize("south, north", [(10, 2), (10, 9), (3, 60), (10, 150)])
def test_a_small_network_keeps_its_separate_pieces(south, north, gap_km):
    # Two banks of a river with no bridge. The clinic is on the south bank.
    banks = [range(south), range(south, south + north)]
    edges = [e for bank in banks for i in bank[:-1]
             for e in ((i, i + 1, MINUTE), (i + 1, i, MINUTE))]
    coords = [(35.0 + gap_km / 111.2 * side, -83 + STEP * i)
              for side, bank in enumerate(banks) for i in range(len(bank))]
    g = make_graph(south + north, edges, coords)
    who = services.Population.from_records([
        {"id": name, "population": count, "lat": coords[at][0], "lon": coords[at][1]}
        for name, count, at in (("south", 100, 1), ("north", 200, south + 1))],
        source="T", date="2020")
    r = run(g, facilities(("clinic", 0)), who, closed=[(0, 1)])
    table = r.to_frame()
    assert table["status"].tolist() == ["counted", "already unreachable"]
    assert table["snap_m"].tolist() == [0, 0]
    assert r.runs_frame()[["people", "cut_off"]].iloc[0].tolist() == [100, 100]
    assert "not counted: 200 with no route even before" in r.summary()
    ranked = services.rank_roads(g, facilities(("clinic", 0)), who).to_frame()
    assert ranked["cut_off"].max() == 100


@pytest.mark.parametrize("one_way", [False, True])
def test_a_place_at_a_junction_is_there_even_if_a_road_is_drawn_through_it(one_way):
    # A bypass from 0 to 2 is drawn straight over junction 1, which has its own road to 0.
    roads = [(0, 1, 300.0), (1, 0, 300.0), (0, 2, 1200.0), (2, 0, 1200.0)]
    g = make_graph(3, [r for r in roads if not one_way or r[0] == 0],
                   [(35.0, -83.0 + STEP * i) for i in range(3)])
    who, way = people((1, 10), (0.5, 10)), {"direction": "from"}
    r = run(g, facilities(("a", 0)), who, **way)
    assert r.minutes_before["hospital"].tolist() == pytest.approx([5, 2.5])
    r = run(g, facilities(("a", 0)), who, closed=[(0, 1)], **way)
    assert np.isinf(r.minutes_after["hospital"][0, 0])
    assert run(g, facilities(("a", 0)), who, closed=[(0, 2)], **way).runs_frame()["cut_off"][0] == 0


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
    with pytest.warns(UserWarning, match="70 people live closer to one of them"):
        r = services.access(g, fs, people((0.0, 70), (4.0, 30)))
    assert "1 of the 2 facilities listed as hospital were not used: 1 outside this" in r.summary()
    assert "use a larger map" in r.summary()


def test_facilities_that_were_not_used_are_always_mentioned():
    # "far" has its longitude's minus sign missing; "lane" is mid-map but 600 m from the road.
    rows = [{"id": i, "service": "hospital", "lat": lat, "lon": lon, "source": "T", "date": 2024}
            for i, lat, lon in (("a", 35.0, -82.99), ("far", 35.0, 82.98), ("lane", 35.0054, -82.97))]
    fs = services.Facilities.from_records(rows)
    edges = [e for i in range(6) for e in ((i, i + 1, 600), (i + 1, i, 600))]
    g = make_graph(7, edges, [(35.0, -83.0 + STEP * i) for i in range(6)] + [(35.03, -82.95)])
    r = run(g, fs, people((1, 10), (1.5, 10)), closed_facilities="far")
    assert ("2 of the 3 facilities listed as hospital were not used: 1 outside this road map and 1 "
            "more than 500 m from a road on it.") in r.summary()
    assert "Facilities closed: far." in r.summary()
    assert "closing far changes nothing" in r.summary()
    # A point on the other side of the world does not vouch for the surroundings.
    assert "live closer to the edge of the map" in r.summary()
    r = run(g, fs, people((4, 10)))
    assert "10 people live closer to one of them" in r.summary()
    unused = next(note for note in r.notes if "not used" in note)
    assert "raise max_facility_snap_m" in unused and "larger map" not in unused
    r = run(g, fs, people((4, 10)), max_facility_snap_m=1000)
    assert "facilities placed more than 500 m from a road: 1." in r.summary()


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
    ({"time_limits": [np.inf]}, "time_limits"),
    ({"time_limits": "15"}, "time_limits"),
    ({"direction": "sideways"}, "direction"),
    ({"direction": {"school": "to"}}, "school"),
])
def test_bad_options_are_refused(kw, message):
    with pytest.raises(ValueError, match=message):
        run(street(), facilities(("a", 0.5)), people((1, 1)), **kw)


def test_one_facility_or_limit_may_be_given_bare():
    g, fs, who = street(), facilities(("1", 0.0), ("2", 1.0), ("12", 5.0)), people((5, 10))
    r = run(g, fs, who, closed_facilities="12", time_limits=45)
    assert r.time_limits == (45.0,)
    assert r.minutes_after["hospital"][0, 0] == pytest.approx(40)  # to "2", which stays open


@pytest.mark.parametrize("bad, message", [
    ([-1.0], "negative or missing travel time: 1"), ([np.nan], "negative or missing travel time: 1"),
    ([-1.0, -1.0], "negative or missing travel time: 2"),
])
def test_bad_road_times_are_refused(bad, message):
    source, target, weight = (np.array(v) for v in street().to_coo())
    weight[:len(bad)] = bad
    g = make_graph(6, list(zip(source, target, weight, strict=True)),
                   street().node_coordinates())
    with pytest.raises(ValueError, match=message):
        run(g, facilities(("a", 0.5)), people((1, 1)))


def test_wrong_kinds_of_argument_are_named():
    g, fs, who = street(), facilities(("a", 0.5)), people((1, 1))
    with pytest.raises(TypeError, match="graph must be a Graph, not tuple; pass the first item"):
        run((g, None), fs, who)
    with pytest.raises(TypeError, match="facilities must be a Facilities, not Population"):
        run(g, who, fs)


@pytest.mark.parametrize("minutes, warned", [(1.0, False), (1 / 60, True), (60.0, True)])
def test_warns_when_road_times_are_not_seconds(minutes, warned):
    # Blocks are 911 m: 55 km/h, then the same roads in minutes, then far too slow.
    r = run(street(minutes=minutes), facilities(("a", 0.5)), people((1, 1)))
    assert ("Check their units" in r.summary()) == warned


def test_a_hazard_that_touches_nothing_is_mentioned():
    g = street()
    r = run(g, facilities(("a", 0.5)), people((1, 1)), edge_probabilities=np.zeros(g.edge_count),
            closed=edge_mask(g, (3, 4)))
    assert "Of 5 road links: 1 closed, 0 at risk of closing." in r.summary()
    assert "edge_probabilities did not affect any road" in r.summary()


def test_service_names_are_matched_loosely():
    r = run(street(), facilities(("a", 0.5, "Fire Station"), ("b", 0.5, "fire_station")),
            people((1, 1)))
    assert r.direction == {"Fire Station": "from", "fire_station": "from"}
    assert "'Fire Station' and 'fire_station' are treated as different services" in r.summary()


def test_summary_without_a_travel_time_ratio():
    r = run(street(), facilities(("a", 0.5)), people((0.5, 10)))
    assert "nan" not in r.summary() and "0 at worst\n" in r.summary()


def test_both_directions_take_the_larger_probability():
    g = street()
    source, target, _ = road_arrays(g)
    chance = np.where((source == 1) & (target == 2), 0.6, 0.0)
    twins = np.asarray(gravel.FailureSampler(g, chance).twins)
    draws = np.array([RoadClosures(g, twins, chance).draw(1, r) for r in range(400)])
    out, back = np.flatnonzero(chance)[0], twins[np.flatnonzero(chance)[0]]
    assert (draws[:, out] == draws[:, back]).all()
    assert draws[:, out].mean() == pytest.approx(0.6, abs=0.08)
    alone = np.array([RoadClosures(g, twins, chance, False).draw(1, r) for r in range(50)])
    assert not alone[:, back].any()


def test_parallel_roads_that_take_equally_long_keep_their_own_risk():
    # Road A (at risk) is listed first one way and last the other; road B is safe.
    coords = [(35.0, -83.0 + STEP * i) for i in range(4)]
    edges = [(0, 1, 60), (1, 0, 60), (1, 2, 60), (1, 2, 60), (2, 1, 60), (2, 1, 60), (2, 3, 60),
             (3, 2, 60)]
    g = make_graph(4, edges, coords)
    source, target, _ = road_arrays(g)
    chance = np.zeros(8)
    chance[np.flatnonzero((source == 1) & (target == 2))[0]] = 0.5
    chance[np.flatnonzero((source == 2) & (target == 1))[1]] = 0.5
    r = run(g, facilities(("a", 0.0)), people((3, 10)), edge_probabilities=chance, runs=200)
    assert r.to_frame()["cut_off"].tolist() == [0.0]
    # With road A closed for certain, someone who lives on it is cut off.
    middle = services.Population.from_records(
        [{"lat": 35.0, "lon": -83.0 + 1.5 * STEP, "population": 1}], source="T", date=2020)
    r = run(g, facilities(("a", 0.0)), middle, closed=chance > 0)
    assert r.to_frame()["cut_off"].tolist() == [1.0]


def test_too_many_runs_to_hold_is_an_error():
    g = street()
    with pytest.raises(ValueError, match="would need .* GB; use fewer runs"):
        run(g, facilities(("a", 0.5)), people((1, 1)), runs=10**10,
            edge_probabilities=np.full(g.edge_count, 0.5))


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
