# Dome of the Rock: implementation plan

Status: draft, 2026-12-11. Implements [design.md](design.md); section numbers below
refer to it.

## Starting point

The repo has a `pyproject.toml` (uv, Python 3.12, no dependencies), an empty
`domeoftherock_plugins/` package with an empty `location/` inside it, and no core
package. The `domeoftherock = "domeoftherock:main"` script entry points at a module that
does not exist yet. Nothing is committed.

## Order of work

```
M0 scaffolding
 └─ M1 tree ── M2 bus and plugin host ── M3 std links ── M4 sockets and CLI
                                                           ├─ M5 location
                                                           ├─ M6 timezone ── M7 sun
                                                           └─ M8 weather
                                                                 └─ M9 end to end
```

M0 to M4 are the core and must go in order. After M4 the plugins only talk to each
other through files and events, so M5, M6 and M8 can be built in any order or in
parallel: each is tested by writing location files and injecting events. M7 needs M6's
file format. Each milestone ends with the daemon in a runnable state.

## Target layout

```
domeoftherock/
  __init__.py     main()
  cli.py          typer app (1.6)
  paths.py        root, run and config resolution (1.1)
  config.py       config.toml via tomllib
  tree.py         publish, link, remove, adopt (1.2)
  events.py       Event, Bus (1.4)
  plugin.py       Plugin, Context, Command, Clock (1.5)
  host.py         discovery, inboxes, supervision (1.5)
  std.py          default links, fallback, mirroring (1.3, 1.4)
  sockets.py      events server, ctl server, client (1.4, 1.7)
  daemon.py       wiring, signals, shutdown
domeoftherock_plugins/
  location/       __init__.py, ip.py, system.py, netlink.py
  timezone/       __init__.py, zones.py
  sun/            __init__.py
  weather/        __init__.py, openmeteo.py, cells.py, conditions.py
tests/
  core/, plugins/, flows/, fixtures/
```

## Additions to the design

Planning turned up three things `Context` needs that section 1.5 did not list, and M2
added two more: `ctx.error()`, since plugins emit `error` events, and `ctx.post()`, so
a plugin's timers and watchers feed its one inbox. All five are now in design 1.5.

| Addition | Why |
|---|---|
| `ctx.clock` with `now()` and `sleep_until()` | The DST, midnight and 15-minute timers cannot be tested against the real clock. Tests swap in a fake one |
| `ctx.http`, a shared `httpx.AsyncClient` | Tests replace it with `httpx.MockTransport`; no test touches the network |
| `ctx.adopt(path)` | For files written by an outside process: emits `changed` if the content differs from what was last announced, without rewriting the file. `publish()` would rewrite it and re-trigger inotify |
| `ctx.error(path, message)` | Plugins emit `error` for their own paths (design 6.1) |
| `ctx.post(message)` | Timers and watchers post into the inbox, so the plugin handles one thing at a time |

## M0. Scaffolding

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

**Check first:** that this `uv_build` version accepts a list for `module-name`. If not,
fall back to a uv workspace with two packages.

## M1. Tree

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

**Done when** the tests pass. No daemon yet.

## M2. Bus and plugin host

**Build**

- `events.py`: the `Event` dataclass with the keys from 1.4 and its one-line JSON
  form. `Bus.emit()` appends to every subscriber's queue in one total order.
- `plugin.py`: `Plugin` protocol, `Command` with `reply()`, `Clock`, and `Context`.
  The `Context` tree calls wrap M1 and emit `changed` or `removed` with the plugin's
  name as `source`. A plugin may only write under its own `data/{name}/`.
- `host.py`:
  - discover plugins from the entry-point group, skip those disabled in config;
  - one inbox per plugin carrying both `Event` and `Command`;
  - subscribe the inbox before starting `run()`, so startup events are not lost;
  - supervise: on an exception emit `error` for `data/{plugin}`, fail any command the
    plugin was holding, restart with exponential backoff capped at 5 minutes.
- `config.py`: load `config.toml`, hand each plugin its own table.

**Tests** With two toy plugins: both see events in the same order; a plugin sees its
own events; a crash produces `error`, a restart, and leaves the other plugin running;
a command queued behind events is handled after them; writing outside the plugin's
directory raises.

**Done when** `domeoftherock daemon` starts, loads the (still empty) plugins, and exits
cleanly on SIGTERM.

## M3. Std links

