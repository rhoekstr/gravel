"""Roads named by their ends, and roads ranked by the people who lose a service."""

import warnings

import numpy as np
import pytest

pd = pytest.importorskip("pandas")

import gravel  # noqa: E402
from gravel import services  # noqa: E402
from gravel.services._access import _edge_array  # noqa: E402
from gravel.services._network import road_arrays  # noqa: E402

STEP = 0.01  # degrees between junctions


def make_graph(n, edges, coords):
    s, t, w = (np.array(x) for x in zip(*edges, strict=True))
    return gravel.Graph.from_coo(n, s.astype(np.uint32), t.astype(np.uint32), w.astype(float),
                                 np.asarray(coords, float))


def two_way(*roads):
    return [e for a, b, w in roads for e in ((a, b, w), (b, a, w))]


def street(n=6, minutes=10.0):
    return make_graph(n, two_way(*((i, i + 1, minutes * 60) for i in range(n - 1))),
                      [(35.0, -83.0 + STEP * i) for i in range(n)])


def facilities(*rows):
    return services.Facilities.from_records([
        {"id": i, "service": service, "name": i.title(), "lat": lat, "lon": lon,
         "source": "Test", "date": "2024-01-01"} for i, service, lat, lon in rows])


def people(*rows):
    return services.Population.from_records([
        {"id": f"p{i}", "population": count, "lat": lat, "lon": lon}
        for i, (lat, lon, count) in enumerate(rows)], source="Test", date="2020-04-01")


def on_street(at):
    return 35.0, -83.0 + STEP * at


def quiet(call, *args, **kw):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        return call(*args, **kw)


def simple():
    return (street(), facilities(("general", "hospital", *on_street(0))),
            people((*on_street(2), 100), (*on_street(5), 700)))


# --- roads named by their ends ----------------------------------------------


@pytest.mark.parametrize("closed", [
    [(3, 4)], [(4, 3)], {(3, 4)}, ((3, 4),), np.array([[3, 4]]), [[3, 4], [4, 3]],
    {(3, 4): True},
])
def test_a_closed_road_can_be_named_by_its_ends(closed):
    g, where, who = simple()
    r = quiet(services.access, g, where, who, closed=closed)
    assert np.isinf(r.minutes_after["hospital"][0]).tolist() == [False, True]
    assert r.scenario == ("Of 5 road links: 1 closed.",)
    both = _edge_array(closed, g, "closed", False, True)
    assert sorted(zip(*(a[both] for a in road_arrays(g)[:2]), strict=True)) == [(3, 4), (4, 3)]


def test_probabilities_and_slowdowns_can_be_named_too():
    g, where, who = simple()
    r = quiet(services.access, g, where, who, slowdown={(1, 0): 3}, closed=[])
    np.testing.assert_allclose(r.minutes_after["hospital"][0], [40, 70])
    r = quiet(services.access, g, where, who, edge_probabilities={(3, 4): 1, (0, 1): 0})
    assert np.isinf(r.minutes_after["hospital"][0]).tolist() == [False, True]
    s, t, _ = road_arrays(g)
    mask = np.where(((s == 3) & (t == 4)) | ((s == 4) & (t == 3)), 0.4, 0.0)
    a = quiet(services.access, g, where, who, edge_probabilities={(3, 4): 0.4}, runs=50)
    b = quiet(services.access, g, where, who, edge_probabilities=mask, runs=50, whole_roads=False)
    np.testing.assert_array_equal(a.minutes_after["hospital"], b.minutes_after["hospital"])


def test_one_direction_only():
    g, where, who = simple()
    # Traffic toward the hospital runs from 1 to 0.
    away = quiet(services.access, g, where, who, closed=[(0, 1)], pair_directions=False)
    toward = quiet(services.access, g, where, who, closed=[(1, 0)], pair_directions=False)
    assert np.isfinite(away.minutes_after["hospital"]).all()
    assert np.isinf(toward.minutes_after["hospital"]).all()
    # Each direction may be given its own value.
    r = quiet(services.access, g, where, who, slowdown={(0, 1): 5, (1, 0): 2})
    np.testing.assert_allclose(r.minutes_after["hospital"][0], [30, 60])


