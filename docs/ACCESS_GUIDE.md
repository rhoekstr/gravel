# Who can still reach help?

A road closes. Who can no longer get to a hospital, and how much farther does everyone else drive? This guide answers that for
any area and any kind of service. Every option is in [`REFERENCE.md`](https://github.com/rhoekstr/gravel/blob/main/REFERENCE.md#39-access-to-services-gravelservices).

You need three things: a road map, a list of places that provide the service, and where people live.

```bash
pip install "gravel-fragility[datasets]"
```

## 1. Get the three inputs

```python
from gravel import services
from gravel.datasets import osm
from gravel.services import us

graph = osm.load("region.osm.pbf")               # the full road map, not a simplified one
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

A hospital in the wrong place gives a confident, wrong answer. So every location carries a source and a date, and rows without
them are set aside in `places.rejected`, never guessed at.

Locations go out of date. When we looked up 108 USGS records in western North Carolina, 9 were wrong. Check the ones your answer
depends on, and fix them in the open:

```python
places = us.facilities(area, services=["hospital", "fire_station"])
places = places.correct(
    "52ee0be4-1d20-4c3b-bccf-cd14c476e8f7", 35.19275, -83.35977,
    source="Hospital website", date="2026-12-25", note="Moved in 2022",
)
```

`places.summary()` then says a correction was made, and `places.corrections` keeps the original.

## 3. Say what goes wrong

Any mix of these, one value per directed edge in the order of `graph.to_coo()`:

| You want | Pass |
|---|---|
| These roads are closed | `closed=` True or False |
| These roads might close | `edge_probabilities=` 0 to 1, with `runs=` |
| These roads are slower | `slowdown=` 1 is normal, 3 takes three times as long |
| This hospital has shut | `closed_facilities=` ids |

For a flood, FEMA's zones give the chances:

```python
from gravel.datasets import nfhl

zones, _ = nfhl.fetch((-83.5, 35.35, -83.3, 35.5))
chance = nfhl.edge_probabilities(graph, zones)
```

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

Each type of service is analyzed on its own. People drive *to* a hospital, but an engine drives *from* its station, and Gravel
handles that by default.

For one row per neighborhood, ready to map or save:

```python
table = result.to_frame()
worst = table[table["service"] == "hospital"].nlargest(10, "cut_off")
```

## 5. Compare two situations

Use the same `seed`. Each road then gets the same luck in both, so the difference comes from what you changed:

```python
elevated = [False] * graph.edge_count            # or osm.elevated_edges(tags), to keep bridges open
bridges_open = services.access(
    graph, places, people,
    edge_probabilities=nfhl.edge_probabilities(graph, zones, elevated=elevated),
    runs=200, seed=1,
)
```

## 6. Read it carefully

- **"Listed" is not "open".** Nothing here knows whether a hospital is operating, has room or has an emergency department.
- **Travel times are assumed speeds by type of road**, with no traffic, no dispatch time and nobody out on another call.
- **People are 2020 Census counts at one point per block group**, roughly 1,000 to 1,500 people. If the road at that point
  closes, all of them count as cut off. Trust totals more than any single place.
- **Read minutes added next to people cut off.** Closing more roads can lower the average delay, by removing the longest trips.
- **Try a second seed before quoting a number.** On large maps a handful of closures can swing the result. If two seeds
  disagree, raise `runs`.
- **Different roads close independently.** Real floods close neighboring roads together.

## Worked examples

In [`examples/python/`](https://github.com/rhoekstr/gravel/tree/main/examples/python):

| Question | Example |
|---|---|
| How does this work, on ten roads I can check by hand? | `11_access_by_hand.py` |
| Who loses the hospital in a flood, and do bridges matter? | `12_hospital_access_flood.py` |
| How late is the fire engine in snow, or in a flood? | `13_fire_response_slowdown.py` |
| What if one hospital closes? | `14_one_hospital_closes.py` |
| How does access shrink as a flood gets worse? | `15_shrinking_access.py` |
