# Dome of the Rock: implementation plan

Status: draft, 2026-12-12. Implements [design.md](design.md); section numbers below
refer to it.

## Status

| Milestone | State |
|---|---|
| M0 Scaffolding | Done, `1d1dea0` |
| M1 Tree | Done, `3f27abe` |
| M2 Bus and plugin host | Done, `bd95839` |
| M3 Std links | Done, `5a77967` |
| M4 Interfaces | Next |
| M5 to M10 | Not started |

### Changes since M0 to M3 were built

The design now splits every kind of plugin into an **interface** (a strict contract,
with a frontend that owns the files and events) and swappable **plugins** chosen per
interface in the config (design section 2). Code that exists is reworked in M4:

| Built in | Now | Change in M4 |
|---|---|---|
| M2 `plugin.py`: `Plugin` protocol, `Context` | The frontend runtime (design 2.7) | Rename to `frontend.py` and `Frontend`; `Context` gains `plugin`, `settings` and `call()` |
| M2 `host.py`: one task per plugin entry point | One task per enabled interface | Runs frontends; the plugin is loaded by the new `registry.py` |
| M2 `config.py`: a table per plugin, `enabled` | A table per interface, `plugin` and settings (design 2.4) | Settings checked against declared dataclasses |
| M3 `std.py`: the `LINKS` table | Each interface declares its std link | Links come from the enabled interfaces |
| M0 stub plugins in `domeoftherock_plugins/{name}/` | Interfaces in `domeoftherock/interfaces/`, plugins in `domeoftherock_plugins/{interface}/` | Entry points re-registered under two groups |

## Order of work

```
M0 scaffolding ── M1 tree ── M2 bus and host ── M3 std links     (done)
 └─ M4 interfaces ── M5 sockets and CLI
                       ├─ M6 location
                       ├─ M7 timezone ── M8 sun
                       └─ M9 weather
                             └─ M10 end to end
```

M4 and M5 finish the core and go in order: the control server and the generated CLI in
M5 need the command declarations from M4. After M5 the interfaces only talk to each
other through files and events, so M6, M7 and M9 can be built in any order or in
parallel. M8 needs M7's file format.

Each interface milestone has two parts that can also be built separately: the
interface's frontend, tested with a fake plugin, and its default plugin, tested with
the interface's conformance checks. Each milestone ends with the daemon in a runnable
state.

## Target layout

```
domeoftherock/
  __init__.py       main()
  cli.py            typer app; interface commands generated from declarations (1.5)
  paths.py          root, run and config resolution (1.1)
  config.py         config.toml: interface tables, plugin choice, settings (2.4)
  tree.py           publish, link, remove, adopt (1.2)
  events.py         Event, Bus (1.4)
  interface.py      Interface, StdLink, CommandSpec, PluginContext, PluginError (2.2, 2.3)
  registry.py       discovery, config checks, plugin loading (2.4, 2.5)
  frontend.py       Frontend, Context, Command, Clock (2.7)
  host.py           inboxes, supervision, plugin start/stop/watch (2.7)
  std.py            default links, fallback, mirroring (1.3, 1.4)
  sockets.py        events server, ctl server, client (1.4, 1.6)
  daemon.py         wiring, signals, shutdown
  testing.py        FakeClock, fake plugins, conformance checks (2.6)
  interfaces/
    location/       __init__.py (definition), contract.py, frontend.py, netlink.py (3)
    timezone/       __init__.py, contract.py, frontend.py, zones.py (4)
    weather/        __init__.py, contract.py, frontend.py, cells.py, conditions.py (5)
    sun/            __init__.py, contract.py, frontend.py (6)
domeoftherock_plugins/
  location/geoip.py
  timezone/tzfinder.py
  weather/openmeteo.py
  sun/astral_sun.py
tests/
  core/, interfaces/, plugins/, flows/, fixtures/
```

Test file names stay unique across directories (`test_weather_frontend.py`,
`test_openmeteo.py`), since pytest's default import mode cannot have two test modules
with the same name.

## M0. Scaffolding (done)

**Build**

- Create the `domeoftherock/` package beside `domeoftherock_plugins/`. Both ship in one
  distribution. `uv_build` looks for a single module under `src/` by default, so set
  `[tool.uv.build-backend]` `module-root = ""` and
  `module-name = ["domeoftherock", "domeoftherock_plugins"]`.
- Add dependencies: `typer`, `httpx`, `timezonefinder`, `astral`, `watchfiles`. Dev
  group: `pytest`, `pytest-asyncio`, `ruff`.
