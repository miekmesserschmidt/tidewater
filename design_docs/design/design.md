tidewater — design
================================

tidewater is a suite of small daemons and tools that keep data fresh for consumers.
Data is JSON in files; consumers read files and never talk to a daemon.

There are three daemons — `tidewater-public-ip`, `tidewater-location`, `tidewater-weather` —
and one tool, `tidewater-monitor`. The daemons form a chain, connected only through
files:

```
tidewater-public-ip ──► std/public-ip ──► tidewater-location ──► std/location ──► tidewater-weather ──► std/weather
```

Sections 1–3 describe what all daemons share. Sections 4–6 describe each daemon
using the same headings: files, schema, commands, daemon, settings.


1. Files
========

## 1.1 Root

`{root}` is `$TIDEWATER_ROOT`, else `$XDG_STATE_HOME/tidewater` (`~/.local/state/tidewater`).
Every executable accepts `--root` to override it.

```
{root}/cache/...   data, written only by the daemon that owns the subtree
{root}/std/...     symlinks into cache/ (or to other std/ links); what consumers read
```

## 1.2 Rules

These hold for every daemon.

1. **Ownership.** Each daemon owns one subtree of `cache/` and a fixed set of
   `std/` links. It never writes anything else. It reads other daemons' data
   only through `std/` or `cache/` files.
2. **JSON with `age`.** Every data file is one JSON object, validated by a
   pydantic model before it is written. Every object has `age`: the UTC time of
   the refresh that wrote it, ISO 8601 (`"2026-12-13T11:04:00Z"`).
3. **Atomic writes.** A file is written to a temporary name in the same
   directory and renamed into place. A symlink is repointed the same way.
   Readers never see a partial file or a missing link.
4. **Relative links.** `std/` links are relative, so `{root}` can be moved.
5. **Failure leaves data alone.** A failed refresh writes nothing; the old file
   stays, with its old `age`. Consumers judge staleness by `age`.
6. **std follows the default.** A refresh without arguments refreshes the
   daemon's default input and makes sure its `std/` links point at the result.
   A refresh with an explicit argument (another ip, another place) only fills
   the cache.

## 1.3 Overview

| path | owner | content |
|---|---|---|
| `cache/public-ip` | public-ip | file |
| `std/public-ip` | public-ip | → `../cache/public-ip` |
| `cache/location/public-ip/{ip}` | location | file |
| `cache/location/manual/{country}/{city}` | location | file |
| `std/location-ip` | location | → `../cache/location/public-ip/{current ip}` |
| `std/location` | location | → `location-ip` (default) or a manual location |
| `cache/weather/{lat}/{lon}/...` | weather | directory of files |
| `std/weather` | weather | → `../cache/weather/{lat}/{lon}` for `std/location` |


2. Tools
========

## 2.1 tidewater-monitor

```
tidewater-monitor {path}
```

Watches an endpoint and prints one line (the path) to stdout each time it
changes. An endpoint is a path that may be a file, a directory or a symlink
chain ending in either. A change is any of:

- the content of the final file changed (including replacement by rename);
- for a directory: a file below it was created, replaced or removed;
- any link in the chain was repointed, created or removed;
- the endpoint appeared or disappeared.

A path that does not exist yet is a valid endpoint; the monitor waits for it.

Implementation: resolve the chain, watch the parent directory of every link in
it and of the final target (inotify, through `watchfiles`); directories are
watched because atomic writes replace inodes. On an event that touches the
chain, re-resolve it, re-establish the watches and report one change. Events
within 200 ms are merged into one.

The same code is available to the daemons as a library function
(`tidewater.core.monitor.watch(path)`, an async iterator). `tidewater-monitor` is that
function with a print loop, for use in scripts:

```
tidewater-monitor ~/.local/state/tidewater/std/weather | while read -r _; do update-bar; done
```


3. Daemon model
===============

Every daemon is one executable with the same shape.

## 3.1 Commands

```
tidewater-{name} [--root DIR] [--config FILE] refresh [input]
tidewater-{name} [--root DIR] [--config FILE] daemon [--refresh-cadence MINUTES]
```

