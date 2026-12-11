# Dome of the Rock: plugin design

Status: draft, 2026-12-11. Source: [brainstorm.md](brainstorm.md).

This covers four plugins (location, timezone, weather and sun) and the small part of the core they depend on. Anything marked **Decision** is a choice the
brainstorm left open; the ones worth a second look are collected under
[Open questions](#open-questions).

## 1. Core contract

The plugins rely on the following from the daemon. This is the whole interface between
core and plugins.

### 1.1 Root

`{root}` resolves in this order: `--root` flag, `$DOMEOFTHEROCK_ROOT`,
`$XDG_STATE_HOME/domeoftherock` (that is `~/.local/state/domeoftherock` when the
variable is unset).

```
{root}/
  std/            symlinks: the stable paths consumers read
  data/{plugin}/  files owned by one plugin each

{run}/
  events.sock     event bus
  ctl.sock        command socket for the CLI
```

The tree is state that is rewritten every few minutes, so it belongs under the XDG
state directory: it survives a reboot, and consumers have the last known data before
the first refresh completes.

`{run}` is `$XDG_RUNTIME_DIR/domeoftherock` with the default root. With an explicit
root, or when `$XDG_RUNTIME_DIR` is unset, it is `{root}/run`, so two daemons on
different roots never share sockets.

Settings (provider URLs, disabled plugins) are read from
`$XDG_CONFIG_HOME/domeoftherock/config.toml`. Nothing under `~/.config` is written by
the daemon. Each plugin has a table named after it, which it receives as its config;
`enabled = false` in that table stops the plugin being loaded.

```toml
[weather]
enabled = false
```

### 1.2 Files

- Every data file is JSON. Single values are one JSON object. Lists are JSON Lines, one
  record per line, so they work with `tail`, `grep` and `jq` and match the event format.
- Writes go through one core helper, `publish(path, data)`. It writes to a temp file in
  the same directory and renames it, so a reader never sees a partial file. If the
  content is unchanged it only updates the file's mtime and emits nothing; otherwise it
  emits a `changed` event.
- Staleness is the file's mtime. Files carry no `updated` field, which keeps
  `data/location/*` exactly `{"lat": ..., "lon": ...}` as specified.
- Paths in events and in the monitor file are relative to `{root}`.

### 1.3 Std links and fallback

| Link | Default target |
|---|---|
| `std/location` | `data/location/ip` |
| `std/timezone` | `data/timezone/std/utc` |
| `std/weather` | `data/weather/by_name/std` |
| `std/sun` | `data/sun/std` |

Links are relative, so the root can be moved. The core watches `std/` with inotify, so
it also sees links changed by hand with `ln -sf`. On startup, and whenever a link or its
target is removed, the core checks each link. A missing or dangling link is pointed back
at its default and a `std.fallback` event is emitted, followed by `changed` for the
link. A user's link that resolves is never touched, and neither is a plain file put in
place of a link.

`std set {link} {target}` takes either a name, placed in the link's layout, or a path
under `data/`. The target must exist.

| Link | `std set` name `home` points at |
|---|---|
| `location` | `data/location/home` |
| `timezone` | `data/timezone/home/utc` |
| `weather` | `data/weather/by_name/home` |
| `sun` | `data/sun/home` |

### 1.4 Event bus

`{run}/events.sock` is a stream socket. The daemon writes every event to every connected
client, one JSON object per line. Clients only read.

```json
{"ts": "2026-12-11T09:30:00Z", "source": "location", "type": "changed", "path": "data/location/ip"}
```

| Key | Meaning |
|---|---|
| `ts` | UTC time the event was emitted |
| `source` | Who emitted it: a plugin name, or `core` |
| `type` | One of the four types below |
| `path` | The file, link or directory concerned, relative to `{root}` |
| `target` | Only on `core` events: the `data/` path the std path now resolves to |
| `message` | Only on `error` |

| Type | Meaning |
|---|---|
| `changed` | The content at `path` changed, or the link at `path` was re-pointed |
| `removed` | The file, link or directory at `path` no longer exists |
| `std.fallback` | The std link at `path` was missing or dangling and was reset to its default |
| `error` | A refresh of `path` failed; the previous content is still there |

An event is emitted only by the owner of its path: a plugin for paths under its own
`data/{plugin}/`, the core for paths under `std/`. Who emits and who reacts is listed
in full in [section 6](#6-event-flows).

**Std mirroring.** For every `changed` event from a plugin, the core checks whether the
path is reachable through a std link, and if so emits a second `changed` with the std
path. This works for single files and for files inside a linked directory:

| Plugin event path | Mirrored as |
|---|---|
| `data/location/ip` | `std/location` |
| `data/timezone/std/utc` | `std/timezone` |
| `data/sun/std/sunrise` | `std/sun/sunrise` |
| `data/weather/by_lat_lon/-26.20/28.05/current/temp` | `std/weather/current/temp` |

A listener that cares about `std/location` therefore subscribes to that one path and
never resolves links itself. When a std link is re-pointed (by `std set`, by hand, by
fallback, or because a link in its chain such as `by_name/std` moved), the core emits a
single `changed` for the link itself, and listeners re-read everything under it.

The core does this synchronously, at the moment a plugin emits each event, not as a
queued listener. Weather writes a new cell and then re-points `by_name/std` in one go;
a queued listener would only get to the first file event after the link had already
moved, and would mirror every file of the new cell as well as the link. Handling each
event when it is emitted sees the tree exactly as that event left it, and puts the
mirror directly behind its source event on the bus.

**Delivery.** Inside the daemon there is one ordered stream. Every plugin sees every
event, including its own, in the same order, and filters by `path`. A plugin handles
one event at a time. There is no replay: on startup a plugin subscribes first, then
rebuilds its files from what is on disk, then starts handling events, so nothing emitted
during startup is lost. Socket clients do the same: read the files on connect, then
follow the events.

Commands from the CLI are not events. They reach a plugin through the same inbox as
events ([section 1.7](#17-commands-and-refresh)) and show up on the bus only through
the `changed` events they cause.

### 1.5 Plugins

A plugin is an asyncio task inside the daemon, discovered through the
`domeoftherock.plugins` entry-point group. The plugins here live in
`domeoftherock_plugins/{location,timezone,weather,sun}`.

```python
class Plugin(Protocol):
    name: str
    async def run(self, ctx: Context) -> None: ...   # runs until cancelled
```

`Context` provides:

| Member | Purpose |
|---|---|
| `root`, `config` | The root, and the plugin's table from `config.toml` |
| `clock` | `now()` and `sleep_until(when)`, in UTC. Tests replace it with a fake clock |
| `http` | A shared `httpx.AsyncClient`. Tests replace its transport, so no test touches the network |
| `inbox()` | See below |
| `post(message)` | Adds a message of the plugin's own, such as a timer firing, to its inbox |
| `publish(path, data)` | Writes a file; emits `changed` |
| `link(path, target)` | Points a symlink; emits `changed` |
| `remove(path)` | Removes a file, link or directory; emits `removed` |
| `adopt(path)` | Announces a file another process wrote; emits `changed` if its content is new. Unlike `publish()` it does not rewrite the file, which would trigger the plugin's own watcher again |
| `error(path, message)` | Emits `error` |

The calls that emit events take root-relative paths, may only touch paths under the
plugin's own `data/{plugin}/`, and emit nothing when nothing changed.

`inbox()` is an async iterator and the plugin's only input from the daemon. It yields,
in arrival order, every bus `Event`, each `Command` addressed to this plugin, and the
plugin's own posted messages. The plugin's timers and watchers post into it, so a
plugin does one thing at a time and needs no locking.

A plugin whose `run()` raises or returns is restarted after a backoff of 1 second,
doubling on each crash up to 5 minutes, and back to 1 second once it has run for 5
minutes. The core emits `error` for `data/{plugin}`. Commands the plugin had not yet
answered are failed, and commands sent to it during the backoff fail at once. A
restarted plugin gets a new inbox: events from while it was down are not replayed,
since it rebuilds its files from disk when it starts. One plugin failing does not stop
the others.

### 1.6 CLI

Typer app. Every command except `daemon` and `events` sends one JSON line to
`{run}/ctl.sock` and prints the reply.

```
domeoftherock daemon
domeoftherock events                          # tail the bus
domeoftherock std set location system         # re-point std/location
domeoftherock location set home -26.20 28.05
domeoftherock location rm home
domeoftherock weather monitor add home data/location/home
domeoftherock weather monitor rm home
domeoftherock refresh [location|timezone|weather|sun]
```

### 1.7 Commands and refresh

A command travels from the CLI to a plugin in five steps:

1. **CLI to socket.** The CLI connects to `{run}/ctl.sock` and writes one JSON line.
   The `to` field addresses the plugin by its `name`; `core` addresses the daemon
   itself (`std set`).

   ```json
   {"to": "weather", "command": "refresh", "args": {}}
   ```

2. **Routing.** The core's control server looks `to` up in the table of running
   plugins, the same table built from the entry points at startup. An unknown or
   disabled name is answered immediately with an error; nothing is queued.
3. **Inbox.** The core wraps the request in a `Command` (`name`, `args`, and a
   `reply()` callback) and appends it to that plugin's inbox, behind any events already
   waiting. The connection stays open.
4. **Handling.** The plugin's loop reaches the command, does the work, and calls
   `reply()` exactly once. Because it comes through the inbox, a refresh never runs
   in the middle of handling an event, and two refreshes run one after the other.
5. **Reply.** The core writes the reply as one JSON line and closes the connection.
   The CLI prints it and exits 0 on `ok`, 1 otherwise.

   ```json
   {"ok": true, "changed": ["data/weather/by_lat_lon/-26.20/28.05/current/temp"], "errors": []}
   ```

If the daemon is not running the connect fails, and the CLI says so and exits 1. If a
plugin crashes while holding a command, the core replies with the error on its behalf.

**What refresh does.** It runs the plugin's normal update immediately, ignoring timers
and backoff, and replies when the update has finished:

| Plugin | `refresh` |
|---|---|
| location | Look up the IP now, re-read the system timezone, re-validate every `{name}` file |
| timezone | Recompute every `data/timezone/{name}/utc` |
| weather | Fetch every cell that a name points at, and restart their 15-minute timers |
| sun | Recompute every `data/sun/{name}` |

`changed` lists the paths whose content actually changed, which are exactly the paths
that got a `changed` event. A refresh that finds nothing new emits no events and
returns an empty list; the files' mtimes are still updated. A failure is reported
twice: in `errors` in the reply, and as the usual `error` event.

Refresh addresses one plugin and does not ask the others to refresh. They still react
to whatever changed: `refresh location` that finds new coordinates triggers timezone,
weather and sun through the normal events. The reply does not wait for those reactions, so
`changed` only lists the addressed plugin's own paths.

`domeoftherock refresh` with no argument sends the command to each plugin in turn, in
the order location, timezone, weather, sun, so that later plugins refresh against the
new coordinates.

## 2. Location plugin

Owns `data/location/`. Every file is `{"lat": <float>, "lon": <float>}`.

| File | Source | Updated |
|---|---|---|
| `ip` | IP geolocation over HTTPS | Every 30 minutes, and when the network changes |
| `system` | The system's own idea of location | On startup, and when `/etc/localtime` changes |
| `{name}` | The user (CLI) or a third-party writer | By whoever owns it; the plugin writes these only for `location set` |

**`ip`.** The plugin asks a geolocation service for the coordinates of the public IP.
The provider URL is configurable, since free providers are rate limited. Network changes
are detected from netlink route/address notifications; the 30-minute poll covers
anything that misses. If a lookup fails, the last file is left in place and an `error`
event is emitted.

**`system`.** **Decision:** the coordinates come from the system timezone. The plugin
reads the zone name from the `/etc/localtime` link and looks up that zone's reference
coordinates in `zone1970.tab`. That is city-level at best, but it needs no network and
no extra service, and it makes `data/timezone/system/utc` agree with the system clock.
GeoClue would be more precise and can be added later as a preferred source.

**`{name}`.** Reserved names are `ip`, `system` and `std`. `location set` rejects them,
and validates that lat is within ±90 and lon within ±180.

The plugin watches `data/location/` with inotify, which is how a file written by a
third-party daemon reaches the bus. A valid file produces `changed`, a deleted one
`removed`. An invalid file produces `error` and no `changed`, so the other plugins keep
using the last valid coordinates.

## 3. Timezone plugin

Owns `data/timezone/`. It keeps one file per location:

| File | Follows |
|---|---|
| `std/utc` | `std/location` |
| `system/utc` | `data/location/system` |
| `ip/utc` | `data/location/ip` |
| `{name}/utc` | `data/location/{name}` |

**Decision:** the brainstorm lists only `std`, `system` and `ip`. Named locations get a
timezone as well, since it costs nothing and weather records for a named location need
it.

File format:

```json
{"tz": "Africa/Johannesburg", "utc": "UTC+2", "offset_seconds": 7200, "dst": false,
 "next_transition": null}
```

`utc` is the display string the brainstorm asks for. `offset_seconds` is there so
consumers don't parse it. `next_transition` is the ISO time of the next offset change,
or `null` for zones without one.

The zone name comes from an offline lat/lon lookup (`timezonefinder`); the offset and
DST state come from the standard library's `zoneinfo`. No network is involved.

A file is recomputed on two triggers:

1. A `changed` event for the location it follows.
2. A timer set for that zone's `next_transition`, so the offset flips when daylight
   saving starts or ends even if the location never moves.

Since `publish()` skips unchanged content, a location that moves within the same zone
produces no timezone event. When a location is removed, its timezone directory is
removed too.

## 4. Weather plugin

Owns `data/weather/`. It watches the bus and refetches when a monitored location
changes.

### 4.1 Monitor list

`data/weather/monitor` is JSON Lines, one location to keep updated per line:

```json
{"name": "std", "path": "std/location"}
```

That entry is the default and is recreated if the file is missing. `path` is any file in
the location format. The file is edited through the CLI or by hand; the plugin watches
it.

### 4.2 Layout

```
data/weather/
  monitor
  by_name/{name}  ->  ../by_lat_lon/{lat}/{lon}
  by_lat_lon/{lat}/{lon}/
    current/{quantity}     one record
    forecast/{quantity}    hourly, next 7 days
    history/{quantity}     hourly, past 7 days
```

`{quantity}` is one of `temp`, `cloud`, `rain`, `condition`, `wind`, `humidity`, `uv`
and `air_quality`, so each cell holds 24 files.

**Decision:** `{lat}` and `{lon}` are rounded to two decimals (about 1 km), for example
`by_lat_lon/-26.20/28.05`. Without rounding, every small shift in an IP-derived location
would create a new directory and a new fetch. Two names that round to the same cell
share one directory and one request.

Every record has `time`, `value` and `unit`. Three quantities add keys of their own:

```json
{"time": "2026-12-11T10:00:00Z", "value": 24.3, "unit": "°C"}
```

| File | `value` | `unit` | Extra keys |
|---|---|---|---|
| `temp` | Air temperature at 2 m | `°C` | |
| `cloud` | Total cloud cover | `%` | |
| `rain` | Precipitation in the hour ending at `time` | `mm` | |
| `condition` | Summary name, see below | `null` | `code`: the WMO weather code |
| `wind` | Wind speed at 10 m | `km/h` | `direction` in degrees, `gust` in km/h |
| `humidity` | Relative humidity at 2 m | `%` | |
| `uv` | UV index | `null` | |
| `air_quality` | US air quality index, 0 to 500 | `null` | `pm2_5` and `pm10` in µg/m³ |

`condition` values are `clear`, `partly_cloudy`, `cloudy`, `fog`, `drizzle`, `rain`,
`snow`, `showers` and `thunderstorm`. They are a fixed mapping from the WMO code, which
is kept in `code` for consumers that want the finer distinction (for example light
versus heavy rain). A status-bar icon needs only `value`.

Times are UTC. Consumers that want local time read `std/timezone`.

### 4.3 Updating

**Decision:** the data source is Open-Meteo. It needs no API key, and a request returns
current conditions, the hourly forecast and the past days together, so `history/` is
refetched each time instead of being accumulated locally. The plugin has no state to
lose across restarts.

A refresh of one cell is two requests: the forecast endpoint for everything except
`air_quality`, and the separate air-quality endpoint for that one. They succeed or fail
independently, so an air-quality outage leaves the other 21 files updating. The
air-quality forecast is shorter than 7 days; `forecast/air_quality` holds whatever the
service returns.

For each monitor entry the plugin resolves `path`, rounds the coordinates, and points
`by_name/{name}` at the cell. A cell is fetched:

- every 15 minutes while at least one name points at it,
- immediately when a monitored location moves into it,
- on `domeoftherock refresh weather`.

When a fetch fails, the existing files stay, an `error` event is emitted, and the next
attempt backs off up to the normal interval. Consumers judge freshness by mtime.

A cell that no name points at stops being fetched and is deleted after 24 hours. The
delay avoids refetching when a location flaps between two cells.

When a location moves, the files in the new cell are written first and the `by_name`
link is swapped afterwards (create a new link, rename over the old one), so
`std/weather/current/temp` always resolves to a complete file.

## 5. Sun plugin

Owns `data/sun/`. Like timezone, it keeps one directory per location: `std`, `system`,
`ip` and each `{name}`.

```
data/sun/{name}/sunrise
data/sun/{name}/sunset
```

Each file is a single record for the current local date at that location:

```json
{"time": "2026-12-11T03:07:00Z"}
```

Times are UTC, as in the weather files. Near the poles the sun may not rise or set on
a given day; then `time` is `null` and a `state` key is `"polar_day"` or
`"polar_night"`.

The times are computed offline from lat/lon and the date (`astral`), with no network.
The local date comes from `data/timezone/{name}/utc`, so this plugin depends on
timezone. A directory is recomputed on three triggers:

1. A `changed` event for the location it follows.
2. A `changed` event for that location's timezone file.
3. A timer set for the next local midnight.

Each file changes once a day, so a consumer driving dark mode reads both files, sets
its own timers for the two times, and re-reads on the next `changed` event for
`std/sun/sunrise`.

## 6. Event flows

Events only ever flow one way, so there are no loops:

```
location ──> timezone ──> sun
    │                      ▲
    ├──────────────────────┘
    └──> weather
```

Nothing inside the daemon listens to weather or sun events; those are for outside
consumers. The system location is derived from `/etc/localtime`, not from
`data/timezone/`, so timezone never feeds back into location.

### 6.1 What each component emits

| Emitter | Type | Path | When |
|---|---|---|---|
| location | `changed` | `data/location/ip` | An IP lookup returned different coordinates |
| location | `changed` | `data/location/system` | The system timezone changed |
| location | `changed` | `data/location/{name}` | `location set`, or an outside process wrote a valid file |
| location | `removed` | `data/location/{name}` | `location rm`, or an outside process deleted the file |
| location | `error` | `data/location/ip` | The IP lookup failed |
| location | `error` | `data/location/{name}` | An outside process wrote an invalid file |
| timezone | `changed` | `data/timezone/{name}/utc` | The zone, offset or DST state for that location changed |
| timezone | `removed` | `data/timezone/{name}` | The location was removed |
| weather | `changed` | `data/weather/by_lat_lon/{lat}/{lon}/{current,forecast,history}/{quantity}` | A fetch returned different data for that file |
| weather | `changed` | `data/weather/by_name/{name}` | The name was pointed at a cell, or moved to another one |
| weather | `changed` | `data/weather/monitor` | `weather monitor add/rm`, or the file was edited by hand |
| weather | `removed` | `data/weather/by_name/{name}` | The name left the monitor list, or its location was removed |
| weather | `removed` | `data/weather/by_lat_lon/{lat}/{lon}` | An unused cell was deleted after 24 hours |
| weather | `error` | `data/weather/by_lat_lon/{lat}/{lon}` | A fetch for the cell failed |
| sun | `changed` | `data/sun/{name}/{sunrise,sunset}` | The time changed: new day, new location or new timezone |
| sun | `removed` | `data/sun/{name}` | The location was removed |
| core | `changed` | `std/...` | Mirror of a plugin `changed`, or a std link was re-pointed (section 1.4) |
| core | `std.fallback` | `std/{link}` | A std link was missing or dangling and was reset |
| core | `error` | `data/{plugin}` | A plugin crashed and is being restarted |

In the timezone and sun rows `{name}` includes `std`, `system` and `ip`. A `removed`
event for a directory covers everything in it; there is no event per file.

A weather refresh emits one event per file that changed, so up to 24 for a cell. In
practice `current/` changes every 15 minutes and `forecast/` and `history/` about once
an hour.

### 6.2 What each component reacts to

| Listener | Type and path | Reaction |
|---|---|---|
| timezone | `changed` `data/location/{name}` | Recompute `data/timezone/{name}/utc` |
| timezone | `changed` `std/location` | Recompute `data/timezone/std/utc` |
| timezone | `removed` `data/location/{name}` | Remove `data/timezone/{name}` |
| weather | `changed` on the `path` of a monitor entry | Resolve the cell again. If it differs, fetch the new cell, then re-point `by_name/{name}` |
| weather | `removed` on the `path` of a monitor entry | Remove `by_name/{name}`. The entry stays in the monitor list and the link comes back when the location does |
| sun | `changed` `data/location/{name}` or `data/timezone/{name}/utc` | Recompute `data/sun/{name}` |
| sun | `changed` `std/location` or `data/timezone/std/utc` | Recompute `data/sun/std` |
| sun | `removed` `data/location/{name}` | Remove `data/sun/{name}` |
| core | `changed` from any plugin | Emit the std mirror if the path is reachable through a std link |
| core | `removed` from any plugin | If a std link now dangles, reset it and emit `std.fallback` and `changed` |

Everything else is ignored, including every `error` and `std.fallback` event: these are
for people and outside tools. A plugin never needs `std.fallback`, because the `changed`
that follows it carries the same information.

`std/location` can never be `removed`. The core resets the link first, so listeners see
a `changed` instead.

### 6.3 What starts a flow

Events are only half of the triggers. These come from outside the bus and are where
every chain of events begins:

| Component | Trigger | Possible first event |
|---|---|---|
| location | Netlink address or route change; 30-minute timer | `changed` `data/location/ip` |
| location | `/etc/localtime` changed | `changed` `data/location/system` |
| location | inotify on `data/location/`; `location set` and `location rm` | `changed` or `removed` `data/location/{name}` |
| timezone | Timer at a zone's `next_transition` | `changed` `data/timezone/{name}/utc` |
| weather | 15-minute timer per cell | `changed` on cell files |
| weather | inotify on `data/weather/monitor`; `weather monitor add/rm` | `changed` `data/weather/monitor` |
| sun | Timer at local midnight per location | `changed` `data/sun/{name}/{sunrise,sunset}` |
| core | inotify on `std/`; `std set` | `changed` `std/{link}` |
| any | `domeoftherock refresh {plugin}` | Whatever the refresh changes |

### 6.4 Worked flows

Each line is one event on the bus, in order. Indented lines are the reactions to the
line above them.

**The machine moves to another network**, with `std/location` at its default:

```
location  changed  data/location/ip                      netlink trigger, new coordinates
core      changed  std/location                          mirror
  timezone  changed  data/timezone/ip/utc                only if the zone differs
  timezone  changed  data/timezone/std/utc               only if the zone differs
  core      changed  std/timezone                        mirror
  sun       changed  data/sun/ip/{sunrise,sunset}
  sun       changed  data/sun/std/{sunrise,sunset}
  core      changed  std/sun/{sunrise,sunset}            mirror
  weather   changed  data/weather/by_lat_lon/.../...     new cell fetched, up to 24 events
  weather   changed  data/weather/by_name/std            link moved to the new cell
  core      changed  std/weather                         one event for the link
```

Sun reacts to the location event and again to the timezone event. The second run
normally produces the same times and emits nothing. Weather's events arrive last
because they wait on the network.

**The user runs `std set location home`:**

```
core      changed  std/location                          target: data/location/home
  timezone  changed  data/timezone/std/utc
  core      changed  std/timezone
  sun       changed  data/sun/std/{sunrise,sunset}
  core      changed  std/sun/{sunrise,sunset}
  weather   changed  data/weather/by_lat_lon/.../...     only if home's cell was not already fetched
  weather   changed  data/weather/by_name/std            link moved to home's cell
  core      changed  std/weather
```

**The user runs `location rm home`** while `std/location` points at it:

```
location  removed       data/location/home
  timezone  removed       data/timezone/home
  sun       removed       data/sun/home
  weather   removed       data/weather/by_name/home      if home was monitored
  core      std.fallback  std/location                   target: data/location/ip
  core      changed       std/location
    ...                                                  continues as the previous flow
```

**Daylight saving starts** at a location that has not moved:

```
timezone  changed  data/timezone/{name}/utc              timer trigger
  sun       (recomputes; the local date is unchanged, so no event)
```

**Local midnight passes:**

```
sun       changed  data/sun/{name}/{sunrise,sunset}      timer trigger
```

## 7. Dependencies

| Package | Used for |
|---|---|
| `typer` | CLI |
| `httpx` | IP lookup and weather requests |
| `timezonefinder` | lat/lon to zone name, offline |
| `astral` | Sunrise and sunset, offline |
| `watchfiles` | inotify on `std/`, `data/location/` and the monitor file |

## 8. Privacy

Two things leave the machine: the public IP goes to the geolocation provider, and the
rounded coordinates of each monitored location go to Open-Meteo. Both plugins can be
disabled in config, and with `std/location` pointed at a named location the daemon
makes no location request at all.

## 9. Not in this version

- **Twilight times** (dawn and dusk) alongside sunrise and sunset. `astral` computes
  them, so they are two more files in `data/sun/{name}/` when wanted.
- **Apparent temperature**, from the same weather request.
- **Network state**: online/offline and metered. Location already watches netlink, and
  the weather plugin could skip fetches on metered links.

## Open questions

1. **Air quality scale.** `air_quality` uses the US index. Open-Meteo also offers the
   European index (0 to 100+), which may be the more familiar one depending on where
   you are.
2. **`system` location source.** Timezone-derived coordinates can be hundreds of
   kilometres off, which matters if someone points weather at it. Is that acceptable
   until GeoClue support exists?
3. **Lists as JSON Lines** rather than a JSON array. Easier for shell tools, but a
   consumer calling `json.load()` on a forecast file will fail.
4. **Cell size.** Two decimals is fine for weather; if the same grid is later reused
   for something finer, it will need revisiting.
5. **The `utc` filename.** `data/timezone/{name}/utc` now holds the zone name and DST
   state as well as the offset. Keep the name from the brainstorm, or have a directory
   with `utc`, `name` and `dst` as separate files in the everything-is-a-file style?
