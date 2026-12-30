# Gravel 5.0: Access to Services

*The plan and decisions behind `gravel.services`. Companion to [`PRD.md`](PRD.md).*

## The question

When roads fail or slow down, how much farther away is the nearest hospital, fire station or other service, and who can no
longer reach one at all?

It is shortest paths before and after roads close, with no demand or traffic model, so it respects DD-6.

## What 5.0 delivers

Give Gravel a road map, a hazard, a place and one or more types of service, and get back, for each type:

- **People cut off** from every listed facility of that type, as a count and a share.
- **Travel time lost** by everyone else: minutes added, how many times longer the trip is, and the median, 90th percentile and
  worst case.
- **People pushed past a time limit you choose**, such as within 30 minutes before the flood and beyond it after.
- **Who switches** to a different facility, and which facilities gain or lose people.
- **The source and age of every facility used**, printed with the result.

```python
from gravel import services
from gravel.services import us

places = us.facilities(bbox, services=["hospital", "fire_station"])   # USGS, a source and date on every row
people = us.population(bbox)                                          # 2020 Census block groups

result = services.access(
    graph, places, origins=people,
    edge_probabilities=p,          # roads that may close
    slowdown=m,                    # optional: roads that stay open but take m times as long
    time_limits=[15, 30, 60],      # minutes
    runs=200, seed=1,
)
result.summary()      # headline numbers for each service, then sources and their ages
result.to_frame()     # one row per block group and service
```

How to use it: [the access guide](ACCESS_GUIDE.md). Every option: `REFERENCE.md` §39.

**Why a major version.** It is the first release that answers a question about people and services instead of the network
alone. Nothing planned here breaks existing code, so strict versioning would allow 4.2. If a breaking change is wanted, 5.0
is the time for it, but none is proposed.

### Types of service

You name the types you want, and each is analyzed separately: the nearest hospital and the nearest fire station are different
questions. The analysis accepts any type name, so your own list can hold pharmacies or dialysis centers. The USGS loader
supplies these, all from one source with the same fields. Counts checked 2026-12-25:

| Name | USGS label | US | North Carolina | Last updated before 2021 |
|---|---|---|---|---|
| `hospital` | Hospitals/Medical Centers | 6,581 | 152 | 40% |
| `ambulance` | Ambulance Services | 6,934 | 358 | 54% |
| `fire_station` | Fire Stations/EMS Stations | 52,001 | 1,916 | 47% |
| `police` | Police Stations | 18,189 | 501 | 55% |
| `school` | Schools | 109,905 | 2,976 | 51% |

**Direction matters.** People travel *to* a hospital, but a fire engine travels *from* its station. On one-way streets, or when
one side of a road closes, the two differ. Each type has a sensible default direction that you can change.

### Travel time that gets worse

Roads can close, slow down, or both. `slowdown` multiplies a road's travel time, for snow, debris or a detour speed. Results
separate time lost from access lost, since a road that is slow is not a road that is gone. Slowdowns are inputs you set and
can vary, not traffic predictions: congestion stays in `gravel.flow`.

Graphs loaded by Gravel store travel time in seconds from assumed speeds by road class, not measured ones. Results say so.

**Not in 5.0:** emergency-department filtering, fire department staffing, clinics from a US source, shelters, facility
capacity, dispatch rules, and traffic.

## Where it lives

A separate Python package, `gravel.services`, that imports Gravel's public API the way `gravel.flow` does. Nothing else in
Gravel depends on it.

| Piece | Holds | US-specific? |
|---|---|---|
| `gravel.services` | The access analysis and the facility table with its source rules | No. Any road graph, any facility list |
| `gravel.services.us` | USGS facilities, Census population | Yes, and the name says so |

No new C++ library, no change to the dependency rules, no new required dependency. The loaders use the existing `datasets`
extra (GeoPandas).

**One addition to the core:** `FailureSampler`, which draws the edges that fail in one run of `stochastic_fragility`, so your own
analysis can use the same failures.

## The rule that comes first: every location has a source

A result about who is cut off should always say which list of hospitals it rests on.

Lists go out of date. USGS last updated its record for Angel Medical Center in Franklin, NC in August 2021, and the hospital
moved to a new building about 1.2 miles (2 km) away in September 2022. How much that matters depends on the question. Gravel is
for totals and structure across an area, which a few misplaced hospitals barely move (measured below). It matters more for one
town, or where a single hospital serves a whole valley.

