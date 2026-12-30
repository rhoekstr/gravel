# Release highlights

The big steps, newest first. Every change, fix and upgrade note is in the
[changelog](https://github.com/rhoekstr/gravel/blob/main/CHANGELOG.md).

## 5.2: The roads people depend on (December 2026)

- **See which road matters most to people.** Rank every road by how many people lose a hospital, fire station or any other service if
  it closes. A map of 330,000 roads takes about 10 seconds, where closing them one at a time would take more than a day.
- **Say which roads close by naming them**, such as `closed=[(10, 12)]`.

## 5.1: Emergency rooms only (December 2026)

- **Ask about emergency care, not just hospitals.** Match your hospital list to Medicare's records and keep only those with an emergency
  department. Every match is shown, and hospitals the records cannot settle are listed separately so you can see how much they matter.

## 5.0: Who can still reach help (December 2026)

- **From roads to people.** When roads close, see how many people can no longer reach a hospital, how much longer everyone else
  drives, and who misses a time limit you choose.
- **Any service, in either direction.** People drive to a hospital, but a fire engine drives to them. Use the built-in US data for
  hospitals, ambulances, fire stations, police and schools, or bring your own list.
- **Roads can slow down as well as close**, for snow, debris or detours.
- **Every location shows its source and age**, and corrections are kept on the record.
- **See it work.** In eight western North Carolina counties, flooding every mapped zone at once cuts about half of residents off
  from every listed hospital, even if the bridges stay open. A plain-language guide and five examples show how.

## 4.1: Bridges that stay open (December 2026)

- **A flood no longer has to close every bridge.** Tell Gravel which roads are elevated, straight from OpenStreetMap, and only
  the ground-level road floods. In central Asheville that is the difference between losing about 80% of trips and losing
  under half.
- **It holds up on simplified maps**, where one road can be part bridge and part riverbank.

## 4.0: Realistic by default (December 2026)

- **The realistic answer is now the standard one.** Hazard zones close every road that crosses them, and both directions of a
  road close together, with nothing to switch on.
- **Steadier scores at the same speed.** Location scores average three times as many simulated disruptions.
- **Documentation you can rely on.** The full Python reference is online, and automated tests keep it matched to the code.

## 3.2: Realistic hazards, scored by people (December 2026)

- **Measure who gets cut off, not just which intersections.** Weight any isolation score by population, jobs or whatever matters
  to you.
- **Catch every road a flood crosses.** Real road shapes are tested against real hazard zones. On narrow floodplains, checking
  only where roads begin and end misses about half of them.
- **Close roads the way storms do**, both directions at once.
- **The full toolkit in Python.** Ensembles, sensitivity analysis, fragility heat maps and data confidence, with one-line
  conversion to pandas.
- **A new national table.** All 3,221 US counties, 60 simulated disruptions each, in about 2.5 hours on a laptop.

## 3.0: What a closure costs everyone else (July 2026)

- **Traffic that reroutes and slows down.** `gravel.flow` estimates the region-wide delay when a road closes and drivers adjust.
  The solver reproduces the published Sioux Falls benchmark. Experimental: its driver-behavior setting is not yet calibrated to
  real cities.
- **Works for transit too**, using any city's published schedule.

## 2.8: Rank every edge in a network (July 2026)

- **One call finds the weak points.** For every road or power line, see how much longer the detour gets, or how many places are
  stranded if there is none.
- **Built for scale.** Finding every bridge in a 28-million-edge road network takes about 10 seconds.

## 2.7: Beyond roads (July 2026)

- **Power grids, the internet, airlines and transit**, all analyzed with the same tools as roads and loaded in one line.
- **Transit presets** for New York, Chicago, Boston, Washington and the San Francisco Bay Area.

## 2.6: Hazard data built in (July 2026)

- **From a FEMA flood map to closure risk in two calls.** The same goes for USGS earthquake shaking, the US Drought Monitor and
  FEMA's National Risk Index.
- **Results you can cite.** Every download records where it came from and when.

## 2.5: See it fail (July 2026)

- **Interactive maps, animations and shareable dashboards** that show a network coming apart, drawn along the real roads.

## 2.4: Uncertainty and cascades (July 2026)

- **A range, not a single guess.** Give each road its own chance of failing and get the full spread of outcomes.
- **Road capacity** from OpenStreetMap lanes and road class, to find the links that matter most.
- **Cascading failure** as an experimental stress test.

## 2.3: At home in Python, on every core (June 2026)

- **Works with NetworkX and GeoPandas** in both directions.
- **Parallel everywhere.** Macs gained multi-core support, about 4.6 times faster on key analyses, and national runs spread
  across counties.

## 2.2: Connections between regions (April 2026)

- **How easily are neighboring counties cut off from each other?** A new analysis answers it for any set of regions, state lines
  included.
- **`pip install` and go** on Linux, macOS and Windows, with OpenStreetMap support included.

## 2.1: Minutes to seconds (April 2026)

- **County isolation scores in about 2 seconds, down from more than 80 minutes**, thanks to a new shortest-path engine that
  updates only what changed.
- **US geography built in**: counties, metro areas, places and urban areas.

## 2.0: Watch a network degrade (December 2025)

- **The degradation curve.** Remove roads one by one, at random or worst first, and see where a region breaks.
- **Hazard scenarios.** Draw a footprint and compare before and after.

## 1.0: The foundation (September 2025)

- **Shortest paths in microseconds on county road networks**, and the question Gravel is built on: what happens when a road is
  gone?