- Register the four plugins under `[project.entry-points."domeoftherock.plugins"]`.
- `cli.py` with the typer app and `--root`; `main()` calls it.
- First commit, with a `.gitignore`.

**Done when** `uv sync` succeeds, `uv run domeoftherock --help` prints the command list,
and `uv run pytest` runs an empty suite.

## M1. Tree (done)

**Build**

- `paths.py`: resolve `{root}` and `{run}` exactly as in 1.1, including the
  `{root}/run` case for an explicit root. Create directories with mode 0700.
- `tree.py`: the four operations, all taking root-relative paths and returning whether
  anything changed.
  - `publish(path, data)`: a dict becomes one JSON object, a list becomes JSON Lines.
    Temp file in the same directory, `os.replace`. Unchanged content only gets
    `os.utime`.
  - `link(path, target)`: relative symlink, swapped atomically by creating a temp link
    and renaming it over the old one.
  - `remove(path)`: file, link or whole directory.
  - `adopt(path)`: compare against the last announced content hash.
- Reject any path that escapes the root.

**Tests** Unchanged publish keeps content and bumps mtime. A reader looping on a file
during repeated publishes never sees invalid JSON. Link swap never leaves a missing
link. `..` paths are refused.

## M2. Bus and plugin host (done)

**Build**

- `events.py`: the `Event` dataclass with the keys from 1.4 and its one-line JSON
  form. `Bus.emit()` appends to every subscriber's queue in one total order.
- `plugin.py`: `Plugin` protocol, `Command` with `reply()`, `Clock`, and `Context`.
  The `Context` tree calls wrap M1 and emit `changed` or `removed` with the plugin's
  name as `source`. A plugin may only write under its own `data/{name}/`.
- `host.py`: discover plugins, one inbox per plugin, subscribe before `run()`,
  supervise with backoff capped at 5 minutes.
- `config.py`: load `config.toml`, hand each plugin its own table.

M4 turns the `Plugin` protocol of this milestone into the frontend runtime.

**Tests** With two toy plugins: both see events in the same order; a plugin sees its
own events; a crash produces `error`, a restart, and leaves the other plugin running;
a command queued behind events is handled after them; writing outside the plugin's
directory raises.

## M3. Std links (done)

**Build** `std.py`, run by the core as a synchronous bus tap rather than a queued
subscriber, so it sees the tree as each event left it (design 1.4). Default links,
fallback, mirroring through link chains, `watchfiles` on `std/` for hand edits, and
`set(link, target)` for the CLI.

**Tests** The four rows of the mirroring table in 1.4. A link through `by_name/std`
emits one `changed` for `std/weather` when the inner link moves. Removing a target
produces `std.fallback` then `changed`. A valid user link is left alone across a
restart.

## M4. Interfaces

Design section 2. Turns M2's plugins into interfaces with a frontend and a chosen
plugin, and writes down the four contracts. The frontends stay stubs until M6 to M9.

**Build**

1. **`interface.py`**: `Interface` with the fields of design 2.2; `StdLink(default,
   layout)`; `CommandSpec(name, **args)` with typed arguments (`str`, `int`, `float`,
   `bool`, optional by giving a default) and a `check(args)` that returns the
   converted arguments or raises with a message naming the bad one; `PluginContext`;
   `PluginError`.
2. **Settings.** Interfaces and plugins declare their settings as dataclasses.
   `config.py` builds them from the tables: unknown key or wrong type raises
   `ConfigError` (an `int` is accepted for a `float`); a missing key takes the default.
   In an interface's table, keys holding a table are plugin sub-tables and are skipped.
3. **`registry.py`**:
   - discover interfaces from `domeoftherock.interfaces`, and plugins from
     `domeoftherock.plugins` named `{interface}.{plugin}`. An entry-point name without
     a dot, or naming an interface that is not installed, is logged and ignored;
   - check the config, raising `ConfigError` for each case in design 2.4;
   - for each enabled interface, load the chosen plugin and check its `interface`,
     `contract` and protocol members (an `isinstance` check against the protocol made
     `runtime_checkable`, reporting the missing members by name);
   - build the plugin with its `PluginContext`;
   - keep `discover()` (reads entry points) apart from `select(config, interfaces,
     plugins)` (pure), so tests pass in toy interfaces and plugins.
4. **Frontend runtime.** Rename `plugin.py` to `frontend.py` and `Plugin` to
   `Frontend`. `Context` gains `plugin`, `settings` (replacing `config`) and
   `call(method, *args)`. `call()` applies the timeout (60 seconds, settable per
   interface) and turns any exception or timeout into `PluginError`. The ownership
   check uses the interface name; its logic is unchanged.