**Build** `std.py`, run by the core as a synchronous bus tap rather than a queued
subscriber, so it sees the tree as each event left it (design 1.4).

- On startup create the four default links from 1.3.
- For each link keep its chain: every hop and the final target. Recompute a chain when
  the link or one of its hops changes.
- Mirroring: on a plugin `changed` for path P, if P is a hop of a link emit `changed`
  for the link; if P lies under the link's final target emit `changed` for
  `std/{link}/{rest}`. Core events carry `target`.
- Fallback: on a plugin `removed`, and on startup, reset any missing or dangling link
  and emit `std.fallback` then `changed`.
- Watch `std/` with `watchfiles` for hand edits; a link replaced by hand is checked
  and announced the same way.
- `set(link, target)` for the CLI, validating that the target exists under `data/`.

**Tests** The four rows of the mirroring table in 1.4. A link through `by_name/std`
emits one `changed` for `std/weather` when the inner link moves. Removing a target
produces `std.fallback` then `changed`. A valid user link is left alone across a
restart.

**Check first:** that `watchfiles` reports a symlink being replaced inside a watched
directory. If it does not, poll `std/` with `os.readlink` every few seconds instead.

## M4. Sockets and CLI

**Build**

- Events server on `{run}/events.sock`: every bus event to every client as one line.
  A client that falls too far behind is disconnected, so it cannot stall the daemon.
- Control server on `{run}/ctl.sock`: the five steps of 1.7. `to: "core"` is handled
  in place (`std set`); anything else becomes a `Command` in the plugin's inbox.
- Single instance: at startup try to connect to `ctl.sock`. If something answers,
  refuse to start; if not, remove the stale socket and bind. Remove both sockets on
  shutdown.
- CLI commands: `daemon`, `events`, `std set`, `refresh [plugin]`. The plugin-specific
  commands (`location set/rm`, `weather monitor add/rm`) are added with their plugins.
  Exit code 1 on `ok: false` or when the daemon is not running.

**Tests** Round trip of a command to a toy plugin over the real socket. Unknown plugin
gets an immediate error. `refresh` with no argument visits plugins in the order
location, timezone, weather, sun. A second daemon on the same root refuses to start.

**Done when** `domeoftherock events` in one terminal shows the `changed` event caused
by `domeoftherock std set ...` in another.

## M5. Location plugin

Built in three steps, simplest source first. Section 2.

1. **Named locations.** `location set` and `location rm` commands with the reserved
   names and range checks. Watch `data/location/` and call `adopt()` for outside
   writes; invalid content emits `error` only. Deleted files emit `removed`.
   `adopt()` keeps its hashes in memory and reports a file it has not seen as
   changed, so on startup adopt the existing files without emitting events, or the
   M9 restart test fails.
2. **`system`.** Read the zone name from the `/etc/localtime` link, look it up in
   `/usr/share/zoneinfo/zone1970.tab`, then `zone.tab` for zones only listed there.
   Parse both coordinate forms (`±DDMM±DDDMM` and `±DDMMSS±DDDMMSS`). Re-check the
   link every 60 seconds, which is simpler than watching `/etc`. If `/etc/localtime`
   is not a link, emit `error` and write no file.
3. **`ip`.** One GET through `ctx.http`. Config holds the URL and the two JSON field
   names for latitude and longitude, so providers can be swapped without code. Timer
   every 30 minutes. `netlink.py` opens a raw `AF_NETLINK` socket subscribed to the
   address and route groups; it only needs to know that something changed, so no
   message parsing and no extra dependency. Debounce 5 seconds, since one network
   switch produces a burst.

`refresh` runs all three once.

**Tests** Table of `zone1970.tab` lines to coordinates. Reserved names rejected.
Outside write of valid, invalid and deleted files. IP lookup success, HTTP error and
malformed body against a mock transport. Netlink is tested by calling the debounced
callback directly.

**Check first:** pick the default IP provider and read its rate limit and terms; the
design leaves it open.

## M6. Timezone plugin

Section 3.

- `zones.py`: pure functions, no I/O.
  - Zone name from lat/lon. Create one `TimezoneFinder` at startup and call it through
    `asyncio.to_thread`; loading its data is slow and lookups are CPU-bound.
  - The record: `tz`, `utc` (`UTC`, `UTC+2`, `UTC+5:30`, `UTC-3`), `offset_seconds`,
    `dst`, `next_transition`.
  - `next_transition`: `zoneinfo` has no API for it. Probe the offset one day at a
    time for 400 days, then bisect to the second inside the day where it differs.
