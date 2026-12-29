"""Access to services on a map small enough to check on paper, using your own list of clinics.

Ten roads, two sides of a river, times in minutes::

    A ---5--- B ---5--- C ---10--- D        north bank
    |         |         |
    5         5         5                   the three bridges
    |         |         |
    E ---5--- F ---5--- G ---10--- H ---5--- I        south bank

How to check a result: no trip gets shorter when a road closes or slows, and a place is cut off only
if every road to every clinic is closed. The comments work out two answers by hand.

Needs nothing downloaded::

    pip install "gravel-fragility[datasets]"
    python examples/python/11_access_by_hand.py
"""

import io

import gravel
import numpy as np
from gravel import services

JUNCTIONS = {name: i for i, name in enumerate("ABCDEFGHI")}
WHERE = {  # latitude, longitude
    "A": (35.01, -83.03), "B": (35.01, -83.02), "C": (35.01, -83.01), "D": (35.01, -82.99),
    "E": (35.00, -83.03), "F": (35.00, -83.02), "G": (35.00, -83.01), "H": (35.00, -82.99),
    "I": (35.00, -82.98),
}
ROADS = {"AB": 5, "BC": 5, "CD": 10, "AE": 5, "BF": 5, "CG": 5, "EF": 5, "FG": 5, "GH": 10, "HI": 5}
PEOPLE = {"A": 100, "D": 100, "E": 100, "F": 200, "H": 200, "I": 300}

# Any service will do. Every row needs a source and a date, so the second clinic is set aside.
CLINICS = """\
id,service,name,lat,lon,source,date
north,clinic,North Bank Clinic,35.01,-83.02,County health department,2026-03-01
south,clinic,South Bank Clinic,35.00,-83.01,,
"""


def road_map():
    """Every road runs both ways. Times are stored in seconds."""
    rows = [(a, b, 60.0 * minutes) for road, minutes in ROADS.items()
            for a, b in (road, road[::-1])]
    source, target, seconds = zip(*rows, strict=True)
    return gravel.Graph.from_coo(
        len(JUNCTIONS),
        np.array([JUNCTIONS[a] for a in source], np.uint32),
        np.array([JUNCTIONS[b] for b in target], np.uint32),
        np.array(seconds), np.array(list(WHERE.values())))


def on_roads(graph, values, otherwise):
    """One value per directed edge, from ``{"BF": value}``."""
    source, target, _ = (np.asarray(v) for v in graph.to_coo())
    out = np.full(graph.edge_count, otherwise)
    for (a, b), value in values.items():
        i, j = JUNCTIONS[a], JUNCTIONS[b]
        out[((source == i) & (target == j)) | ((source == j) & (target == i))] = value
    return out


def people():
    return services.Population.from_records(
        [{"id": k, "population": n, "lat": WHERE[k][0], "lon": WHERE[k][1]}
         for k, n in PEOPLE.items()], source="Made up for this example", date="2026-01-01")


def minutes(result):
    """Minutes to a clinic before and after, by place, averaged over the runs."""
    table = result.to_frame()
    return table[["id", "population", "minutes_before", "minutes_after", "cut_off"]]


def main():
    graph = road_map()

    print("1. Your own list. A row without a source is set aside, not guessed at.")
    clinics = services.Facilities.from_csv(io.StringIO(CLINICS))
    print(clinics.rejected[["name", "reason"]].to_string(index=False), "\n")

    print("2. Two bridges close, and the third takes three times as long. The road to H washes out.")
    flood = {
        "closed": on_roads(graph, {"AE": True, "BF": True, "GH": True}, False),
        "slowdown": on_roads(graph, {"CG": 3.0}, 1.0),
    }
    result = services.access(graph, clinics, people(), **flood, time_limits=[10, 20])
    print(minutes(result).to_string(index=False))
    print("   F used to drive F-B, 5 minutes. Now it is F-G-C-B: 5 + 15 + 5 = 25.\n")

    print("3. The same flood, once the south bank clinic has a source.")
    both = clinics.add("clinic", "South Bank Clinic", *WHERE["G"], source="Site visit",
                       date="2026-12-01")
    result = services.access(graph, both, people(), **flood, time_limits=[10, 20])
    print(minutes(result).to_string(index=False), "\n")

    print("4. Chance instead of certainty: each bridge has a 50% chance of closing.")
    chance = on_roads(graph, {"AE": 0.5, "BF": 0.5, "CG": 0.5}, 0.0)
    result = services.access(graph, clinics, people(), edge_probabilities=chance, runs=4000)
    print(minutes(result).round(2).to_string(index=False))
    print("   The south bank is cut off only if all three close: 0.5 x 0.5 x 0.5 = 12.5%.\n")

    print(result.summary())


if __name__ == "__main__":
    main()