5. **Host.** Runs one frontend per enabled interface. It calls the plugin's `start()`
   before the frontend runs and `stop()` after, including around a frontend restart.
   If the plugin has `watch()`, it runs it as a task that posts each value into the
   inbox; a failing `watch()` emits `error` and ends, and the frontend carries on with
   its own triggers. A plugin that fails to import, build or start leaves its
   interface not running, emits `error` for `data/{interface}`, and makes commands to
   that interface fail with the reason.
6. **Std.** Replace the `LINKS` table with the `link` declarations of the enabled
   interfaces. `std set` uses their layouts.
7. **The four contracts**, from design sections 3 to 6, each in
   `interfaces/{name}/contract.py`: the record dataclasses, the plugin protocol, the
   settings, and the validation function that the frontend will run on every plugin
   result. `interfaces/{name}/__init__.py` holds the `Interface` definition. The
   frontends are stubs that answer `refresh` with "not implemented yet (M6)" and so
   on. The default plugins are stubs that declare their interface and contract and
   raise `NotImplementedError` from their methods; the stub frontends never call them.
8. **Entry points.** Register the four interfaces under `domeoftherock.interfaces` and
   the four default plugins as `location.geoip`, `timezone.timezonefinder`,
   `weather.openmeteo` and `sun.astral`.
9. **`domeoftherock interfaces`**: for each installed interface its contract version,
   whether it is enabled, the chosen plugin and the other installed plugins. Reads the
   config and entry points; no daemon needed.
10. **`testing.py`**: move `FakeClock` here from `tests/helpers.py`, since plugin
    packages need it too. Add a scriptable fake plugin per interface, and
    `check_plugin(interface, plugin, cases)`, which runs a plugin's methods on given
    inputs and validates each result with the interface's validation function. Each
    plugin milestone supplies its cases.
11. **Type checking.** Add `pyright` to the dev group. Each built-in plugin module ends
    with a one-line static check that assigns the plugin to its protocol type, so
    `uv run pyright` fails if a plugin drifts from its contract.
12. Update the "not implemented yet" milestone numbers in the CLI and stubs.

**Tests**

- A toy interface `echo`, whose frontend publishes `data/echo/value` from
  `plugin.value()`, and two toy plugins `echo.a` and `echo.b`. Choosing either in the
  config gives the same path and the same events, with `source` `echo` both times.
- Each config error of design 2.4 gives `ConfigError` with a message naming the
  problem; the unknown-plugin message lists the installed ones.
- A plugin with the wrong contract version, or missing a protocol method, is refused.
- A plugin that fails to build or start: its interface does not run, `error` is
  emitted, a command to it fails with the reason, and the other interface runs.
- `call()`: an exception and a timeout both become `PluginError`; the frontend keeps
  running.
- `watch()` values arrive in the inbox; `start()` and `stop()` run around the frontend
  and again around its restart.
- With `[sun] enabled = false`, `std/sun` is not created.
- `CommandSpec.check` converts and rejects arguments.
- `domeoftherock interfaces` lists the four installed interfaces and their plugins.

**Done when** the daemon starts with the four interfaces, each with its default stub
plugin. `domeoftherock interfaces` lists them. Setting `plugin = "nope"` under
`[weather]` makes the daemon refuse to start, listing `openmeteo` as the installed
choice. With `[sun] enabled = false` there is no `std/sun`.

**Check first:** that `isinstance` against a `runtime_checkable` protocol on Python
3.12 checks both the async methods and the data attributes (such as weather's
`quantities`) of a plugin instance.

## M5. Sockets and CLI

**Build**

- Events server on `{run}/events.sock`: every bus event to every client as one line.
  A client that falls too far behind is disconnected, so it cannot stall the daemon.
- Control server on `{run}/ctl.sock`: the five steps of design 1.6. `to: "core"` is
  handled in place (`std set`); anything else is checked against the interface's
  `CommandSpec`s and becomes a `Command` in its inbox.
- Single instance: at startup try to connect to `ctl.sock`. If something answers,
  refuse to start; if not, remove the stale socket and bind. Remove both sockets on
  shutdown.
- CLI commands: `events`, `std set`, `refresh [interface]`, and the commands of every
  installed interface, generated from its `CommandSpec`s (`weather monitor add NAME
  PATH`). `refresh` with no argument goes through the enabled interfaces in dependency
  order, from their `depends_on`. Exit code 1 on `ok: false` or when the daemon is not
  running.