- `refresh` runs once: fetch, validate, write, update `std/` links (rule 6).
  Exit status 0 on success, 1 on failure with the reason on stderr.
- `daemon` runs forever and calls the same refresh function in-process.
- A daemon may have extra one-shot commands (`tidewater-location grab`, `set`).
  They follow the same rules and exit statuses.

## 3.2 Daemon loop

A daemon is defined by three things:

| | |
|---|---|
| **refresh** | the function behind `refresh` without arguments |
| **watch** | zero or one `std/` endpoint of the upstream daemon |
| **cadence** | minutes between timed refreshes; `0` disables the timer |

The loop, identical for all daemons:

1. On start: refresh.
2. When the cadence timer fires: refresh.
3. When the watched endpoint changes: refresh only if the *input changed* —
   the value read from the endpoint differs from the one `std/` currently
   reflects. Upstream files are rewritten on every upstream refresh (their
   `age` moves), so most changes are not input changes and cost nothing.
4. If a refresh fails: log, keep the old data, retry every minute until one
   succeeds. Then resume the normal schedule.
5. If the watched endpoint does not exist: wait for it. A daemon can be started
   before its upstream.

Refreshes never overlap; triggers that arrive during a refresh are merged into
one follow-up run. On SIGTERM/SIGINT the daemon exits between writes.

Daemons log to stderr and are meant to run as systemd user units
(`tidewater-public-ip.service`, `tidewater-location.service`, `tidewater-weather.service`).
Running `refresh` by hand while the daemon runs is safe: writes are atomic and
the daemon sees the result like any other change.

## 3.3 Settings

One TOML file, `$XDG_CONFIG_HOME/tidewater/config.toml` (or `--config FILE`), with
one table per daemon. The file and every key are optional.

```toml
root = "~/.local/state/tidewater"   # optional; same as --root

[public-ip]
refresh-cadence = 10           # minutes

[location]
refresh-cadence = 0            # minutes; 0 = only when the public ip changes

[weather]
refresh-cadence = 30           # minutes
forecast-days = 7
history-days = 7
```

Precedence: command line, then config file, then default. Each table is a
pydantic model; unknown keys are an error.

## 3.4 Providers

Each daemon uses one fixed, keyless provider. All HTTP goes through one helper
(`tidewater.core.http`: httpx, 10 s timeout, a `tidewater` user agent). The provider code
of a daemon lives in one module that returns the daemon's pydantic model, so
replacing a provider is an edit to that module.

| daemon | provider |
|---|---|
| public-ip | ipify (`api.ipify.org`, `api6.ipify.org`) |
| location, by ip | ipwho.is |
| location, by name | Open-Meteo geocoding |
| weather | Open-Meteo forecast |

## 3.5 Package

One Python package, `tidewater`, with four entry points.

```
tidewater/
  core/
    paths.py      root, cache and std paths
    files.py      atomic write, atomic symlink, read + validate
    monitor.py    watch(path); tidewater-monitor
    daemon.py     the loop of 3.2
    config.py     TOML loading, per-daemon settings models
    http.py       shared HTTP client
    cli.py        the common argument parser of 3.1
  public_ip/      schema.py  provider.py  refresh.py  cli.py
  location/       schema.py  provider.py  refresh.py  cli.py
  weather/        schema.py  provider.py  refresh.py  cli.py
```

Each daemon package has the same four modules. `cli.py` hands `core.daemon`
its refresh function, watch endpoint and settings; it contains no loop of its
own.


4. tidewater-public-ip
=================

## Files

```
{root}/cache/public-ip
{root}/std/public-ip      → ../cache/public-ip
```

## Schema

```python
class PublicIp(BaseModel):
    ipv4: IPv4Address | None
    ipv6: IPv6Address | None
    age: datetime
```

```json
{"ipv4": "203.0.113.7", "ipv6": "2001:db8::7", "age": "2026-12-13T11:04:00Z"}
```

A family that cannot be reached is `null`. If neither can, the refresh fails.