- Plugin: on start, rebuild a file for `std`, `system`, `ip` and every named location
  found on disk. React to the events in 6.2. One timer per file at `next_transition`.

**Tests** Fixed coordinates to zone names. `utc` formatting including half-hour and
negative offsets. `next_transition` for a zone with DST, and `null` for one without.
With the fake clock: stepping past a transition emits exactly one `changed`. A move
inside the same zone emits nothing. `removed` location removes the directory.

## M7. Sun plugin

Section 5. Needs M6.

- Local date from the `tz` in `data/timezone/{name}/utc`; skip a location until its
  timezone file exists.
- `astral` for the two times. It raises when the sun does not rise or set; catch that
  and decide `polar_day` or `polar_night` from the sun's elevation at local noon.
- React to the events in 6.2. One timer per location at the next local midnight.

**Tests** Known sunrise and sunset for a fixed place and date, to the minute. A
location above the Arctic Circle in June and in December. With the fake clock:
crossing midnight emits two `changed`; a timezone change that keeps the date emits
nothing.

## M8. Weather plugin

Section 4. The largest plugin; build it in this order.

1. **`openmeteo.py`**: build the two requests and turn the responses into the 24 files'
   records. Pure functions over JSON. Rows at or before now go to `history/`, later
   rows to `forecast/`. A quantity missing from the `current` block is taken from the
   hourly row for the current hour.
2. **`conditions.py`**: the WMO code to name table.
3. **`cells.py`**: rounding to two decimals and the directory name, which names point
   at which cell, and the 24-hour deletion of unused cells.
4. **Monitor list**: read, default entry, `weather monitor add/rm`, watch for hand
   edits.
5. **Plugin loop**: resolve each entry, fetch new cells before swapping `by_name`, the
   15-minute timer per cell, backoff after a failure, the two requests failing
   independently, and the reactions in 6.2.

**Tests** Recorded responses from both endpoints in `tests/fixtures/` drive the
parsing tests. Two names in one cell cause one fetch. A move writes the new cell's
files before the link changes (assert on event order). Air-quality failure still
updates the other 21 files and emits one `error`. An unused cell is removed after 24
hours of fake time, and not removed if a name returns to it first.

**Check first:** make one real request to each endpoint, confirm the variable names
and which ones the `current` block offers, and save the responses as the fixtures.

**Blocked on:** the air-quality scale (open question 1). The plan assumes the US index.

## M9. End to end

- `tests/flows/`: the five worked flows of 6.4 run against the real daemon wiring with
  the fake clock and mock transport. Each test asserts the sequence of events on the
  bus matches the listing in the design.
- A cold-start test: empty root, start the daemon, and every `std/` path resolves to
  valid JSON once the first refresh completes.
- A restart test: stop and start on a populated root; no events are emitted for data
  that did not change.
- A systemd user unit, and a README covering install, the tree, and reading data from
  the shell.

**Done when** the daemon runs for a day on a real machine, including one network
change, without an unexpected `error` event.

## Decisions needed before the milestone that uses them

| Question (design, Open questions) | Needed by | Assumed if undecided |
|---|---|---|
| 3. Lists as JSON Lines | M1 | JSON Lines |
| 5. The `utc` filename | M6 | One file named `utc` |
| 2. `system` location from the timezone | M5 | Yes, as designed |
| 1. Air-quality scale | M8 | US index |
| 4. Cell size | M8 | Two decimals |

## Risks

| Risk | Where it shows | Mitigation |
|---|---|---|
| `uv_build` cannot package two top-level modules | M0 | Workspace with two packages |
| `watchfiles` misses symlink replacement | M3 | Poll with `readlink` |
| Free IP provider rate limits or changes its response | M5 | URL and field names are config; failures keep the last file |
| Open-Meteo variable names differ from what the design assumes | M8 | Verify against the live API before writing the parser |
| `timezonefinder` start-up time and memory | M6 | Load once and measure before tuning; its `in_memory` option trades memory for lookup speed |
| Unix socket paths are limited to 107 bytes, and `{root}/run/ctl.sock` under a deep explicit root (pytest's `tmp_path`, for one) can exceed it | M4 | Check the length at startup and fail with a clear message; tests use a short temporary directory |