**Tests** Round trip of a command to a toy interface over the real socket. Unknown
interface, unknown command and bad arguments get an immediate error and are never
queued. The generated CLI for a toy interface. `refresh` with no argument visits
location, timezone, weather, sun in that order. A second daemon on the same root
refuses to start.

**Done when** `domeoftherock events` in one terminal shows the `changed` event caused
by `domeoftherock std set ...` in another.

## M6. Location interface and `geoip`

Design section 3.

**Frontend** (`interfaces/location/`)

1. **Named locations.** `location set` and `location rm` with the reserved names and
   range checks. Watch `data/location/` and call `adopt()` for outside writes; invalid
   content emits `error` only. Deleted files emit `removed`. `adopt()` keeps its
   hashes in memory and reports a file it has not seen as changed, so on startup adopt
   the existing files without emitting events, or the M10 restart test fails.
2. **`ip` and `system`.** Call the plugin through `ctx.call()` and validate each
   `LatLon` before publishing. Triggers: `netlink.py` (a raw `AF_NETLINK` socket
   subscribed to the address and route groups; it only needs to know that something
   changed, so no message parsing and no extra dependency; debounced 5 seconds), the
   `ip_interval_minutes` timer, the plugin's `watch()`, and `refresh`. A `None` system
   location writes no file, and does not remove one written earlier.

**Plugin** (`domeoftherock_plugins/location/geoip.py`)

- `ip_location()`: one GET through `ctx.http`; settings `url`, `lat_field`,
  `lon_field`.
- `system_location()`: read the zone name from the `/etc/localtime` link, look it up
  in `/usr/share/zoneinfo/zone1970.tab`, then `zone.tab` for zones only listed there.
  Parse both coordinate forms (`±DDMM±DDDMM` and `±DDMMSS±DDDMMSS`). `None` if
  `/etc/localtime` is not a link.
- `watch()`: re-check the link every 60 seconds and yield `"system"` when it moved.

**Tests** Frontend with the fake location plugin: reserved names rejected; outside
write of valid, invalid and deleted files; a plugin failure and an out-of-range result
each emit `error` and keep the file; `watch()` and netlink triggers (the debounced
callback called directly). Plugin: `check_plugin` with a mock transport; a table of
`zone1970.tab` lines to coordinates; HTTP error and malformed body.

**Check first:** pick the default IP geolocation service and read its rate limit and
terms; the design leaves it open.

## M7. Timezone interface and `timezonefinder`

Design section 4.

**Frontend** (`interfaces/timezone/`)

- `zones.py`, pure functions: the record from a zone name (`tz`, `utc` as `UTC`,
  `UTC+2`, `UTC+5:30`, `UTC-3`, `offset_seconds`, `dst`, `next_transition`).
  `zoneinfo` has no API for the next transition: probe the offset one day at a time
  for 400 days, then bisect to the second inside the day where it differs.
- Validate the plugin's zone name against `zoneinfo.available_timezones()`.
- On start, rebuild a file for `std`, `system`, `ip` and every named location on disk.
  React to the events in design 7.2. One timer per file at `next_transition`.

**Plugin** (`domeoftherock_plugins/timezone/tzfinder.py`): create one `TimezoneFinder`
in `start()`, and run `zone_at()` through `asyncio.to_thread`.

**Tests** Frontend with the fake plugin: `utc` formatting including half-hour and
negative offsets; `next_transition` for a zone with DST, and `null` for one without;
with the fake clock, stepping past a transition emits exactly one `changed`; a move
inside the same zone emits nothing; a `removed` location removes the directory; an
unknown zone name from the plugin emits `error`. Plugin: `check_plugin` with fixed
coordinates and their zones.

## M8. Sun interface and `astral`

Design section 6. Needs M7.

**Frontend** (`interfaces/sun/`): local date from the `tz` in
`data/timezone/{name}/utc`, skipping a location until its timezone file exists;
validate each `SunDay`; react to the events in design 7.2; one timer per location at
the next local midnight.

**Plugin** (`domeoftherock_plugins/sun/astral_sun.py`): `astral` for the two times. It
raises when the sun does not rise or set; catch that and decide `polar_day` or
`polar_night` from the sun's elevation at local noon.

**Tests** Frontend with the fake plugin: with the fake clock, crossing midnight emits
two `changed`; a timezone change that keeps the date emits nothing; a `SunDay` with
`state` `"normal"` and a missing time emits `error`. Plugin: `check_plugin` with known
sunrise and sunset for a fixed place and date, to the minute, and a location above the
Arctic Circle in June and in December.