## Commands

```
tidewater-public-ip refresh
```

Fetches both addresses, writes `cache/public-ip`, ensures `std/public-ip`.
Takes no input.

## Daemon

| | |
|---|---|
| refresh | `tidewater-public-ip refresh` |
| watch | none |
| cadence | 10 minutes |

## Settings

`[public-ip]`: `refresh-cadence`.


5. tidewater-location
================

## Files

```
{root}/cache/location/public-ip/{ip}
{root}/cache/location/manual/{country}/{city}
{root}/std/location-ip    → ../cache/location/public-ip/{current ip}
{root}/std/location       → location-ip   |   ../cache/location/manual/{country}/{city}
```

- `{ip}` is the address as text. The *current ip* is `ipv4` from
  `std/public-ip`, or `ipv6` when there is no `ipv4`.
- `{country}` is the lower-case ISO 3166 code, `{city}` the city name
  lower-cased, ASCII-folded, with runs of other characters replaced by `-`:
  `nl/amsterdam`, `us/new-york`.
- `std/location` is created pointing at `location-ip` if it does not exist.
  After that only `tidewater-location set` changes it, so a manual choice survives
  ip changes and restarts.

## Schema

One model for both kinds of location.

```python
class Location(BaseModel):
    lat: float
    lon: float
    city: str | None
    region: str | None
    country: str | None
    country_code: str | None          # ISO 3166-1 alpha-2, upper case
    timezone: str                     # IANA name, e.g. "Europe/Amsterdam"
    source: Literal["public-ip", "manual"]
    ip: IPv4Address | IPv6Address | None   # set when source is "public-ip"
    age: datetime
```

```json
{"lat": 52.3740, "lon": 4.8897, "city": "Amsterdam", "region": "North Holland",
 "country": "Netherlands", "country_code": "NL", "timezone": "Europe/Amsterdam",
 "source": "public-ip", "ip": "203.0.113.7", "age": "2026-12-13T11:04:02Z"}
```

## Commands

```
tidewater-location refresh [ip]
```

Without `ip`: look up the current ip, write `cache/location/public-ip/{ip}`,
repoint `std/location-ip` to it, ensure `std/location`. Fails if
`std/public-ip` does not exist.
With `ip`: write `cache/location/public-ip/{ip}` only.

```
tidewater-location grab {query}
tidewater-location grab --lat LAT --lon LON --as {country}/{city}
```

Fetches a manual location and writes `cache/location/manual/{country}/{city}`.
`query` is a free-text place name ("amsterdam", "springfield illinois"); the
best geocoder match is taken and its key is printed on stdout. With
coordinates, the key is given by the caller and only the timezone is looked up.
Running `grab` again for the same place refreshes the file. `grab` does not
change `std/location`.

```
tidewater-location set ip
tidewater-location set {country}/{city}
```

Repoints `std/location` to `location-ip` or to the manual location. Fails if
the manual location has not been grabbed.

## Daemon

| | |
|---|---|
| refresh | `tidewater-location refresh` |
| watch | `std/public-ip` |
| cadence | 0 (off) |

Input changed: the current ip differs from the one `std/location-ip` points
at. Manual locations are not refreshed by the daemon.

## Settings

`[location]`: `refresh-cadence`.


6. tidewater-weather
===============

## Files

```
{root}/std/weather        → ../cache/weather/{lat}/{lon}     for the lat/lon in std/location

{root}/cache/weather/{lat}/{lon}/
    meta
    current/   temp  feels_like  humidity  cloud  rain  wind  wind_dir  pressure  condition_code  is_day
    forecast/  temp  feels_like  humidity  cloud  rain  rain_chance  wind  wind_dir  condition_code
    daily/     temp_min  temp_max  rain  rain_chance  condition_code  sunrise  sunset
    history/   temp  cloud  rain  wind  condition_code
```

- `{lat}` and `{lon}` are rounded to two decimals (about 1 km) and written
  with two decimals: `cache/weather/52.37/4.89`. Nearby locations share a
  directory.
