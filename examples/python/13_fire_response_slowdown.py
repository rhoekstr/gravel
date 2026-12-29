"""How late is the fire engine when roads get worse?

Trips run from the nearest listed fire station to where people live. Roads first slow down, as in
snow, and then some of them close in a flood. The chart shows how many people an engine reaches
within any number of minutes.

    python examples/python/13_fire_response_slowdown.py western_nc.osm.pbf

``western_nc.py`` says where the roads come from. Writes ``fire_response.png``.

How to check the result: worse roads never reach more people in the same time, so no curve may rise
above the normal one, nor heavy snow above light. Only the flood may cut people off, because slow roads
stay open.

What this does not tell you:

- The real response time. This is driving only, at assumed speeds: nothing for dispatch, for
  volunteers getting to the station, or for an engine already out on another call.
- How much snow slows an engine. The slowdowns below are scenarios to vary, not measurements.
- What happens if bridges flood too. They stay open here, the milder case; example 12 compares both.
"""

import argparse

import matplotlib.pyplot as plt
import numpy as np
from gravel import services
from gravel.services import us
from western_nc import AREA, flood_chances, load_people, load_roads

MAIN_ROADS = ["motorway", "trunk", "primary"]
COLORS = ["#191919", "#2a78d6", "#1baf7a", "#eda100"]


def main():
    ap = argparse.ArgumentParser(description="Fire response as roads slow down and close")
    ap.add_argument("roads", nargs="?", default="western_nc.osm.pbf")
    ap.add_argument("out", nargs="?", default="fire_response.png")
    ap.add_argument("--runs", type=int, default=100)
    args = ap.parse_args()

    graph, tags = load_roads(args.roads)
    people = load_people()
    stations = us.facilities(AREA, services="fire_station")
    main_road = np.isin(np.asarray(tags.get("highway")), MAIN_ROADS)
    bridges_open, _ = flood_chances(graph, tags)

    scenarios = {
        "Light snow": {"slowdown": np.where(main_road, 1.2, 1.5)},
        "Heavy snow": {"slowdown": np.where(main_road, 1.5, 3.0)},
        "Flood, bridges open": {"edge_probabilities": bridges_open, "runs": args.runs, "seed": 1},
    }
    minutes = np.linspace(0, 40, 161)
    curves, rows = {}, []
    for name, change in scenarios.items():
        # Fire stations default to direction="from": the engine drives to the people.
        result = services.access(graph, stations, people, time_limits=[5, 10, 20], **change)
        weight = people.table["population"].to_numpy()
        before, after = result.minutes_before["fire_station"], result.minutes_after["fire_station"]
        counted = np.isfinite(before)
        total = weight[counted].sum()
        curves.setdefault("Normal", [(weight * (before <= m)).sum() / total for m in minutes])
        curves[name] = [((after <= m).mean(axis=0) * weight * counted).sum() / total
                        for m in minutes]
        run = result.runs_frame().mean(numeric_only=True)
        if not rows:
            rows.append(("Normal", *(run[f"within_{m}_before"] / total for m in (5, 10, 20)), 0.0))
        rows.append((name, *(run[f"within_{m}_after"] / total for m in (5, 10, 20)),
                     run["cut_off"] / total))

    print(f"\n{total:,.0f} people{'':14}{'in 5 min':>10}{'in 10 min':>11}{'in 20 min':>11}"
          f"{'cut off':>10}")
    for name, a, b, c, lost in rows:
        print(f"{name:<28}{a:>10.0%}{b:>11.0%}{c:>11.0%}{lost:>10.0%}")
    print("\n" + stations.summary())

    figure, ax = plt.subplots(figsize=(8, 4.8), layout="constrained")
    for (name, share), color in zip(curves.items(), COLORS, strict=True):
        ax.plot(minutes, share, color=color, linewidth=2, label=name)
    ax.set(xlim=(0, 40), ylim=(0, 1.02), xlabel="Minutes of driving from the nearest station")
    ax.yaxis.set_major_formatter(lambda value, _: f"{value:.0%}")
    ax.grid(axis="y", color="#e7e7e7", linewidth=0.8)
    ax.tick_params(colors="#666666", length=0)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.set_title("Share of people an engine can reach", loc="left", fontsize=12)
    ax.legend(frameon=False, loc="lower right")
    figure.savefig(args.out, dpi=160)
    print(f"\nwrote {args.out}")


if __name__ == "__main__":
    main()
