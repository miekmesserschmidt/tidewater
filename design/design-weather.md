# weather

Infrastructure: [design.md](design.md). This document has two parts: the `weather`
interface, and `openmeteo`, the plugin shipped with dome-of-the-rock.

## Interface `weather`, version 1, singleton

Keeps the weather for the device's location, and fetches it for any other place on
request.

### Files

A **cell** is a directory for one place. `{lat}` and `{lon}` are rounded to two decimals
(about 1 km) and written with two decimals, for example `cache/weather/52.37/4.89`.
Rounding stops a jittering IP location from creating a new cell on every refresh.

```
cache/weather/{lat}/{lon}/current/{temp,cloud,rain,humidity,wind,wind_direction,uv,air_quality,condition}
cache/weather/{lat}/{lon}/forecast/{temp,cloud,rain,humidity,wind,wind_direction,uv,air_quality}
cache/weather/{lat}/{lon}/history/{temp,cloud,rain,humidity,wind,wind_direction,uv,air_quality}
```

A `current` file is one record. `forecast` and `history` files are JSON arrays of the
same record, hourly, oldest first, covering the next and the past 7 days.

```json
{"time": "2026-12-12T10:00:00Z", "value": 4.3, "unit": "°C"}
```

| File | `value` | `unit` |
|---|---|---|
| `temp` | Air temperature at 2 m | `°C` |
| `cloud` | Total cloud cover | `%` |
| `rain` | Precipitation in the hour ending at `time` | `mm` |
| `humidity` | Relative humidity at 2 m | `%` |
| `wind` | Wind speed at 10 m | `km/h` |
| `wind_direction` | Direction the wind comes from, at 10 m | `°` |
| `uv` | UV index | `index` |
| `air_quality` | US air quality index, 0 to 500 | `aqi` |
| `condition` | WMO weather code (integer), for choosing an icon | `wmo` |

Every quantity is one file with one plain number, so every file has the same record
format. That is why wind direction is a file of its own rather than a key in `wind`.

`condition` exists only under `current`; there is no forecast icon.

Times are UTC. The zone for display is in `std/location`.

### Std link

| Link | Points at | Condition |
|---|---|---|
| `std/weather` | `cache/weather/{lat}/{lon}` | The cell of `std/location`. Re-pointed only after that cell has been fetched, so it never points at an empty cell. Absent until the first successful fetch |

### Commands

| Command | Arguments | Effect |
|---|---|---|
| `update` | `lat: float`, `lon: float` (both or neither) | With arguments: fetch that cell once. Without: fetch the cell of `std/location` and point `std/weather` at it |

A cell fetched with explicit coordinates is not kept up to date afterwards. Only the
cell of `std/location` is. A consumer that wants another place kept fresh sends
`update lat lon` on its own schedule.

### Events

| Event | Data | When |
|---|---|---|
| `updated` | `lat`, `lon`, `path` | All files of a cell have been rewritten, and, if it is the cell of `std/location`, the link has been pointed at it. `path` is the cell directory, relative to `{root}` |

One event per fetch, not one per file.

### Listens

| Event | Reaction |
|---|---|
| `location` v1 `changed` | Same as `update` without arguments |

### Timers

| Timer | Default | Purpose |
|---|---|---|
| `refresh` | every 900 s | Same as `update` without arguments |

## Plugin `openmeteo`

Open-Meteo needs no API key, and one request returns the current conditions, the hourly
forecast and the past days together. So the plugin keeps no state, and `history` is
refetched rather than accumulated.

### Settings

| Setting | Default | |
|---|---|---|
| `url` | `https://api.open-meteo.com/v1/forecast` | Forecast endpoint |
| `air_quality_url` | `https://air-quality-api.open-meteo.com/v1/air-quality` | Air-quality endpoint |

### Behaviour

Everything is one routine, `fetch(lat, lon)`:

1. Round the coordinates.
2. `curl` two endpoints, each with `past_days=7`, `forecast_days=7` and times in UTC:
   the forecast endpoint for everything except `air_quality`, and the air-quality
   endpoint for `air_quality`. Both requests must succeed; otherwise nothing is
   written.
3. Split the hourly series at the current hour into `history` and `forecast`.
4. Write the 25 files.
5. If these are the coordinates of `std/location`, point `std/weather` at the cell.
6. Emit `updated`.

`start()`, the timer, `location changed` and `update` without arguments all read
`std/location` and call `fetch`. If `std/location` does not exist yet they do nothing;
the `changed` event from location will follow. A failed request leaves the files and the
link as they were and surfaces as a `core` `error` event.

## Open

1. **Air quality scale.** The US index (0 to 500) is used. Open-Meteo also offers the
   European index (0 to 100+).
2. **All or nothing.** If the air-quality request fails, the other files are not
   updated either. The alternative is writing what succeeded, which makes a cell's
   files disagree on their age.
3. **Short air-quality forecast.** Open-Meteo forecasts air quality for fewer than 7
   days, so `forecast/air_quality` is shorter than the other forecast files.
