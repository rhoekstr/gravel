"""Who loses the hospital in a flood, and how much do bridges matter?

Floods every mapped FEMA zone in the eight westernmost North Carolina counties at once, first with
bridges open and then with bridges closed, and maps who can still drive to a listed hospital.

    python examples/python/12_hospital_access_flood.py western_nc.osm.pbf

``western_nc.py`` says where the roads come from. Writes ``hospital_access_flood.png``.

To count only hospitals with an emergency department, download two files from Medicare
(``help(gravel.services.us.emergency_departments)`` says where) and add::

    --medicare Hospital_General_Information.csv --released 2026-10-26 \\
    --visits Timely_and_Effective_Care-Hospital.csv

How to check the result. With December 2026 data, about 95% of people are within 30 minutes on a normal
day. The flood cuts off about 48% with bridges open and 66% with bridges closed. Whatever the data,
closing bridges too must never lower the number cut off, and no trip may get shorter.

What this does not tell you:

- How likely the flood is. Every river here has never flooded at the same moment, so read the
  result as which places depend on roads in flood zones, not as a forecast.
- Whether a hospital is open. Without the Medicare files, it also counts hospitals that have no
  emergency department, such as rehabilitation hospitals.
- What happens on any one street. The Census gives one point per block group, about 1,200 people.
"""

import argparse

import matplotlib.pyplot as plt
from gravel import services
from matplotlib.legend_handler import HandlerTuple
from western_nc import (
    draw_base_map,
    emergency_only,
    flood_chances,
    hospital_key,
    load_hospitals,
    load_people,
    load_roads,
)

BLUES = ["#e3eefb", "#b7d3f6", "#86b6ef", "#3987e5", "#184f95"]  # light to dark


def main():
    ap = argparse.ArgumentParser(description="Hospital access before and after a flood")
    ap.add_argument("roads", nargs="?", default="western_nc.osm.pbf")
    ap.add_argument("out", nargs="?", default="hospital_access_flood.png")
    ap.add_argument("--runs", type=int, default=200)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--medicare", help="Medicare's Hospital General Information file")
    ap.add_argument("--released", help="its release date, as YYYY-MM-DD")
    ap.add_argument("--visits", help="Medicare's Timely and Effective Care - Hospital file")
    args = ap.parse_args()
    if args.medicare and not args.released:
        ap.error("--medicare needs --released")

    graph, tags = load_roads(args.roads)
    hospitals, people = load_hospitals(), load_people()
    kind = "listed hospital"
    if args.medicare:
        hospitals = emergency_only(hospitals, args.medicare, args.released, args.visits)
        kind = "listed emergency department"
    bridges_open, bridges_closed = flood_chances(graph, tags)

    # The same seed gives each road the same luck in both, so the difference is the bridges.
    results = {
        name: services.access(graph, hospitals, people, edge_probabilities=chance,
                              runs=args.runs, seed=args.seed, time_limits=[30, 60])
        for name, chance in (("Bridges stay open", bridges_open),
                             ("Bridges flood too", bridges_closed))
    }
    for name, result in results.items():
        print(f"\n=== {name} ===")
        print(result.summary().split("\n\nFacilities:")[0])
    print("\nSources\n" + result.facilities.summary() + "\n" + result.origins.summary())

    figure, axes = plt.subplots(2, 1, figsize=(8, 9.6), layout="constrained")
    for ax, (name, result) in zip(axes, results.items(), strict=True):
        places = result.to_frame()
        places = places[(places["status"] == "counted") & (places["population"] > 0)]
        draw_base_map(ax, graph, tags, hospitals)
        shade = (places["cut_off"] * 5).clip(upper=4).astype(int)
        ax.scatter(places["lon"], places["lat"], s=places["population"] / 18,
                   c=[BLUES[k] for k in shade], edgecolors="#4a4a4a", linewidths=0.5, zorder=3)
        run = result.runs_frame()
        share = (run["cut_off"] / run["people"]).mean()
        ax.set_title(f"{name}: {share:.0%} of people cut off from every {kind}",
                     loc="left", fontsize=11, color="#191919")
    keys = [plt.Line2D([], [], ls="", marker="o", ms=8, mfc=c, mec="#4a4a4a", mew=0.5)
            for c in BLUES]
    names = [f"{20 * k} to {20 * k + 20}%" for k in range(5)]
    figure.legend([*keys, hospital_key()], [*names, kind.capitalize()], ncols=6, loc="outside lower center", frameon=False,
                  fontsize=9,
                  title="How often each place is cut off. Larger circles have more people.",
                  title_fontsize=9, handler_map={tuple: HandlerTuple()})
    figure.savefig(args.out, dpi=160)
    print(f"\nwrote {args.out}")


if __name__ == "__main__":
    main()