- One JSON file per quantity. `current/` holds single values, `forecast/` and
  `history/` hourly series, `daily/` one value per day.
- `meta` is written last. A consumer that wants one consistent set monitors
  `std/weather/meta`; a consumer that wants one quantity reads just that file.
- Directories of places no longer used are not removed; deleting them is safe.

| quantity | unit | |
|---|---|---|
| `temp`, `feels_like`, `temp_min`, `temp_max` | °C | |
| `humidity`, `cloud`, `rain_chance` | % | |
| `rain` | mm | precipitation in the hour / day |
| `wind` | km/h | |
| `wind_dir` | ° | direction the wind comes from |
| `pressure` | hPa | |
| `condition_code` | — | WMO weather code (0 clear … 95 thunderstorm); selects the icon |
| `is_day` | — | `true` / `false`; day or night icon |
| `sunrise`, `sunset` | — | UTC time |

Units are fixed; consumers convert.

## Schema

```python
class Meta(BaseModel):
    lat: float                # as requested, unrounded
    lon: float
    timezone: str             # IANA name of the place
    location: Location | None # the location refreshed for, when known
    age: datetime

class Value(BaseModel):       # current/*
    value: float | int | bool
    unit: str | None
    age: datetime

class Point(BaseModel):
    time: datetime            # UTC, start of the hour
    value: float | int | None

class Series(BaseModel):      # forecast/*, history/*
    values: list[Point]       # oldest first
    unit: str | None
    age: datetime

class Day(BaseModel):
    date: date                # local date at the place (meta.timezone)
    value: float | int | datetime | None

class Days(BaseModel):        # daily/*
    values: list[Day]
    unit: str | None
    age: datetime
```

```json
{"value": 6.4, "unit": "°C", "age": "2026-12-13T11:04:05Z"}
```
```json
{"values": [{"time": "2026-12-13T12:00:00Z", "value": 6.9},
            {"time": "2026-12-13T13:00:00Z", "value": 7.1}],
 "unit": "°C", "age": "2026-12-13T11:04:05Z"}
```

`forecast/` starts at the current hour and runs `forecast-days` ahead;
`history/` covers the `history-days` before it; `daily/` covers today and
`forecast-days` ahead. All files of one refresh carry the same `age`.

## Commands

```
tidewater-weather refresh
tidewater-weather refresh {lat} {lon}
tidewater-weather refresh --ip {ip}
tidewater-weather refresh --named {country}/{city}
```

Without arguments: use `std/location`, write `cache/weather/{lat}/{lon}`,
repoint `std/weather` to it. Fails if `std/location` does not exist.
With coordinates, `--ip` or `--named`: write the cache directory for that
place only. `--ip` reads `cache/location/public-ip/{ip}` and `--named` reads
`cache/location/manual/{country}/{city}`; both fail, naming the
`tidewater-location` command to run, if that file does not exist.

One refresh is one provider request (current, hourly, daily and past days).

## Daemon

| | |
|---|---|
| refresh | `tidewater-weather refresh` |
| watch | `std/location` |
| cadence | 30 minutes |

Input changed: the rounded lat/lon of `std/location` differs from the directory
`std/weather` points at. This covers an ip change, `tidewater-location set`, and a
re-grab that moved the place.

## Settings

`[weather]`: `refresh-cadence`, `forecast-days` (7), `history-days` (7).


7. Where this differs from the brainstorm
=========================================

- `cache/location/public-ip-location/{ip}` and `cache/location/manual/{name}`
  were unified to `cache/location/public-ip/{ip}` and
  `cache/location/manual/{country}/{city}`.
- `tidewater-location refresh {ip}` with an explicit ip does not repoint
  `std/location-ip`; that link always means the *current* public ip (rule 6).
- Every daemon takes the cadence as `--refresh-cadence`, including
  `tidewater-weather` (brainstorm: positional) and `tidewater-location` (brainstorm:
  none; default off).
- One config file with a table per daemon instead of a file per daemon.
- Weather gained `meta`, a `daily/` section and extra quantities.
