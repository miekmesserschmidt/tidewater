# Dome of the Rock: design

Status: draft, 2026-12-12. Source: [brainstorm.md](brainstorm.md).

This covers the core, the interface model that plugins fit into, and four interfaces
(location, timezone, weather and sun) with their default plugins. Anything marked
**Decision** is a choice the brainstorm left open; the ones worth a second look are
collected under [Open questions](#open-questions).

## 1. Core

### 1.1 Root

`{root}` resolves in this order: `--root` flag, `$DOMEOFTHEROCK_ROOT`,
`$XDG_STATE_HOME/domeoftherock` (that is `~/.local/state/domeoftherock` when the
variable is unset).

```
{root}/
  std/               symlinks: the stable paths consumers read
  data/{interface}/  files owned by one interface each

{run}/
  events.sock        event bus
  ctl.sock           command socket for the CLI
```

The tree is state that is rewritten every few minutes, so it belongs under the XDG
state directory: it survives a reboot, and consumers have the last known data before
the first refresh completes.

`{run}` is `$XDG_RUNTIME_DIR/domeoftherock` with the default root. With an explicit
root, or when `$XDG_RUNTIME_DIR` is unset, it is `{root}/run`, so two daemons on
different roots never share sockets.

Settings, including which plugin provides each interface, are read from
`$XDG_CONFIG_HOME/domeoftherock/config.toml` (section 2.4). Nothing under `~/.config`
is written by the daemon.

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

Each interface declares one std link: its default target, and the layout `std set`
uses (section 2.2). The four interfaces here declare:

| Link | Default target | `std set` name `home` points at |
|---|---|---|
| `std/location` | `data/location/ip` | `data/location/home` |
| `std/timezone` | `data/timezone/std/utc` | `data/timezone/home/utc` |
| `std/weather` | `data/weather/by_name/std` | `data/weather/by_name/home` |
| `std/sun` | `data/sun/std` | `data/sun/home` |

Links are relative, so the root can be moved. The core watches `std/` with inotify, so
it also sees links changed by hand with `ln -sf`. On startup, and whenever a link or its
target is removed, the core checks the link of every enabled interface. A missing or
dangling link is pointed back at its default and a `std.fallback` event is emitted,
followed by `changed` for the link. A user's link that resolves is never touched, and
neither is a plain file put in place of a link. A disabled interface's link is not
created or checked.

`std set {link} {target}` takes either a name, placed in the link's layout, or a path
under `data/`. The target must exist.

### 1.4 Event bus

`{run}/events.sock` is a stream socket. The daemon writes every event to every connected
client, one JSON object per line. Clients only read.

```json
{"ts": "2026-12-11T09:30:00Z", "source": "location", "type": "changed", "path": "data/location/ip"}
```

| Key | Meaning |
|---|---|
| `ts` | UTC time the event was emitted |
| `source` | Who emitted it: an interface name, or `core` |
| `type` | One of the four types below |
| `path` | The file, link or directory concerned, relative to `{root}` |
| `target` | Only on `core` events: the `data/` path the std path now resolves to |
| `message` | Only on `error` |

`source` is always the interface, never the plugin, so swapping a plugin changes no
event.

| Type | Meaning |
|---|---|
| `changed` | The content at `path` changed, or the link at `path` was re-pointed |
| `removed` | The file, link or directory at `path` no longer exists |
| `std.fallback` | The std link at `path` was missing or dangling and was reset to its default |
| `error` | A refresh of `path` failed; the previous content is still there |

An event is emitted only by the owner of its path: an interface for paths under its own
`data/{interface}/`, the core for paths under `std/`. Who emits and who reacts is
listed in full in [section 7](#7-event-flows).

**Std mirroring.** For every `changed` event from an interface, the core checks whether
the path is reachable through a std link, and if so emits a second `changed` with the
std path. This works for single files and for files inside a linked directory:

| Interface event path | Mirrored as |
|---|---|
| `data/location/ip` | `std/location` |
| `data/timezone/std/utc` | `std/timezone` |
| `data/sun/std/sunrise` | `std/sun/sunrise` |
| `data/weather/by_lat_lon/-26.20/28.05/current/temp` | `std/weather/current/temp` |

A listener that cares about `std/location` therefore subscribes to that one path and
never resolves links itself. When a std link is re-pointed (by `std set`, by hand, by
fallback, or because a link in its chain such as `by_name/std` moved), the core emits a
single `changed` for the link itself, and listeners re-read everything under it.

The core does this synchronously, at the moment an interface emits each event, not as
a queued listener. Weather writes a new cell and then re-points `by_name/std` in one
go; a queued listener would only get to the first file event after the link had
already moved, and would mirror every file of the new cell as well as the link.
Handling each event when it is emitted sees the tree exactly as that event left it, and
puts the mirror directly behind its source event on the bus.

**Delivery.** Inside the daemon there is one ordered stream. Every interface sees every
event, including its own, in the same order, and filters by `path`. An interface
handles one event at a time. There is no replay: on startup an interface subscribes
first, then rebuilds its files from what is on disk, then starts handling events, so
nothing emitted during startup is lost. Socket clients do the same: read the files on
connect, then follow the events.

Commands from the CLI are not events. They reach an interface through the same inbox
as events ([section 1.6](#16-commands-and-refresh)) and show up on the bus only
through the `changed` events they cause.

### 1.5 CLI

Typer app. `daemon`, `events` and `interfaces` run locally; every other command sends
one JSON line to `{run}/ctl.sock` and prints the reply.

```
domeoftherock daemon
domeoftherock events                          # tail the bus
domeoftherock interfaces                      # interfaces, their plugins and contract versions
domeoftherock std set location system         # re-point std/location
domeoftherock refresh [interface]
domeoftherock location set home -26.20 28.05  # an interface's own commands,
domeoftherock location rm home                # generated from its declaration
domeoftherock weather monitor add home data/location/home
domeoftherock weather monitor rm home
```

The commands under an interface's name are generated from the commands it declares
(section 2.2), so a new interface gets its CLI without changes to the core.

### 1.6 Commands and refresh

A command travels from the CLI to an interface in five steps:

1. **CLI to socket.** The CLI connects to `{run}/ctl.sock` and writes one JSON line.
   The `to` field addresses the interface by name; `core` addresses the daemon itself
   (`std set`).

   ```json
   {"to": "weather", "command": "refresh", "args": {}}
   ```

2. **Routing and checking.** The core's control server looks `to` up in the table of
   running interfaces, and checks the command name and arguments against that
   interface's declared commands. An unknown or disabled interface, an unknown command
   or a bad argument is answered immediately with an error; nothing is queued.
3. **Inbox.** The core wraps the request in a `Command` (`name`, `args`, and a
   `reply()` callback) and appends it to the interface's inbox, behind any events
   already waiting. The connection stays open.
4. **Handling.** The interface's frontend reaches the command, does the work, and calls
   `reply()` exactly once. Because it comes through the inbox, a refresh never runs
   in the middle of handling an event, and two refreshes run one after the other.
5. **Reply.** The core writes the reply as one JSON line and closes the connection.
   The CLI prints it and exits 0 on `ok`, 1 otherwise.

   ```json
   {"ok": true, "changed": ["data/weather/by_lat_lon/-26.20/28.05/current/temp"], "errors": []}
   ```

If the daemon is not running the connect fails, and the CLI says so and exits 1. If a
frontend crashes while holding a command, the core replies with the error on its
behalf.

**What refresh does.** Every interface accepts `refresh`. It runs the interface's
normal update immediately, ignoring timers and backoff, and replies when the update has
finished:

| Interface | `refresh` |
|---|---|
| location | Ask the plugin for both locations now, and re-validate every `{name}` file |
| timezone | Recompute every `data/timezone/{name}/utc` |
| weather | Fetch every cell that a name points at, and restart their timers |
| sun | Recompute every `data/sun/{name}` |

`changed` lists the paths whose content actually changed, which are exactly the paths
that got a `changed` event. A refresh that finds nothing new emits no events and
returns an empty list; the files' mtimes are still updated. A failure is reported
twice: in `errors` in the reply, and as the usual `error` event.

Refresh addresses one interface and does not ask the others to refresh. They still
react to whatever changed: `refresh location` that finds new coordinates triggers
timezone, weather and sun through the normal events. The reply does not wait for those
reactions, so `changed` only lists the addressed interface's own paths.

`domeoftherock refresh` with no argument sends the command to each enabled interface
in turn, in dependency order (section 2.2), so that later interfaces refresh against
the new data. For these four that is location, timezone, weather, sun.

## 2. Interfaces and plugins

### 2.1 Terms

Each kind of thing the daemon manages (location, timezone, weather, sun, and later
wifi or display) is an **interface**. An interface is a contract: the files it keeps
under `data/{interface}/`, its std link, the events it emits and reacts to, the
commands it accepts, its settings, and the Python protocol its plugins implement.

A **plugin** implements one interface for one source or system. `openmeteo` and, say,
`metno` would both be weather plugins; `networkmanager` and `iwd` would both be wifi
plugins. The config chooses which plugin provides each interface, and exactly one does
at a time.

**Decision:** one plugin per interface. A setup that wants two sources for one kind of
data, such as GeoClue for the system location and `geoip` for the IP one, gets there
through finer interfaces (an `ip-location` and a `system-location` interface) rather
than several plugins behind one interface. That keeps the config to one `plugin` line
per interface and leaves no question of which plugin answers.

Each interface also has a **frontend**: code shipped with the interface that runs in
the daemon and does everything the contract promises. It owns the interface's files,
handles its events, commands and timers, and calls the plugin only for data or for
actions.

```
consumers ── files, events, ── frontend ──── plugin ──── plugin ──── the world
             commands           (one per     protocol    (chosen in  (web APIs, D-Bus,
             (public contract)  interface)   (plugin     the config)  system files)
                                             contract)
```

**Decision:** plugins provide data, not files. The alternative, where each plugin is a
full daemon task that writes its own files and the core only checks them, would make
every weather plugin reimplement cells, links and the monitor list, and the core could
check paths but not behaviour. With the frontend doing that work once, the files and
events are the same whichever plugin is chosen, and a plugin is typically one class
with one or two methods.

### 2.2 What an interface defines

| Part | Example: weather |
|---|---|
| Name and contract version | `weather`, version 1 |
| Files under `data/{interface}/`, and the format of each | Section 5.2 |
| Std link: default target and `std set` layout | `data/weather/by_name/std`, `data/weather/by_name/{}` |
| Events it emits and reacts to | Section 7 |
| Commands, with typed arguments | `refresh`, `monitor add {name} {path}`, `monitor rm {name}` |
| Settings, the same whichever plugin is used | `interval_minutes`, default 15 |
| Plugin protocol: the methods a plugin provides and the types they return | `fetch(lat, lon) -> Weather` |
| Default plugin | `openmeteo` |
| Interfaces it depends on | `location` |

In code an interface is one definition, registered under the `domeoftherock.interfaces`
entry-point group:

```python
WEATHER = Interface(
    name="weather",
    contract=1,
    protocol=WeatherPlugin,
    frontend=WeatherFrontend,
    settings=WeatherSettings,
    default_plugin="openmeteo",
    link=StdLink(default="data/weather/by_name/std", layout="data/weather/by_name/{}"),
    commands=[
        CommandSpec("refresh"),
        CommandSpec("monitor add", name=str, path=str),
        CommandSpec("monitor rm", name=str),
    ],
    depends_on=["location"],
)
```

The four interfaces here are specified in sections 3 to 6. Section 10 sketches wifi
and display, to show that the same shape fits interfaces that act on the system as well
as those that report on the world.

### 2.3 What a plugin provides

A plugin is a class registered under the `domeoftherock.plugins` entry-point group as
`{interface}.{plugin}`, for example `weather.openmeteo`. It declares the interface and
contract version it implements, and the settings it takes:

```python
class OpenMeteo:
    interface = "weather"
    contract = 1
    quantities = ALL_QUANTITIES  # weather-specific, section 5.4

    @dataclass
    class Settings:
        forecast_url: str = "https://api.open-meteo.com/v1/forecast"
        air_quality_url: str = "https://air-quality-api.open-meteo.com/v1/air-quality"

    def __init__(self, ctx: PluginContext) -> None: ...

    async def fetch(self, lat: float, lon: float) -> Weather: ...
```

`PluginContext` gives a plugin only what it needs to reach the outside world:

| Member | Purpose |
|---|---|
| `settings` | Its `Settings`, filled from `[{interface}.{plugin}]` in the config |
| `http` | The shared `httpx.AsyncClient` |
| `clock` | `now()` and `sleep_until(when)`, as for frontends |
| `log` | A logger named after the plugin |

It has no access to the tree, the bus or the std links. Every plugin method is async.
Besides the methods its interface requires, a plugin may define:

- `start()` and `stop()`, called before first use and at shutdown, for plugins that
  load data or hold a connection;
- `watch()`, an async iterator that yields whenever the plugin learns that its data
  changed, for sources that push (D-Bus signals, a file it watches). The frontend
  treats each as a refresh trigger. What it yields is defined by the interface.

### 2.4 Choosing plugins in the config

`config.toml` has one table per interface. `plugin` names the plugin that provides the
interface; without it the interface's default is used. The other keys are the
interface's settings, and a sub-table named after a plugin holds that plugin's
settings.

```toml
[location]
plugin = "geoip"                    # the default, so this line may be left out
ip_interval_minutes = 30            # an interface setting: the same for any plugin

[location.geoip]                    # used only while geoip provides location
url = "https://ipapi.co/json/"

[weather]
plugin = "metno"                    # take the weather from another source

[weather.metno]
contact = "me@example.com"

[weather.openmeteo]                 # kept for switching back; ignored while unused
forecast_url = "https://api.open-meteo.com/v1/forecast"

[sun]
enabled = false                     # no sun files, no std/sun; sun commands fail
```

Swapping a plugin is a config change and a daemon restart. Nothing a consumer reads
changes: the paths, file formats, std links and events all belong to the interface.

The config is checked strictly at startup. The daemon refuses to start, naming the file
and the problem, when:

- a table names no installed interface (a typo such as `[wheather]`);
- `plugin` names no installed plugin for that interface; the message lists those that
  are installed;
- the chosen plugin implements a different contract version than the interface;
- a setting is unknown or has the wrong type, for the interface or for the chosen
  plugin;
- an enabled interface depends on a disabled one, such as sun without timezone.

Sub-tables of plugins that are not chosen are not checked, so settings for a plugin
that is not installed can stay in the file.

**Decision:** a table for an interface that is not installed is an error, not a
warning. It catches typos, at the cost that removing an interface's package means
removing its table too; the error message names the table.

### 2.5 Loading

At startup the daemon:

1. loads the interface definitions from `domeoftherock.interfaces`;
2. checks the config against them (section 2.4);
3. for each enabled interface, loads the chosen plugin from `domeoftherock.plugins`,
   checks that it declares that interface and contract version and has every method
   the protocol requires, and creates it with its `PluginContext`;
4. checks the std links of the enabled interfaces (section 1.3);
5. starts each interface's frontend with its plugin.

Config mistakes stop the daemon in steps 2 and 3. A plugin that fails to import or to
start is a fault rather than a mistake: its interface does not run, the core emits
`error` for `data/{interface}`, commands to the interface fail with the reason, and the
other interfaces run normally.

The interfaces here live in `domeoftherock.interfaces` and their default plugins in
`domeoftherock_plugins`. Another package can add plugins for these interfaces, or new
interfaces, through the same two entry-point groups.

`domeoftherock interfaces` lists every installed interface with its contract version,
its chosen plugin and the other installed plugins for it. It reads the config and the
entry points directly, so it works without a running daemon.

### 2.6 How the contract is kept

From the strongest guarantee to the weakest:

1. **By construction.** Plugins never write files or emit events; frontends do.
   Whatever a plugin does, the files keep their layout and format and the events stay
   the same.
2. **Checked results.** A frontend checks everything a plugin returns before using it:
   types, ranges, required fields, that times are UTC, that a zone name exists. Every
   plugin call also has a timeout, 60 seconds by default. A failed call (an exception,
   a timeout or a bad result) leaves the files as they were and emits `error` for the
   paths it would have updated. The frontend carries on.
3. **Checked at load.** Interface name, contract version, required methods and
   settings (section 2.5).
4. **Typed protocols.** Each plugin protocol is a typed `Protocol`, and the built-in
   plugins are type-checked against theirs.
5. **Conformance tests.** Each interface ships tests that any plugin can run against
   itself with recorded responses (`domeoftherock.testing`). Every frontend is tested
   with a fake plugin rather than the real one, so its tests also show that another
   plugin would work.

**Contract versions.** An interface's contract version is a whole number. It goes up on
any change that a plugin or a consumer would have to adapt to: a new required method, a
changed return type, a renamed file or a changed format. Additions that need no
adaptation, such as a new optional file, keep the version.

### 2.7 Frontends at run time

A frontend is an asyncio task inside the daemon, one per enabled interface.

```python
class Frontend(Protocol):
    async def run(self, ctx: Context) -> None: ...   # runs until cancelled
```

`Context` provides:

| Member | Purpose |
|---|---|
| `root`, `settings` | The root, and the interface's settings from the config |
| `plugin` | The chosen plugin |
| `call(method, *args)` | Calls a plugin method with the timeout. Returns its result, or raises `PluginError` with the reason |
| `clock` | `now()` and `sleep_until(when)`, in UTC. Tests replace it with a fake clock |
| `http` | A shared `httpx.AsyncClient`. Tests replace its transport, so no test touches the network |
| `inbox()` | See below |
| `post(message)` | Adds a message of the frontend's own, such as a timer firing, to its inbox |
| `publish(path, data)` | Writes a file; emits `changed` |
| `link(path, target)` | Points a symlink; emits `changed` |
| `remove(path)` | Removes a file, link or directory; emits `removed` |
| `adopt(path)` | Announces a file another process wrote; emits `changed` if its content is new. Unlike `publish()` it does not rewrite the file, which would trigger the frontend's own watcher again |
| `error(path, message)` | Emits `error` |

The calls that emit events take root-relative paths, may only touch paths under the
interface's own `data/{interface}/`, and emit nothing when nothing changed.

`inbox()` is an async iterator and the frontend's only input from the daemon. It
yields, in arrival order, every bus `Event`, each `Command` addressed to this
interface, and the frontend's own posted messages. Its timers, its watchers and the
plugin's `watch()` post into it, so a frontend does one thing at a time and needs no
locking.

A frontend whose `run()` raises or returns is restarted after a backoff of 1 second,
doubling on each crash up to 5 minutes, and back to 1 second once it has run for 5
minutes. Its plugin is stopped and started again with it. The core emits `error` for
`data/{interface}`. Commands the frontend had not yet answered are failed, and commands
sent to it during the backoff fail at once. A restarted frontend gets a new inbox:
events from while it was down are not replayed, since it rebuilds its files from disk
when it starts. One interface failing does not stop the others.

## 3. Location interface

Contract version 1. Default plugin `geoip`. Depends on nothing.

### 3.1 Contract

Owns `data/location/`. Every file is `{"lat": <float>, "lon": <float>}`.

| File | Source | Updated |
|---|---|---|
| `ip` | The plugin's location for the public IP | When the network changes, every `ip_interval_minutes`, and when the plugin reports a change |
| `system` | The plugin's location for the system | On startup, and when the plugin reports a change. Absent if the plugin cannot tell |
| `{name}` | The user (CLI) or a third-party writer | By whoever owns it; the frontend writes these only for `location set` |

| Part | Value |
|---|---|
| Std link | `std/location`, default `data/location/ip`, layout `data/location/{}` |
| Commands | `refresh`; `set {name} {lat} {lon}`; `rm {name}` |
| Settings | `ip_interval_minutes`, default 30 |

**`{name}`.** Reserved names are `ip`, `system` and `std`. `location set` rejects them,
and validates that lat is within ±90 and lon within ±180.

The frontend watches `data/location/` with inotify, which is how a file written by a
third-party daemon reaches the bus. A valid file produces `changed`, a deleted one
`removed`. An invalid file produces `error` and no `changed`, so the other interfaces
keep using the last valid coordinates.

### 3.2 Plugin protocol

```python
@dataclass(frozen=True)
class LatLon:
    lat: float  # -90 to 90
    lon: float  # -180 to 180

class LocationPlugin(Protocol):
    async def ip_location(self) -> LatLon: ...
    async def system_location(self) -> LatLon | None: ...  # None: unknown
    # optional: watch() yields "ip" or "system", whichever changed
```

The frontend detects network changes itself, from netlink route and address
notifications, debounced by 5 seconds, so every location plugin gets them. On each of
its triggers it calls `ip_location()`. If the call fails, the last file is left in
place and an `error` event is emitted.

### 3.3 Default plugin: `geoip`

- `ip_location()` asks a geolocation service for the coordinates of the public IP. The
  URL and the names of the latitude and longitude fields in its JSON reply are
  settings (`url`, `lat_field`, `lon_field`), so another service can be used without
  code; free services are rate limited.
- `system_location()`: **Decision:** the coordinates come from the system timezone. The
  plugin reads the zone name from the `/etc/localtime` link and looks up that zone's
  reference coordinates in `zone1970.tab`. That is city-level at best, but it needs no
  network and no extra service, and it makes `data/timezone/system/utc` agree with the
  system clock. A GeoClue plugin would be more precise.
- `watch()` yields `"system"` when `/etc/localtime` is re-pointed, checked every 60
  seconds.

## 4. Timezone interface

Contract version 1. Default plugin `timezonefinder`. Depends on location.

### 4.1 Contract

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

| Part | Value |
|---|---|
| Std link | `std/timezone`, default `data/timezone/std/utc`, layout `data/timezone/{}/utc` |
| Commands | `refresh` |
| Settings | None |

A file is recomputed on two triggers:

1. A `changed` event for the location it follows.
2. A timer set for that zone's `next_transition`, so the offset flips when daylight
   saving starts or ends even if the location never moves.

Since `publish()` skips unchanged content, a location that moves within the same zone
produces no timezone event. When a location is removed, its timezone directory is
removed too.

### 4.2 Plugin protocol

```python
class TimezonePlugin(Protocol):
    async def zone_at(self, lat: float, lon: float) -> str: ...  # IANA name
```

The plugin only names the zone. The frontend checks that the name exists in the
system's zoneinfo database, and computes everything else in the file (offset, DST,
next transition) from zoneinfo itself, so all timezone plugins agree on those.

### 4.3 Default plugin: `timezonefinder`

An offline lookup with the `timezonefinder` library. It loads its data once, in
`start()`, and runs each lookup in a worker thread, since lookups are CPU-bound. No
network is involved.

## 5. Weather interface

Contract version 1. Default plugin `openmeteo`. Depends on location.

### 5.1 Monitor list

`data/weather/monitor` is JSON Lines, one location to keep updated per line:

```json
{"name": "std", "path": "std/location"}
```

That entry is the default and is recreated if the file is missing. `path` is any file in
the location format. The file is edited through the CLI or by hand; the frontend
watches it.

### 5.2 Layout and records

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
and `air_quality`. The first six are required of every plugin; `uv` and `air_quality`
are optional, and their files are absent when the chosen plugin does not provide them.
With all eight, a cell holds 24 files.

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
`snow`, `showers` and `thunderstorm`. The frontend maps them from the WMO code, which
is kept in `code` for consumers that want the finer distinction (for example light
versus heavy rain). A status-bar icon needs only `value`.

Times are UTC. Consumers that want local time read `std/timezone`.

| Part | Value |
|---|---|
| Std link | `std/weather`, default `data/weather/by_name/std`, layout `data/weather/by_name/{}` |
| Commands | `refresh`; `monitor add {name} {path}`; `monitor rm {name}` |
| Settings | `interval_minutes`, default 15 |

### 5.3 Updating

For each monitor entry the frontend resolves `path`, rounds the coordinates, and points
`by_name/{name}` at the cell. A cell is fetched:

- every `interval_minutes` while at least one name points at it,
- immediately when a monitored location moves into it,
- on `domeoftherock refresh weather`.

When a fetch fails, or some quantities fail, the existing files for those quantities
stay, an `error` event is emitted for the cell, and the next attempt backs off up to
the normal interval. Consumers judge freshness by mtime.

A cell that no name points at stops being fetched and is deleted after 24 hours. The
delay avoids refetching when a location flaps between two cells.

When a location moves, the files in the new cell are written first and the `by_name`
link is swapped afterwards (create a new link, rename over the old one), so
`std/weather/current/temp` always resolves to a complete file.

### 5.4 Plugin protocol

```python
class WeatherPlugin(Protocol):
    quantities: frozenset[str]  # what it provides: the six required, plus optional ones

    async def fetch(self, lat: float, lon: float) -> Weather: ...

@dataclass(frozen=True)
class Weather:
    current: dict[str, Record]       # one record per quantity
    hourly: dict[str, list[Record]]  # per quantity: hourly, past and future together
    failed: dict[str, str]           # quantities it could not get this time, and why
```

A `Record` is one of `Value(time, value)`, `Condition(time, code)`,
`Wind(time, speed, direction, gust)` and `AirQuality(time, index, pm2_5, pm10)`, in the
units of the table in section 5.2, so a plugin converts its source's units and its
source's condition codes to WMO codes. The frontend adds `unit`, maps `code` to the
condition name, and splits `hourly` at the current time into `history/` and
`forecast/`, keeping up to 7 days on each side.

Listing a quantity in `failed` rather than raising lets part of a source fail on its
own. Raising fails every quantity of the cell.

### 5.5 Default plugin: `openmeteo`

**Decision:** Open-Meteo. It needs no API key, and a request returns current
conditions, the hourly forecast and the past days together, so `history/` is refetched
each time instead of being accumulated locally. The plugin keeps no state.

A fetch is two requests: the forecast endpoint for everything except `air_quality`, and
the separate air-quality endpoint for that one. If only the air-quality request fails,
`air_quality` is listed in `failed` and the other 21 files still update. The
air-quality forecast is shorter than 7 days; `forecast/air_quality` holds whatever the
service returns. Both URLs are settings.

## 6. Sun interface

Contract version 1. Default plugin `astral`. Depends on location and timezone.

### 6.1 Contract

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

| Part | Value |
|---|---|
| Std link | `std/sun`, default `data/sun/std`, layout `data/sun/{}` |
| Commands | `refresh` |
| Settings | None |

The local date comes from `data/timezone/{name}/utc`, which is why sun depends on
timezone. A directory is recomputed on three triggers:

1. A `changed` event for the location it follows.
2. A `changed` event for that location's timezone file.
3. A timer set for the next local midnight.

Each file changes once a day, so a consumer driving dark mode reads both files, sets
its own timers for the two times, and re-reads on the next `changed` event for
`std/sun/sunrise`.

### 6.2 Plugin protocol

```python
@dataclass(frozen=True)
class SunDay:
    sunrise: datetime | None  # UTC
    sunset: datetime | None   # UTC
    state: Literal["normal", "polar_day", "polar_night"]

class SunPlugin(Protocol):
    async def sun_day(self, lat: float, lon: float, day: date, zone: str) -> SunDay: ...
```

The frontend checks that both times are set exactly when `state` is `"normal"`.

### 6.3 Default plugin: `astral`

Computed offline from lat/lon and the date with the `astral` library. `astral` raises
when the sun does not rise or set; the plugin then decides between `polar_day` and
`polar_night` from the sun's elevation at local noon.

## 7. Event flows

Events only ever flow one way between interfaces, so there are no loops:

```
location ──> timezone ──> sun
    │                      ▲
    ├──────────────────────┘
    └──> weather
```

These arrows are the `depends_on` declarations of section 2.2. Nothing inside the
daemon listens to weather or sun events; those are for outside consumers. The default
location plugin derives the system location from `/etc/localtime`, not from
`data/timezone/`, so timezone never feeds back into location.

The tables below hold whichever plugin is chosen, since only frontends emit events.

### 7.1 What each component emits

| Emitter | Type | Path | When |
|---|---|---|---|
| location | `changed` | `data/location/ip` | An IP lookup returned different coordinates |
| location | `changed` | `data/location/system` | The system location changed |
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
| weather | `error` | `data/weather/by_lat_lon/{lat}/{lon}` | A fetch for the cell failed, wholly or for some quantities |
| sun | `changed` | `data/sun/{name}/{sunrise,sunset}` | The time changed: new day, new location or new timezone |
| sun | `removed` | `data/sun/{name}` | The location was removed |
| core | `changed` | `std/...` | Mirror of an interface's `changed`, or a std link was re-pointed (section 1.4) |
| core | `std.fallback` | `std/{link}` | A std link was missing or dangling and was reset |
| core | `error` | `data/{interface}` | A frontend crashed and is being restarted, or the plugin failed to load or start |

In the timezone and sun rows `{name}` includes `std`, `system` and `ip`. A `removed`
event for a directory covers everything in it; there is no event per file.

A weather refresh emits one event per file that changed, so up to 24 for a cell. In
practice `current/` changes every 15 minutes and `forecast/` and `history/` about once
an hour.

### 7.2 What each component reacts to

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
| core | `changed` from any interface | Emit the std mirror if the path is reachable through a std link |
| core | `removed` from any interface | If a std link now dangles, reset it and emit `std.fallback` and `changed` |

Everything else is ignored, including every `error` and `std.fallback` event: these are
for people and outside tools. An interface never needs `std.fallback`, because the
`changed` that follows it carries the same information.

`std/location` can never be `removed`. The core resets the link first, so listeners see
a `changed` instead.

### 7.3 What starts a flow

Events are only half of the triggers. These come from outside the bus and are where
every chain of events begins:

| Component | Trigger | Possible first event |
|---|---|---|
| location | Netlink address or route change; the `ip_interval_minutes` timer | `changed` `data/location/ip` |
| location | The plugin's `watch()`; with `geoip`, `/etc/localtime` re-pointed | `changed` `data/location/system` or `ip` |
| location | inotify on `data/location/`; `location set` and `location rm` | `changed` or `removed` `data/location/{name}` |
| timezone | Timer at a zone's `next_transition` | `changed` `data/timezone/{name}/utc` |
| weather | The `interval_minutes` timer per cell | `changed` on cell files |
| weather | inotify on `data/weather/monitor`; `weather monitor add/rm` | `changed` `data/weather/monitor` |
| sun | Timer at local midnight per location | `changed` `data/sun/{name}/{sunrise,sunset}` |
| core | inotify on `std/`; `std set` | `changed` `std/{link}` |
| any | `domeoftherock refresh {interface}` | Whatever the refresh changes |

### 7.4 Worked flows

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

## 8. Dependencies

| Used by | Package | For |
|---|---|---|
| Core | `typer` | CLI |
| Core | `httpx` | The shared HTTP client given to plugins |
| Core | `watchfiles` | inotify on `std/`, `data/location/` and the monitor file |
| `location.geoip` | `httpx` | IP lookup |
| `timezone.timezonefinder` | `timezonefinder` | lat/lon to zone name, offline |
| `weather.openmeteo` | `httpx` | Weather requests |
| `sun.astral` | `astral` | Sunrise and sunset, offline |

## 9. Privacy

With the default plugins, two things leave the machine: the public IP goes to the
geolocation service, and the rounded coordinates of each monitored location go to
Open-Meteo. Other plugins send other things, and each plugin's description should say
what. Any interface can be disabled in the config, and with `std/location` pointed at a
named location the location interface makes no request at all.

## 10. Interfaces for later: wifi and display

These are not in this version. They are sketched to check that the interface model
fits interfaces that act on the system, not only those that report on the world. The
difference is commands that change something; the frontend still owns the files, and
after a command it reads the state back from the plugin rather than assuming the
command worked.

**Wifi.** Plugins: `networkmanager`, `iwd`.

| Part | Sketch |
|---|---|
| Files | `data/wifi/status`: `{"connected", "ssid", "signal", "metered"}`; `data/wifi/networks`: JSON Lines of `{"ssid", "signal", "security", "known"}` |
| Std link | `std/wifi`, default `data/wifi` |
| Commands | `refresh`, `scan`, `connect {ssid} [--password]`, `disconnect` |
| Plugin protocol | `status()`, `networks()`, `scan()`, `connect(ssid, password)`, `disconnect()`; `watch()` for the backend's change signals |

**Display.** Plugins: `sway`, `hyprland`, `gnome`.

| Part | Sketch |
|---|---|
| Files | `data/display/outputs/{output}`: `{"enabled", "mode", "scale", "position", "brightness"}` |
| Std link | `std/display`, default `data/display/outputs` |
| Commands | `refresh`, `set {output} [--mode] [--scale] [--position] [--brightness]`, `enable {output}`, `disable {output}` |
| Plugin protocol | `outputs()`, `configure(output, changes)`; `watch()` for hotplug and changes made elsewhere |

## 11. Not in this version

- **Twilight times** (dawn and dusk) alongside sunrise and sunset. `astral` computes
  them, so they would be two more optional files in `data/sun/{name}/`.
- **Apparent temperature**, an optional weather quantity Open-Meteo returns from the
  same request.
- **Network state**: online/offline and metered, as its own interface. The weather
  frontend could then skip fetches on metered links.
- **Contracts as JSON Schema**, so consumers in other languages can validate the files.

## Open questions

1. **Air quality scale.** `air_quality` uses the US index. Open-Meteo also offers the
   European index (0 to 100+), which may be the more familiar one depending on where
   you are.
2. **`system` location source.** Timezone-derived coordinates can be hundreds of
   kilometres off, which matters if someone points weather at it. Is that acceptable
   until a GeoClue plugin exists?
3. **Lists as JSON Lines** rather than a JSON array. Easier for shell tools, but a
   consumer calling `json.load()` on a forecast file will fail.
4. **Cell size.** Two decimals is fine for weather; if the same grid is later reused
   for something finer, it will need revisiting.
5. **The `utc` filename.** `data/timezone/{name}/utc` now holds the zone name and DST
   state as well as the offset. Keep the name from the brainstorm, or have a directory
   with `utc`, `name` and `dst` as separate files in the everything-is-a-file style?