1. **No location without a source.** Every row carries the source dataset, an ID, the originator and the date the source last
   touched it. Rows with no source or date are set aside and counted. In your own list, rows are numbered if there is no ID
   column, and the originator is the source unless you say otherwise.
2. **Age is visible.** Every result reports the oldest, middle and newest record dates. `since(date)` sets older records aside.
   Nothing is dropped for age silently.
3. **Corrections are recorded, not overwritten.** `correct`, `add` and `close` each need a source and a date, and keep the
   original beside the change. Results say how many corrections were applied.
4. **No silent merging.** `possible_duplicates()` lists records within 100 m of each other and leaves them alone.
5. **Attaching to a road is recorded.** The distance is kept, and anything beyond the limit (2 km for people, 500 m for facilities) is reported as
   unplaced, never forced onto a road.
6. **Your own list follows the same rules.** A CSV or GeoDataFrame needs a source name and a date.

Results say **"listed hospital"**, never "emergency care", unless the list came from the emergency-department filter.

## Sources for 5.0

Checked directly on 2026-12-25.

**Facilities: USGS National Structures.** The checks below are for hospitals; counts for every type are above.

| Check | Result |
|---|---|
| Name, permanent ID, originator, date | Present on every record |
| `source_featureid` | Missing on 1,642 (25%), so use `permanent_identifier` as the ID |
| Last updated before 2021 | 40% of records |
| Within 100 m of another record | 310 records (campuses, or duplicates) |
| Name suggests psychiatric, rehabilitation, hospice or long-term care | 416 (6%), a floor since many names do not say |

The service's label reads "Data Refreshed January, 2027", a future date. Record the pull time and ignore the label.

**People: Census 2020 centers of population by block group**, one small file per state (North Carolina: 7,111 block groups,
10.4 million people). These are where people live on average, not the middle of the shape. 2020 counts, which results must say.

## Design decisions

**Search from the facilities, not from the people.** One shortest-path run from all facilities of a type at once gives every
node its nearest one. For trips *to* a service it runs on the reversed road graph, so one-way streets count correctly. Measured with the public API
and 8 facilities, including rebuilding the graph:

| Graph | Nodes | Per run, nothing closed (the slowest case) |
|---|---|---|
| Swain County | 200,418 | 9 ms |
| Buncombe County | 592,880 | 45 ms |

So 200 runs take about 10 seconds per service type on the full Buncombe map. No C++ is needed for speed.

**One draw per road, not per map edge.** The full map of western North Carolina draws a road in about eight pieces on
average. Drawing each piece separately overstates closures: with every flood zone flooded at once, bridges included, it cut about
71% of people in the eight counties off from every listed hospital instead of about 67%. So each run draws one number per road, from junction to junction, and compares it with each
piece's own probability. Roads that someone names by their ends, in a network of their own, are each drawn separately.

**A hospital fails with its road.** A hospital sits partway along a road, so it connects to both ends of it, and those
connections close when that road closes. Otherwise a flooded hospital driveway would still count as reachable. The same goes for
where people live.

**The map must be bigger than the place you ask about.** For about 17% of North Carolinians the nearest listed hospital is in another
county, and about 20 of 100 counties have none (straight-line estimates). A county-only map would report people as cut
off who simply drive next door. So `access` compares each origin's result with hospitals just off the map and warns,
with a count, when one of those is closer.

**"Already unreachable" is not "cut off".** Some places cannot reach a hospital even with every road open: islands, map
gaps, private roads. They are counted separately and never credited to the hazard.

**Averages exclude the unreachable, and say so.** Added time covers only people who can still get to a hospital. It is always
shown beside the share who cannot, because closing more roads can otherwise make the average look better.

## Build order

Each milestone is its own pull request, merged when its checks pass.

| # | Milestone | Done when |
|---|---|---|
| 1 | **Facility table and source rules** (done): service types, sources, ages, corrections, duplicates, your own CSV | Rows without a source are rejected and counted; a correction keeps the original |
| 2 | **USGS facilities and Census population** (done; results below) | Every listed hospital in the 8 westernmost NC counties, and a random sample of 25 of each other type, is checked by hand; error rates go in the docs, good or bad |
| 3 | **`FailureSampler` in the core** (done) | `stochastic_fragility` uses it and gives bit-identical results |
| 4 | **Access analysis** (done), roads open and closed, both directions, several types at once | Matches brute force on small graphs with one-way streets, unreachable places and facilities on closed roads |
| 5 | **Travel time that gets worse** (done): time limits, slowdowns, repeated runs with failure probabilities | Same seed, same answer at any thread count; a slowdown of 1 changes nothing; off-map warning works at a county edge |
| 6 | **Simulation examples** (done; below) | Each runs from a clean install and its text matches its output |
| 7 | **Documentation tightening** (done) | Checklist below complete |
| 8 | **Release review** (done; below) | Every confirmed finding is fixed, or accepted by Robert |