def test_every_road_between_two_points_is_named_at_once():
    g = make_graph(2, two_way((0, 1, 60), (0, 1, 90)), [on_street(0), on_street(1)])
    r = quiet(services.access, g, facilities(("a", "hospital", *on_street(0))),
              people((*on_street(1), 5)), closed=[(0, 1)])
    assert np.isinf(r.minutes_after["hospital"]).all()


@pytest.mark.parametrize("change, message", [
    ({"closed": [(3, 5)]}, r"closed: no road on this map joins \(3, 5\)$"),
    ({"closed": [(0, 1), (3, 99), (-1, 2)]}, r"joins \(3, 99\), \(-1, 2\)$"),
    ({"closed": [(0, 2)] * 7}, "and 2 more"),
    ({"closed": [(0, 1, 2)]}, "two ends"),
    ({"closed": [(0, 1), (2,)]}, "two ends"),
    ({"closed": [(0.5, 1.0)]}, "two ends"),
    ({"closed": (3, 4)}, r"closed=\[\(10, 12\)\]"),
    ({"slowdown": [2.0]}, r"slowdown=\{\(10, 12\): 2\}"),
    ({"edge_probabilities": {(0, 1): 1.5}}, "between 0 and 1"),
    ({"edge_probabilities": {(0, 1): "high"}}, "must be a number"),
    ({"edge_probabilities": {3: 0.5}}, "two ends"),
    ({"slowdown": {(0, 1): 0.5}}, "1 or more"),
    ({"edge_probabilities": {(3, 4): [1]}}, "must be a number"),
    ({"slowdown": {(0, 1): 2, (1, 2): [2, 3]}}, "must be a number"),
    ({"closed": {(3, 4): 1}}, "True/False"),
    ({"closed": np.zeros((10, 1), bool)}, r"got shape \(10, 1\)"),
    ({"slowdown": {(0, 9): 2}}, r"slowdown: no road on this map joins \(0, 9\)"),
])
def test_roads_that_are_not_there_are_refused(change, message):
    g, where, who = simple()
    with pytest.raises(ValueError, match=message):
        quiet(services.access, g, where, who, **change)


# --- ranking ----------------------------------------------------------------


def test_ranking_by_hand():
    # A square 0-1-2-3 with a dead end 3-4. Hospital at 0, 10 people at 2, 500 at 4.
    g = make_graph(5, two_way((0, 1, 60), (1, 2, 60), (2, 3, 60), (3, 0, 180), (3, 4, 60)),
                   [(35.0, -83.0), (35.0, -82.99), (35.01, -82.99), (35.01, -83.0),
                    (35.02, -83.0)])
    r = quiet(services.rank_roads, g, facilities(("general", "hospital", 35.0, -83.0)),
              people((35.01, -82.99, 10), (35.02, -83.0, 500)))
    t = r.to_frame()
    assert [{a, b} for a, b in zip(t["source"], t["target"], strict=True)][0] == {3, 4}
    top = t.iloc[0]
    assert (top["cut_off"], top["delayed"], top["person_minutes"]) == (500, 0, 0)
    # Without 0-1 or 1-2, the ten go 2-3-0 in 4 minutes, not 2. The 500 take 4 either way.
    ends = {frozenset(p): i for i, p in enumerate(zip(t["source"], t["target"], strict=True))}
    for pair in ({0, 1}, {1, 2}):
        row = t.iloc[ends[frozenset(pair)]]
        assert (row["cut_off"], row["delayed"]) == (0, 10)
        assert row["minutes_added"] == pytest.approx(2) and row["person_minutes"] == 20
    assert len(t) == 3  # no one is worse off without the others
    assert r.roads == 5 and r.people == {"hospital": 510}
    assert ": 500 people (98.0%) in 1 place" in r.summary()
    assert "make trips longer: 2" in r.summary()
    assert ": 10 people take 2.0 minutes longer" in r.summary()
    assert repr(r) == "<RoadRanking: hospital; 3 of 5 roads matter>"


