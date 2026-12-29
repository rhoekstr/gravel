"""Watch access to hospitals shrink as a flood gets worse.

Turns the flood up in steps, from no closures to the full chance of closing on every road in a mapped
flood zone, except bridges. Each road keeps the same luck throughout, so once it closes it stays closed.

    python examples/python/15_shrinking_access.py western_nc.osm.pbf shrinking_access.gif

``western_nc.py`` says where the roads come from. A name ending in ``.html`` gives a page with a
play button and a slider instead of a GIF.

How to check the result: the number cut off never falls from one step to the next, and the first step,
with nothing closed, matches a normal day.

What this does not tell you:

- How a real flood unfolds. The steps are a dial on the chance of closure, not hours or inches.
- What happens if bridges flood too. They stay open here, the milder case; example 12 compares both.
- The average outcome. This is one random draw of road closures; change ``--seed`` for another, and
  see example 12 for averages.
"""

import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from gravel import services
from matplotlib.animation import FuncAnimation, PillowWriter
from matplotlib.legend_handler import HandlerTuple
from western_nc import (
    draw_base_map,
    flood_chances,
    hospital_key,
    load_hospitals,
    load_people,
    load_roads,
)

STATES = [
    ("Within 30 minutes", "#2a78d6", "o"),
    ("Over 30 minutes", "#eda100", "o"),
    ("Cut off", "#c0392b", "X"),
]


def main():
    ap = argparse.ArgumentParser(description="Animate hospital access as a flood gets worse")
    ap.add_argument("roads", nargs="?", default="western_nc.osm.pbf")
    ap.add_argument("out", nargs="?", default="shrinking_access.gif")
    ap.add_argument("--steps", type=int, default=20)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()

    graph, tags = load_roads(args.roads)
    hospitals, people = load_hospitals(), load_people()
    chance, _ = flood_chances(graph, tags)

    print("Bridges stay open throughout; if they flood too, more people are cut off (example 12).")
    severity = np.linspace(0, 1, args.steps + 1)
    minutes = np.array([
        services.access(graph, hospitals, people, edge_probabilities=chance * dial, runs=1,
                        seed=args.seed).minutes_after["hospital"][0]
        for dial in severity
    ])
    counted = np.isfinite(minutes[0])
    lon, lat = people.table["lon"].to_numpy(), people.table["lat"].to_numpy()
    weight = np.where(counted, people.table["population"], 0)
    state = np.where(np.isfinite(minutes), (minutes > 30).astype(int), 2)
    totals = np.array([[weight[row == k].sum() for k in range(3)] for row in state]) / weight.sum()
    for dial, share in list(zip(severity, totals, strict=True))[::max(1, args.steps // 5)]:
        print(f"flood at {dial:>4.0%}: {share[0]:.0%} within 30 minutes, {share[1]:.0%} farther, "
              f"{share[2]:.0%} cut off")

    figure, (ax, line) = plt.subplots(
        2, 1, figsize=(8, 7), height_ratios=[4, 1], layout="constrained")
    draw_base_map(ax, graph, tags, hospitals)
    dots = [ax.scatter([], [], c=color, marker=marker, edgecolors="white", linewidths=0.6,
                       zorder=3) for _, color, marker in STATES]
    keys = [plt.Line2D([], [], ls="", marker=marker, ms=8, mfc=color, mec="white")
            for _, color, marker in STATES]
    ax.legend([*keys, hospital_key()], [*(s[0] for s in STATES), "Listed hospital"], ncols=4,
              loc="upper center", bbox_to_anchor=(0.5, 0), frameon=False, fontsize=9,
              handler_map={tuple: HandlerTuple()})
    line.plot(severity, totals[:, 2], color="#191919", linewidth=2)
    marker, = line.plot([0], [0], "o", ms=9, color="#191919", mec="white", mew=2, clip_on=False)
    line.set(xlim=(0, 1), ylim=(0, 1), yticks=[0, 0.5, 1],
             xlabel="How bad the flood is (bridges stay open)")
    for axis in (line.xaxis, line.yaxis):
        axis.set_major_formatter(lambda value, _: f"{value:.0%}")
    line.set_title("Share of people cut off", loc="left", fontsize=10)
    line.grid(axis="y", color="#e7e7e7", linewidth=0.8)
    line.tick_params(colors="#666666", length=0)
    line.spines[["top", "right", "left"]].set_visible(False)

    def show(step):
        for k, dot in enumerate(dots):
            here = (weight > 0) & (state[step] == k)
            dot.set_offsets(np.column_stack([lon[here], lat[here]]))
            dot.set_sizes(weight[here] / 18)
        marker.set_data([severity[step]], [totals[step, 2]])
        ax.set_title(f"{weight.sum() * totals[step, 2]:,.0f} of {weight.sum():,.0f} people cut off "
                     "from every listed hospital", loc="left", fontsize=12)

    frames = [*range(args.steps + 1), *[args.steps] * 5]  # hold the last one
    movie = FuncAnimation(figure, show, frames=frames, interval=400)
    if args.out.endswith(".html"):
        Path(args.out).write_text(movie.to_jshtml(fps=3), encoding="utf-8")
    else:
        movie.save(args.out, writer=PillowWriter(fps=3), dpi=100)
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