## M9. Weather interface and `openmeteo`

Design section 5. The largest milestone.

**Frontend** (`interfaces/weather/`), in this order:

1. **`conditions.py`**: the WMO code to name table.
2. **`cells.py`**: rounding to two decimals and the directory name, which names point
   at which cell, and the 24-hour deletion of unused cells.
3. **Records to files.** Validate a `Weather` (required quantities present, hourly
   UTC times, values in range: percentages 0 to 100, wind direction 0 to 360, WMO
   codes known); split `hourly` at now into `history/` and `forecast/`, 7 days each
   side; add units; map condition codes; write only the quantities the plugin
   declares; leave the files of `failed` quantities alone.
4. **Monitor list**: read, default entry, `weather monitor add/rm`, watch for hand
   edits.
5. **Frontend loop**: resolve each entry, fetch new cells before swapping `by_name`,
   the `interval_minutes` timer per cell, backoff after a failure, and the reactions
   in design 7.2.

**Plugin** (`domeoftherock_plugins/weather/openmeteo.py`): build the two requests and
turn the responses into a `Weather`. Pure functions over JSON, apart from the two GETs.
A quantity missing from the `current` block is taken from the hourly row for the
current hour. If only the air-quality request fails, list `air_quality` in `failed`.

**Tests** Frontend with the fake weather plugin: two names in one cell cause one fetch;
a move writes the new cell's files before the link changes (assert on event order); a
`failed` quantity keeps its files and emits one `error`; a plugin without `uv` writes
no `uv` files; an unused cell is removed after 24 hours of fake time, and not removed
if a name returns to it first. Plugin: recorded responses from both endpoints in
`tests/fixtures/`, through `check_plugin`.

**Check first:** make one real request to each endpoint, confirm the variable names
and which ones the `current` block offers, and save the responses as the fixtures.
Then check the `WeatherPlugin` protocol on paper against a second service's API
(met.no), so contract 1 is not shaped by Open-Meteo alone.

**Blocked on:** the air-quality scale (open question 1). The plan assumes the US index.

## M10. End to end

- `tests/flows/`: the five worked flows of design 7.4 run against the real daemon
  wiring with the fake clock and fake plugins. Each test asserts the sequence of events
  on the bus matches the listing in the design.
- A swap test: the network-move flow run twice, choosing two different fake weather
  plugins through the config, gives the same sequence of events.
- A cold-start test: empty root, start the daemon, and every `std/` path resolves to
  valid JSON once the first refresh completes.
- A restart test: stop and start on a populated root; no events are emitted for data
  that did not change.
- A systemd user unit, and a README covering install, the tree, the config with
  choosing plugins, and reading data from the shell.

**Done when** the daemon runs for a day on a real machine, including one network
change, without an unexpected `error` event.

## Decisions needed before the milestone that uses them

| Question (design, Open questions) | Needed by | Assumed if undecided |
|---|---|---|
| 3. Lists as JSON Lines | M1 | JSON Lines (built) |
| 2. `system` location from the timezone | M6 | Yes, as designed |
| 5. The `utc` filename | M7 | One file named `utc` |
| 1. Air-quality scale | M9 | US index |
| 4. Cell size | M9 | Two decimals |

## Risks

| Risk | Where it shows | Mitigation |
|---|---|---|
| A plugin protocol written with one real plugin in hand fits only that plugin | M6 to M9 | Before freezing each contract at version 1, check it on paper against a second source: met.no for weather, GeoClue for location |
| `ctx.call()`'s timeout cancels a plugin in the middle of a request | M4 | Plugins must tolerate cancellation; `httpx` does. The conformance checks include a cancelled call |
| Strict config checks stop the daemon after an interface package is removed | M4 | Intended (design 2.4). The error message names the table to remove |
| Free IP geolocation services rate limit or change their response | M6 | URL and field names are settings; failures keep the last file |
| Open-Meteo variable names differ from what the design assumes | M9 | Verify against the live API before writing the plugin |
| `timezonefinder` start-up time and memory | M7 | Load once in `start()` and measure before tuning; its `in_memory` option trades memory for lookup speed |
| Unix socket paths are limited to 107 bytes, and `{root}/run/ctl.sock` under a deep explicit root (pytest's `tmp_path`, for one) can exceed it | M5 | Check the length at startup and fail with a clear message; tests use a short temporary directory |