def random_case(seed):
    """A small random network with one-way streets, dead ends, chains and parallel roads."""
    rng = np.random.default_rng(seed)
    side = 5
    n = side * side
    coords = [(35.0 + STEP * (i // side), -83.0 + STEP * (i % side)) for i in range(n)]
    edges = []
    for i in range(n):
        for j in ([i + 1] if i % side < side - 1 else []) + ([i + side] if i + side < n else []):
            if rng.random() < 0.72:
                w = 60.0 * rng.integers(1, 5)
                edges += [(i, j, w)] if rng.random() < 0.12 else two_way((i, j, w))
                if rng.random() < 0.08:
                    edges += two_way((i, j, w + 60 * rng.integers(0, 2)))
    graph = make_graph(n, edges, coords)

    def spots(count):
        # At junctions and partway along roads.
        s, t, _ = road_arrays(graph)
        at = np.asarray(coords)
        e = rng.integers(0, len(s), count)
        along = np.where(rng.random(count) < 0.5, 0.0, rng.random(count))[:, None]
        return at[s[e]] * (1 - along) + at[t[e]] * along

    fs = facilities(*((f"f{k}", ("hospital", "fire_station")[k % 2], *p)
                      for k, p in enumerate(spots(5))))
    who = people(*((*p, int(rng.integers(0, 50))) for p in spots(25)))
    return graph, fs, who


@pytest.mark.parametrize("whole_roads", [False, True])
@pytest.mark.parametrize("seed", range(12))
def test_ranking_matches_closing_every_road_in_turn(seed, whole_roads):
    graph, fs, who = random_case(seed)
    ranking = quiet(services.rank_roads, graph, fs, who, whole_roads=whole_roads)
    table = ranking.to_frame().set_index(["service", "road"])
    weight = who.table["population"].to_numpy(float)
    masks = [ranking.closed(road) for road in range(ranking.roads)]
    assert (np.sum(masks, axis=0) == 1).all()  # every edge is in exactly one road
    assert f"{len(set(ranking.to_frame()['road']))} of {ranking.roads} roads" in repr(ranking)
    for road, mask in enumerate(masks):
        r = quiet(services.access, graph, fs, who, closed=mask)
        for service in fs.services:
            before, after = r.minutes_before[service], r.minutes_after[service][0]
            had = np.isfinite(before)
            assert ranking.people[service] == weight[had].sum()
            lost = weight[had & np.isinf(after)].sum()
            added = np.where(had & np.isfinite(after), after - np.where(had, before, 0), 0)
            late = added > 1e-6
            if (service, road) not in table.index:
                assert lost == 0 and weight[late].sum() == 0
                continue
            row = table.loc[(service, road)]
            assert row["places_cut_off"] == (had & np.isinf(after) & (weight > 0)).sum()
            assert row["cut_off"] == lost and row["delayed"] == weight[late].sum()
            assert row["person_minutes"] == pytest.approx(weight @ added)


def test_ranking_matches_when_parallel_roads_are_uneven():
    # Two of the three edges take 300 one way, and the only one the other way takes 600.
    g = make_graph(2, [(0, 1, 600), (1, 0, 300), (1, 0, 300)], [on_street(0), on_street(1)])
    where, who = facilities(("a", "hospital", *on_street(0))), people((*on_street(0.5), 100))
    ranking = quiet(services.rank_roads, g, where, who)
    cut_off = ranking.to_frame().set_index("road")["cut_off"].to_dict()
    for road in range(ranking.roads):
        r = quiet(services.access, g, where, who, closed=ranking.closed(road))
        assert r.runs_frame()["cut_off"][0] == cut_off.get(road, 0)
        assert r.minutes_before["hospital"][0] == pytest.approx(2.5)


def test_summary_shows_delays_on_a_road_that_also_cuts_someone_off():
    # One person lives along 0-1; 90,000 at 1 can go the long way, by 2.
    g = make_graph(3, two_way((0, 1, 600), (0, 2, 1800), (1, 2, 600)),
                   [on_street(0), on_street(1), (35.01, -83.0)])
    text = quiet(services.rank_roads, g, facilities(("a", "hospital", *on_street(0))),
                 people((*on_street(0.5), 1), (*on_street(1), 90_000))).summary()
    assert "1 people (0.0%) in 1 place" in text
    assert "90,000 people take 30.0 minutes longer" in text


def test_pair_directions_may_be_a_number():
    g, where, who = simple()
    for flag in (1, np.True_):
        r = quiet(services.access, g, where, who, closed=[(3, 4)], pair_directions=flag)
        assert "1 closed" in r.scenario[0]
        assert _edge_array([(3, 4)], g, "closed", False, flag).sum() == 2
    r = quiet(services.access, g, where, who, closed=[(3, 4)], pair_directions=0)
    assert "1 closed" in r.scenario[0]
    assert _edge_array([(3, 4)], g, "closed", False, 0).sum() == 1


def test_whole_roads_join_the_pieces_between_junctions():
    g, where, who = simple()
    pieces = quiet(services.rank_roads, g, where, who)
    whole = quiet(services.rank_roads, g, where, who, whole_roads=True)
    assert (pieces.roads, whole.roads) == (5, 1)
    row = whole.to_frame().iloc[0]
    assert row["cut_off"] == 800 and {row["source"], row["target"]} == {2, 3}  # the middle piece
    assert whole.closed(0).all()
    s, t, _ = road_arrays(g)
    assert (s[row["edge"]], t[row["edge"]]) == (row["source"], row["target"])
    assert row["lat"] == pytest.approx(35.0) and row["lon"] == pytest.approx(-83.0 + 2.5 * STEP)


def test_ranking_order_is_people_cut_off_then_time_added():
    graph, fs, who = random_case(3)
    t = quiet(services.rank_roads, graph, fs, who).to_frame()
    assert list(t["service"].unique()) == list(fs.services)
    for _, rows in t.groupby("service"):
        keys = list(zip(-rows["cut_off"], -rows["person_minutes"], strict=True))
        assert keys == sorted(keys)


def test_ranking_refuses_what_access_refuses():
    g, where, who = simple()
    with pytest.raises(TypeError, match="graph must be a Graph"):
        services.rank_roads((g, None), where, who)
    with pytest.raises(ValueError, match="direction"):
        services.rank_roads(g, where, who, direction="sideways")
    r = quiet(services.rank_roads, g, where, who)
    with pytest.raises(ValueError, match="no road is numbered 99"):
        r.closed(99)


def test_ranking_when_no_road_matters():
    # Everyone lives at the hospital's own junction, which two roads serve.
    g = street(3)
    r = quiet(services.rank_roads, g, facilities(("a", "hospital", *on_street(1))),
              people((*on_street(1), 9)))
    assert r.to_frame().empty and "0 of them" in r.summary()
    # Nor does it with a single road, because they are already there.
    r = quiet(services.rank_roads, g, facilities(("a", "hospital", *on_street(0))),
              people((*on_street(0), 9)))
    assert r.to_frame().empty and r.people == {"hospital": 9}


# --- the routine underneath -------------------------------------------------


def test_removal_distances():
    g = make_graph(3, two_way((0, 1, 1), (1, 2, 1), (0, 2, 5)), [(0, 0), (0, 1), (1, 1)])
    s, t, _ = road_arrays(g)
    road = np.where(s + t == 1, 7, np.where(s + t == 3, 4, -1))  # 0-2 is never removed
    group, target, distance = gravel.removal_distances(g, 0, road, [2, 1])
    assert list(zip(group, target, distance, strict=True)) == [(4, 0, 5.0), (7, 0, 5.0), (7, 1, 6.0)]
    # The same numbers, laid out differently in memory.
    for same in (np.repeat(road, 2)[::2], np.column_stack([road, road])[:, 0], road[::-1].copy()[::-1]):
        again = gravel.removal_distances(g, 0, same, [2, 1])
        assert [list(a) for a in again] == [list(group), list(target), list(distance)]
    with pytest.raises(ValueError, match="one-dimensional"):
        gravel.removal_distances(g, 0, road.reshape(2, -1), [2])
    with pytest.raises(ValueError, match="one value per edge"):
        gravel.removal_distances(g, 0, road[:-1], [2])