Milestones 1 and 3 can be built side by side. Milestone 2 is a checkpoint: if the hand check finds many wrong locations, stop
and reconsider the source before building on it.

### Hand check of USGS locations (December 2026)

Current addresses were looked up without seeing the USGS ones, then compared. **10 of 108 records were wrong** and 9 could not be
settled, so the true rate in this sample is between 9% and 18%. One of 8 hospitals was wrong. The table by type is in
`REFERENCE.md` §39.3, and every record is in `data/sample-results/usgs_facility_check.csv`.

- **Age predicts it.** All 10 errors were in the 66 records last edited in 2021 or earlier, and none in the 42 edited since. In this
  area 65% of records are that old. This pattern was noticed afterwards, not predicted, and the sample is small.
- **It changes regional results little.** For the eight counties and a flood that spares bridges:

  | Hospital list | Average trip, before | Within 30 min, before | Cut off in the flood | Within 30 min, in the flood |
  |---|---|---|---|---|
  | Corrected (one moved, one closed) | 14.5 min | 95.3% | 48.2% | 36.4% |
  | As USGS lists it | 14.4 min | 95.3% | 52.2% | 30.9% |
  | Corrected, then 3 of 22 moved 2 km at random, four times | 14.4 to 15.2 min | 94.6 to 95.3% | 48.2% each time | 31.0 to 36.4% |

  Everyday access barely moves. Flood totals can shift by about five points, because so few hospitals serve the area.
- **What it means for 5.0.** Usable as it comes for totals and patterns. For a single town, check the few facilities it depends on.
  `summary()` counts records over five years old, and the examples correct the hospitals they use in the open.
- **A lead for later.** The national fire service's NERIS registry had a newer address for one of the two wrong fire stations.

### Simulation examples

Each opens with a question in plain words and says what the answer does not tell you. Number 11 needs no downloads and is also a
test. The rest use the eight westernmost NC counties, about 237,000 people.

- **`11_access_by_hand.py`**: ten roads, small enough to check on paper, with your own CSV of clinics and a row that is set aside.
- **`12_hospital_access_flood.py`**: who loses the hospital in a flood, with bridges open and closed.
- **`13_fire_response_slowdown.py`**: how late the fire engine is as roads slow down, then close.
- **`14_one_hospital_closes.py`**: no hazard, just each hospital removed in turn.
- **`15_shrinking_access.py`**: an animated map as the flood gets worse.

Every hospital people in the study area would use was looked up. Two USGS records are corrected in `western_nc.py`, with sources:
Angel Medical Center, which moved in 2022, and Asheville Specialty Hospital, which closed in 2024.

### Documentation tightening

- Every public name in `REFERENCE.md`, with units, direction and what counts as unreachable.
- One short guide that starts with the question, not the function.
- Limits stated where the numbers appear: listed is not open, assumed speeds, 2020 population, flat flood maps.
- Every code sample in the docs is run by a test. Current behavior only; history stays in `CHANGELOG.md`.
- `HIGHLIGHTS.md` entry, and a pass over older pages for anything 5.0 makes untrue.

## Release review

**Result (December 2026):** six reviewers raised 55 findings. Three more agents tried to disprove them: 47 were reproduced, 7 were
duplicates and 1 was intended behavior. Every reproduced finding is fixed. The most serious were a facility id given as plain text
closing other facilities, people at exactly the same point as a facility never being cut off, and misread dates and column names.
Hospital and fire station results for two counties, and the example of hospitals closing one at a time, matched separate code.

It covers everything new in 5.0 plus the core code it relies on.

**Independent reviewers, each with one job**, working from the code and this plan rather than from the author's summary:

| Reviewer | Looks for |
|---|---|
| Correctness | Wrong answers: direction, units, ties, unreachable places, empty inputs, facilities sharing a road |
| Numbers | Re-derives headline results with separate code (NetworkX), without seeing Gravel's answers first |
| Sources | Any path where a location loses its source, date or correction, or a network failure looks like "no hospitals" |
| Hostile user | Bad files, swapped latitude and longitude, wrong lengths, huge inputs, misleading silent success |
| API and compatibility | Existing code unchanged, consistent names, dependency rules kept, public surface documented |
| Documentation | Follows the docs as a newcomer, on a clean install, doing only what they say |

