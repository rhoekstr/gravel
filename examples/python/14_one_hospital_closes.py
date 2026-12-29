"""What if one hospital closes? No storm, just one fewer hospital.

Closes each listed hospital in turn and asks how much farther everyone who used it must drive.

    python examples/python/14_one_hospital_closes.py western_nc.osm.pbf

``western_nc.py`` says where the roads come from.

How to check the result: only people who used the closed hospital are affected, and none of them gets a
shorter drive.

What this does not tell you:

- Whether the next hospital has room, or the same services.
- Where people actually go. This assumes the nearest listed hospital, whatever their insurance,
  history or eligibility: Cherokee Indian Hospital, for example, mainly serves tribal members.
"""

import argparse

import numpy as np
from gravel import services
from western_nc import load_hospitals, load_people, load_roads


def main():
    ap = argparse.ArgumentParser(description="Close each hospital in turn")
    ap.add_argument("roads", nargs="?", default="western_nc.osm.pbf")
    args = ap.parse_args()

    graph, _ = load_roads(args.roads)
    hospitals, people = load_hospitals(), load_people()
    weight = people.table["population"].to_numpy()

    base = services.access(graph, hospitals, people)
    used = base.facility_frame().query("people_before > 0")
    rows = []
    for hospital in used.itertuples():
        result = services.access(graph, hospitals, people, closed_facilities=[hospital.id])
        before = result.minutes_before["hospital"]
        after = result.minutes_after["hospital"][0]
        theirs = (after > before) & np.isfinite(before)  # the people who used it
        rows.append((
            hospital.name, weight[theirs].sum(),
            np.average(before[theirs], weights=weight[theirs]),
            np.average(after[theirs], weights=weight[theirs]),
            weight[theirs & (before <= 30) & (after > 30)].sum(),
        ))

    print("\nIf it closed, for the people it is nearest to:\n")
    print(f"{'':<36}{'people':>9}{'minutes now':>13}{'after':>8}{'pushed past 30 min':>20}")
    for name, count, before, after, pushed in sorted(rows, key=lambda r: -r[4]):
        print(f"{name:<36}{count:>9,.0f}{before:>13.0f}{after:>8.0f}{pushed:>20,.0f}")
    print("\n" + hospitals.summary() + "\n" + people.summary())


if __name__ == "__main__":
    main()
