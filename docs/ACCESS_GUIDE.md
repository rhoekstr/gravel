# Road closures and emergency access: who can still reach help?

Find out how many people lose access to a hospital, fire station or other critical facility when roads flood or close, and which
road to plow or repair first. This step-by-step guide in Python works for any area and any kind of service. Every option is in [`REFERENCE.md`](https://github.com/rhoekstr/gravel/blob/main/REFERENCE.md#39-access-to-services-gravelservices).

You need three things: a road map, a list of places that provide the service, and where people live.

```bash
pip install "gravel-fragility[datasets]"
```

## 1. Get the three inputs

```python
from gravel import services
from gravel.datasets import osm
from gravel.services import us

graph, tags = osm.load_with_metadata("region.osm.pbf")   # the full road map, not a simplified one
area = (-84.4, 34.85, -82.45, 35.85)             # west, south, east, north

places = us.facilities(area, services=["hospital", "fire_station"])
people = us.population(area)
print(places.summary())
```

**Make the map bigger than the place you care about.** The nearest hospital is often in the next county, and a map that stops at
the county line would report people as cut off who simply drive next door. Gravel warns you when it can tell.

`us.facilities` also has `ambulance`, `police` and `school`. For anything else, bring your own list:

```python
places = services.Facilities.from_csv(
    "pharmacies.csv", service="pharmacy",
    source="State pharmacy board", date="2026-11-01",
)
```

## 2. Check the list

Every location carries a source and a date, and rows without them are set aside in `places.rejected`, never guessed at.

Some locations are out of date. When we looked up 108 USGS records in western North Carolina, 10 were wrong. For totals and
patterns across an area that matters less than it sounds: correcting every hospital in our eight-county example moved average
travel time by 0.1 minutes and the share of people cut off in a flood from 52% to 48%. It matters most where one hospital serves
a whole valley, so look up those, and fix them in the open:

```python
places = us.facilities(area, services=["hospital", "fire_station"])
places = places.correct(
    "52ee0be4-1d20-4c3b-bccf-cd14c476e8f7", 35.19275, -83.35977,
    address="124 One Center Court, Franklin, NC 28734",
    source="Hospital website", date="2026-12-25", note="Moved in 2022",
)
```

`places.summary()` then says a correction was made, and `places.corrections` keeps the original.

**To count only hospitals with an emergency department**, download two files from Medicare,
[Hospital General Information](https://data.cms.gov/provider-data/dataset/xubh-q36u) and
[Timely and Effective Care - Hospital](https://data.cms.gov/provider-data/dataset/yv7e-xc69), and match your list to them:

```python
found = us.emergency_departments(
    places,
    "Hospital_General_Information.csv", released="2026-10-26",   # the date on its download page
    visits="Timely_and_Effective_Care-Hospital.csv",
)
print(found.summary())
emergency_rooms = found.facilities
```

Use `emergency_rooms` in place of `places` below, or `services.combine` it with your fire stations. Hospitals Medicare's list could not
settle, often second campuses or children's hospitals, are left out of it and included in `found.possible`. Run both to see how much they matter.

## 3. Say what goes wrong

Any mix of these:

| You want | Pass |
|---|---|
| These roads are closed | `closed=` True or False |
| These roads might close | `edge_probabilities=` 0 to 1, with `runs=` |
| These roads are slower | `slowdown=` 1 is normal, 3 takes three times as long |
| This hospital has shut | `closed_facilities=` ids |

In a network you listed yourself, name roads by the junctions at their ends: `closed=[(10, 12)]`, `edge_probabilities={(10, 12): 0.5}`
or `slowdown={(10, 12): 3}`. Both directions are included.

**Which roads close together.** Roads you name each close on their own: with two in a row at 50% each, you get through 25% of the
time. On a real map, everything from one junction to the next counts as one road, because a map draws a road in many pieces, and
pieces at equal risk close together. `whole_roads=True` or `False` chooses for yourself.

On a real map, give the first three one value for each piece of road instead. A two-way street has two, one for each direction. The
map's tags help you build them:

```python
import gravel
import numpy as np

# Close one road by name.
closed = np.array(tags.get("name")) == "Main Street"

# Close everything inside an area you draw, such as a landslide. Corners are latitude, longitude.
slide = gravel.Polygon()
slide.vertices = [gravel.Coord(35.40, -83.45), gravel.Coord(35.40, -83.44), gravel.Coord(35.41, -83.44)]
closed = closed | (gravel.hazard_edge_probabilities(graph, [(slide, 1.0)]) > 0)

# Snow: main roads take 1.2 times as long, the rest 1.5 times.
main = np.isin(np.array(tags.get("highway")), ["motorway", "trunk", "primary"])
slowdown = np.where(main, 1.2, 1.5)
```

For a flood, FEMA's zones give the chances. FEMA's server refuses large areas, so ask for small tiles:

```python
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
from gravel.datasets import nfhl

west, south, east, north = area
tiles = [(x, y, x + 0.1, y + 0.1)
         for x in np.arange(west, east, 0.1) for y in np.arange(south, north, 0.1)]
with ThreadPoolExecutor(4) as pool:
    zones = pd.concat(pool.map(lambda tile: nfhl.fetch(tile)[0], tiles)).drop_duplicates("geometry")
bridges = osm.elevated_edges(tags)
chance = nfhl.edge_probabilities(graph, zones, elevated=bridges)      # the water passes under bridges
```

**The zones must cover the whole road map.** A road outside the area you fetched never closes, and nothing can tell you that you
stopped too soon. For an area this size, save the tiles as you go;
[`western_nc.py`](https://github.com/rhoekstr/gravel/blob/main/examples/python/western_nc.py) shows how.

This assumes **every mapped zone floods at once**, with illustrative chances that you can change. It tells you who depends on
roads in flood zones, not how likely a flood is.

## 4. Run it

```python
result = services.access(
    graph, places, people,
    edge_probabilities=chance, runs=200, seed=1,
    time_limits=[15, 30],                        # minutes
)
print(result.summary())
```

The summary ends with notes on anything that could mislead you, such as a hospital that is too far from any road to be used.

Each type of service is analyzed on its own. People drive *to* a hospital, but an engine drives *from* its station, and Gravel
handles that by default.

For one row per neighborhood, ready to map or save:

```python
table = result.to_frame()
worst = table[table["service"] == "hospital"].nlargest(10, "cut_off")
```

Here `cut_off` is the share of runs in which that neighborhood was cut off, from 0 to 1.

## 5. Compare two situations

Use the same `seed`. Each road then gets the same luck in both, so the difference comes from what you changed. Here, the bridges flood too:

```python
bridges_flood = services.access(
    graph, places, people,
    edge_probabilities=nfhl.edge_probabilities(graph, zones),
    runs=200, seed=1, time_limits=[15, 30],
)
```

## 6. Which roads are most critical? Find the ones people depend on

Close every road, one at a time, and rank them by how many people lose the service:

```python
ranking = services.rank_roads(graph, places, people, whole_roads=True)
print(ranking.summary())
roads = ranking.to_frame()                       # one row per road that affects anyone, with its location
roads["name"] = np.array(tags.get("name"))[roads["edge"]]
slowest = roads.nlargest(10, "person_minutes")   # the most time added in total
```

Roads that cut people off come first. With Census data those are often just the small street a block group's point falls on: in our
eight-county example, all 722 of them cut off a single point. Roads that many places share usually have a way around, so look at
`slowest` too. The road to a hospital's own door ranks high there, because closing it sends everyone to the next hospital.

`whole_roads=True` closes everything from one junction to the next together, because a map draws one road in many pieces. To look
closer at one road, pass it back: `services.access(graph, places, people, closed=ranking.closed(roads["road"][0]))`.

This counts people who need a service. `gravel.edge_fragility` ranks roads by the network alone, and the two can put different roads
first.

## 7. Choose which road to plow or repair first

`rank_roads` closes roads that are open. After a storm the question is the other way around: several roads are icy, and a plow can
clear one. So clear each in turn, and see how many more people a fire engine reaches in time:

```python
names = np.array(tags.get("name"))
icy = ["Main Street", "Mill Road"]               # each takes three times as long

def in_time(slow):
    result = services.access(graph, places, people, time_limits=[10],
                             slowdown=np.where(np.isin(names, slow), 3, 1))
    return result.runs_frame().set_index("service")["within_10_after"]["fire_station"]

now = in_time(icy)
gain = {road: in_time([r for r in icy if r != road]) - now for road in icy}
for road, more in sorted(gain.items(), key=lambda item: -item[1]):
    print(f"Plow {road}: {more:,.0f} more people within 10 minutes of an engine")
```

For the second road, take the first off the list and run it again, because clearing one can change what the next is worth. If
nothing changes, everyone may be on the same side of the limit either way: try another limit, or compare `time_ratio`.

For repairs, do the same with `closed`. In a network you listed yourself, use the names of roads by their ends:
`slowdown={(10, 12): 3, (4, 5): 3}`, leaving one out each time.

### Which road should we keep open?

Before a storm, nobody knows which roads will close, only how likely each one is. So compare the averages. Here is a network you
listed yourself, with a chance for each road:

```python
chances = {(0, 4): 0.5, (1, 5): 0.5, (2, 6): 0.5}      # your roads, by the junctions at their ends

def too_far(chances):
    """How many people are more than 15 minutes from a hospital, or cut off, in each run."""
    result = services.access(graph, places, people, edge_probabilities=chances,
                             runs=4000, seed=1, time_limits=[15])
    runs = result.runs_frame().query("service == 'hospital'")
    return runs["people"] - runs["within_15_after"]

storm = too_far(chances)
print(f"{storm.mean():,.0f} people on average, {storm.quantile(0.95):,.0f} in a bad storm")

fewer = {road: storm.mean() - too_far({**chances, road: 0}).mean() for road in chances}
for road, count in sorted(fewer.items(), key=lambda item: -item[1]):
    print(f"Keep {road} open: {count:,.0f} fewer people")
```

The bad storm is the number that 19 runs in 20 do not exceed. Keep the same `seed` throughout, so that luck does not decide the
order. On a real map, set one road's pieces to 0 instead: `np.where(names == "Main Street", 0, chance)`.

`people` leaves out anyone who has no route even with every road open, since no road you keep open can help them. To count them too,
add the population of the hospital rows that `to_frame()` marks `already unreachable` or `off the map`.

## 8. Read it carefully

- **"Listed" is not "open".** Nothing here knows whether a hospital is operating or has room. Unless you ask for emergency
  departments only (step 2), the list also includes hospitals without one.
- **Travel times are assumed speeds by type of road**, with no traffic, no dispatch time and nobody out on another call.
- **People are 2020 Census counts at one point per block group**, roughly 1,000 to 1,500 people. If the road at that point
  closes, all of them count as cut off. Trust totals more than any single place.
- **An average can hide all or nothing.** If one bridge might close, the average number cut off may never happen in any run. The
  summary says how often anyone is cut off, and how many people that is.
- **Read minutes added next to people cut off.** Closing more roads can lower the average delay, by removing the longest trips.
- **Try a second seed before quoting a number.** On large maps a handful of closures can swing the result. If two seeds
  disagree, raise `runs`.
- **Different roads close independently.** Real floods close neighboring roads together. Step 3 says what counts as one road.
- **People at the same junction as a hospital are already there.** They count as cut off only if the hospital itself closes.

## Worked examples

In [`examples/python/`](https://github.com/rhoekstr/gravel/tree/main/examples/python):

| Question | Example |
|---|---|
| How does this work, on ten roads I can check by hand? | `11_access_by_hand.py` |
| Who loses the hospital in a flood, and do bridges matter? | `12_hospital_access_flood.py` |
| How late is the fire engine in snow, or in a flood? | `13_fire_response_slowdown.py` |
| What if one hospital closes? | `14_one_hospital_closes.py` |
| How does access shrink as a flood gets worse? | `15_shrinking_access.py` |
| Which road matters most, by junctions and by people? | `16_which_road_matters_most.py` |