**Then every finding is challenged.** A second agent tries to disprove it by reproducing it. Only reproduced findings count, and
each fix comes with a test that failed before it.

**Testing beyond the usual suite**
- Thousands of small random networks against brute force, with one-way streets, parallel roads and slowdowns.
- Rules that must always hold: closing or slowing a road never makes a trip shorter; adding a facility never makes one longer;
  the people reached and cut off always add up to the total.
- Memory and thread checks on the new core function, and identical results at 1, 2 and 8 threads.
- Every example and doc sample run against the built package, on the oldest and newest supported Python.
- Speed and memory at county and multi-county size, recorded.

Robert gets a short report: what was found, what was fixed, what remains. **He decides on the release.**

## Risks

| Risk | Response |
|---|---|
| Hospitals that moved or closed | Small effect on regional totals (measured above); ages shown, corrections, published error rate |
| Readers take "listed hospital" to mean emergency care | Label it in every output; `us.emergency_departments` narrows the list |
| Roads on raised embankments counted as flooded | Known limit of flat flood maps; run with bridges open and closed, and state it |
| A source changes or disappears | Your own file always works (DD-8) |
| Tests that depend on live websites | Small saved samples; live tests stay opt-in |

## After 5.0

1. **Emergency-department filter** (done, 5.1): `us.emergency_departments`. What building it showed:
   - Medicare's data dictionary names the `Emergency Services` field but does not define it.
   - Its "no" is unreliable. In the October 2026 release, 123 of 276 general hospitals with a "no" had reported emergency department
     volume in Medicare's own quality data, and so had 28 of 40 critical access hospitals, which must provide emergency care. So the filter uses
     both files.
   - A "yes" from a psychiatric hospital (88 of them) is not a general emergency department, so those are left out by default.
   - Medicare publishes no emergency figures for children's or veterans' hospitals, so a "no" from one is reported as unsettled.
   - Long-term care hospitals often rent a floor in a general hospital and share its address, so an address match alone is not
     enough for a hospital with a specialty in its name.
   - Medicare lists a hospital with several campuses once. Those second campuses are reported as unsettled, not dropped silently.
   - It does not change the eight-county example (example 12, 200 runs): 95.3% within 30 minutes and 48.0% cut off with bridges open, with
     or without the filter, and 66.3% instead of 66.2% cut off when bridges flood too. The two hospitals it leaves out are in Asheville.
   - Its site turns programs away, so the user downloads the files. These checks used copies of them from a public
     [GitHub archive](https://github.com/klocey/stars-data-builder).
2. **Fire department details.** The national registry adds career or volunteer status and claimed station counts, but has
   addresses only, no coordinates or record dates, and voluntary registration. Match it to USGS; do not use it to place
   stations, and do not keep its phone numbers.
3. **Clinics.** Federally supported health center sites have IDs, dates and coordinates. A separate service type.
4. **Shelters.** Waiting on a confirmed license. Records include contact names and phone numbers, which must never be
   requested. "Listed" is not "open".

HIFLD, once the standard source, was reported discontinued in August 2025. Use it only to reproduce older work.
OpenStreetMap is useful as a cross-check; its license terms apply to derived data.

## Decisions

**Settled (Robert, 2026-12-24)**
- 5.0 counts any listed hospital; the emergency-department filter comes later (it is in 5.1).
- The feature lives in its own submodule, not in the core.
- USGS National Structures is the default source.
- The fire department registry, or similar, may be used where it has location data.
- Shelters wait until their license is confirmed.

**Settled (Robert, 2026-12-25)**
- Closures are drawn once per road between junctions.
- People may be placed up to 2 km from a road.
- Access to services is version 5.
- Users can choose the types of service, and results cover travel time getting worse, not only access lost.
- 5.0 needs simulation examples, tightened documentation, and a multi-agent review with strong testing before release.
- Milestone pull requests merge once their checks pass. The release itself waits for Robert.

**Assumed unless changed**
- People come from 2020 Census block groups.
- 5.0 contains no breaking changes.
- The built-in types are hospital, ambulance, fire station, police and school.
- "Travel time getting worse" covers both the results (minutes lost, time limits) and roads that slow without closing.
