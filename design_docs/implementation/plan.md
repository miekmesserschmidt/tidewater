tidewater — implementation plan
================================

This plan implements `../design/design.md` (referred to as §n below). The
repository holds no code yet, so the plan starts from an empty tree.

There are eight phases. Each one ends with something that runs and is tested,
and each builds only on the phases before it:

| phase | delivers | design |
|---|---|---|
| 1 | package skeleton and `core` (paths, files, config, http, cli) | §1, §3.3–3.5 |
| 2 | `tidewater-public-ip refresh` | §4 |
| 3 | the daemon loop, timer only; `tidewater-public-ip daemon` | §3.2 |
| 4 | `core.monitor` and `tidewater-monitor`; watch support in the loop | §2.1, §3.2 |
| 5 | `tidewater-location` | §5 |
| 6 | `tidewater-weather` | §6 |
| 7 | systemd units, end-to-end test, README | §3.2 |
| 8 | `flake.nix`: package, NixOS module, default config in `/etc` | §3.2, §3.3 |

Phases 5 and 6 are independent of each other in code (weather reads only
files), but weather is easier to try out once location exists.

Conventions for all phases
--------------------------

- Python 3.15 (the latest stable release; `requires-python = ">=3.15"`, and
  `.python-version` pins `3.15` for uv), `pyproject.toml` with hatchling as build backend,
  `src/tidewater/` layout as in §3.5. `uv` manages the environment and the
  lock file: `uv run pytest` for development, `uv tool install .` for users.
- Runtime dependencies: `pydantic` v2, `httpx`, `watchfiles`, `typer`. Nothing else.
- `typer` for the command line, `asyncio` for the daemons, `logging` to stderr.
  Typer commands are synchronous; each one is a thin function that calls
  `asyncio.run` on the real work. Command-line tests use `typer.testing.CliRunner`.
- Tests: `pytest`, `pytest-asyncio`. Every test uses a `tmp_path` root. No
  test touches the network: providers are tested through
  `httpx.MockTransport` with recorded responses in `tests/fixtures/`. A
  `live` marker, off by default, runs each provider once against the real API.
- `ruff` for lint and format.
- A phase is done when its "done when" list holds and the whole suite passes.


Phase 1 — skeleton and core
===========================

Goal: everything the daemons share except the loop and the monitor.

## Work

1. `pyproject.toml` with the four entry points (`tidewater-monitor`,
   `tidewater-public-ip`, `tidewater-location`, `tidewater-weather`). The
   entry points of later phases are stubs that exit 1 with "not implemented".
2. `core/paths.py` — `Paths(root)` with `cache`, `std` and one helper per row
   of the table in §1.3. Root resolution: `--root`, then `root` in the config
   file, then `$TIDEWATER_ROOT`, then `$XDG_STATE_HOME/tidewater`, then
   `~/.local/state/tidewater`. `~` is expanded.
3. `core/files.py`
   - `write_json(path, model)` — validate, serialise, write to a temporary
     name in the same directory, `fsync`, `os.replace`. Creates parents.
   - `point_link(link, target)` — make a relative symlink under a temporary
     name, `os.replace` it over `link`. Does nothing if the link already
     points there (so an unchanged link causes no monitor event).
   - `read_json(path, Model)` — read and validate; a missing file and an
     invalid file are distinct errors.
   - `now()` — UTC, truncated to seconds, so `age` serialises as
     `2026-12-13T11:04:00Z`.
   - Temporary names are `.{name}.{random}.tmp`. The monitor (phase 4)
     ignores names of this form.
4. `core/config.py` — `load(path) -> Config`. One pydantic model per table
   with `extra="forbid"` and kebab-case aliases; a missing file gives all
   defaults. `refresh-cadence` ≥ 0; `forecast-days` 1–15; `history-days` 0–92
   (the provider limits, see phase 6).
   Without `--config`, the file is looked up the XDG way: first
   `$XDG_CONFIG_HOME/tidewater/config.toml` (§3.3), then
   `{dir}/tidewater/config.toml` for each `{dir}` in `$XDG_CONFIG_DIRS`
   (default `/etc/xdg`). The first file found is used whole; files are not
   merged. The system-wide fallback is what phase 8 builds on.
5. `core/http.py` — `client()` returning an `httpx.AsyncClient` with a 10 s
   timeout and the `tidewater/{version}` user agent, and `get_json(client,
   url, params)` which turns transport errors, non-2xx statuses and non-JSON
   bodies into one `ProviderError`.
6. `core/cli.py` — `make_app(name) -> typer.Typer`. The app's callback takes
   `--root` and `--config`, loads the config, resolves the root and puts a
   `Context(paths, config)` object on `ctx.obj`. Precedence command line →
   config → default is resolved here, once.
   - Each daemon registers its own `refresh` with `@app.command()`, since the
     arguments differ per daemon, and any extra commands the same way.
   - `add_daemon(app, refresh, watch, input_changed, default_cadence)` adds
     the `daemon [--refresh-cadence MINUTES]` command, identical for all.
   - `run(app)` is what the entry points call. It maps `RefreshError` to
     "message on stderr, exit 1" (§3.1). Usage errors keep Typer's exit
     status 2, so 1 always means a failed refresh.
   - The apps are created with `add_completion=False` and
     `pretty_exceptions_enable=False`: no extra options in `--help`, plain
     tracebacks in the journal.

## Tests

- paths: each source of the root, in order of precedence.
- files: a reader looping on `read_json` during 1000 rewrites never sees an
  error; a failed validation leaves the old file untouched; links are relative
  and survive moving the root; `point_link` on an unchanged link does not
  change its inode.
- config: missing file, unknown key, unknown table, out-of-range values.

## Done when

- `uv sync` gives four executables; each prints `--help`.


Phase 2 — tidewater-public-ip refresh
=====================================

Goal: the first complete vertical slice, without a daemon.

## Work

1. `public_ip/schema.py` — `PublicIp` as in §4.
2. `public_ip/provider.py` — `fetch(client) -> PublicIp`. Requests
   `api.ipify.org` and `api6.ipify.org` concurrently. A family that fails is
   `None`; both failing raises `ProviderError`. `api6` can answer with a v4
   address on a host without v6: a reply that does not parse as the expected
   family counts as a failure of that family.
3. `public_ip/refresh.py` — `async refresh(paths, settings)`: fetch, write
   `cache/public-ip`, ensure `std/public-ip`.
4. `public_ip/cli.py` — `refresh` only. An argument to `refresh` is a usage
   error (exit 2).

## Tests

- provider: both, v4 only, v6 only, neither, wrong family from `api6`,
  timeout, garbage body.
- refresh: writes file and link; a failure leaves the previous file and its
  `age` byte-for-byte (rule 5).
- cli: exit status 0 and 1, reason on stderr.

## Done when

- `tidewater-public-ip --root /tmp/t refresh` produces the two paths of §4.


Phase 3 — daemon loop (timer)
=============================

Goal: `core/daemon.py` with everything of §3.2 except the watch.

## Work

1. `core/daemon.py` — `run(refresh, cadence, watch=None, input_changed=None)`.
   The design defines a daemon by three things; the loop needs a fourth, the
   daemon's "input changed" predicate of §3.2 step 3. It is accepted now and
   used in phase 4.
2. The loop is one task that waits on a single "refresh wanted" flag. The
   timer, and later the watcher, only set the flag. This gives "never overlap"
   and "merge triggers into one follow-up run" without a queue.
3. Schedule: refresh on start; after a success the next timed refresh is
   `cadence` minutes later; after a failure the next attempt is one minute
   later, repeated until one succeeds. Cadence `0` means no timer, but the
   one-minute retry still applies.
4. Shutdown: SIGTERM and SIGINT cancel a refresh that is still fetching. Once
   a refresh has started writing it runs to the end of its writes (shielded),
   so a weather directory is never left half-updated by a shutdown. Exit
   status 0.
5. Time is injected (a `sleep` callable) so the tests run without waiting.
6. `public_ip/cli.py` gains `daemon`.
7. Carry-over, in the public-ip daemon only. Without it one failed v4 lookup
   makes the current ip flip to v6 and back, and location and weather follow.
   `public_ip/refresh.py` gets an optional `Carry` object that counts
   consecutive failures per family. When a family fails and the previous
   `cache/public-ip` has an address for it, that address is written again for
   the first two failures; the third writes `null`. A success resets the
   count. The daemon creates one `Carry` and passes it to every refresh; the
   one-shot `refresh` command passes none and behaves as in §4. The count is
   in memory, so a restart resets it. Both families failing is still a failed
   refresh.

## Tests

With a fake refresh and a fake clock:

- refresh on start; timed refresh at the cadence; cadence 0 never fires.
- failure → retries at 1, 2, 3 minutes → success → back to the cadence.
- three triggers during one refresh cause exactly one follow-up.
- SIGTERM during the fetch exits promptly; during the write the write completes.
- carry-over: v4 fails once and twice → old v4 kept; third time → `null`;
  success in between resets; no previous file → `null` at once; one-shot
  `refresh` never carries.

## Done when

- `tidewater-public-ip daemon --refresh-cadence 1` refreshes every minute and
  stops cleanly on Ctrl-C.


Phase 4 — monitor
=================

Goal: `tidewater.core.monitor.watch(path)` and `tidewater-monitor` (§2.1),
and the watch half of the daemon loop.

## Work

1. Chain resolution — `resolve(path) -> Chain`: follow links one step at a
   time (`os.readlink`, not `realpath`), recording every link and the final
   target. Stops at the first component that does not exist, and at a loop.
2. Watch set — the parent directory of every link and of the final target; if
   a parent does not exist, its nearest existing ancestor; if the final target
   is a directory, that directory recursively (`std/weather` has
   subdirectories).
3. `watch(path)` — async iterator around `watchfiles.awatch` with a 200 ms
   debounce. For each batch: drop temporary names (phase 1) and events that
   touch neither a chain member nor a path below the final directory; if
   anything is left, re-resolve, restart `awatch` if the watch set changed,
   and yield once.
4. Lost events between re-resolving and re-watching: after re-establishing
   the watches, compare a signature of the chain (link targets, and
   inode + mtime of the final file) with the one taken before; if it differs,
   yield again.
5. `tidewater-monitor {path}` — a single-command Typer app (no `--root`, no
   `--config`). Prints the path as given, flush, per change.
   Exits 0 on SIGINT/SIGTERM and on a closed stdout (`while read` ended).
6. `core/daemon.py` — a watcher task that, on each change, calls
   `input_changed()` and sets the refresh flag if it returns true. A missing
   endpoint is not an error (step 5 of §3.2); `input_changed` returns false
   for it and the watcher keeps waiting. `input_changed` is also consulted
   once on start, which is covered by the start refresh.

## Tests

Real inotify on `tmp_path`, each case expecting exactly one change:

- file rewritten atomically; file removed; file appears where none was.
- link repointed; link in the middle of a two-link chain repointed
  (`std/location → location-ip → cache/...`); link removed; link created.
- directory endpoint: file created, replaced, removed, also in a subdirectory.
- endpoint whose parent directory does not exist yet.
- ten writes within 200 ms give one change; a temporary file gives none.
- daemon: a change with `input_changed` false causes no refresh; true causes one.

## Done when

- The one-liner of §2.1 fires once per `tidewater-public-ip refresh`.


Phase 5 — tidewater-location
============================

Goal: §5 in full.

## Work

1. `location/schema.py` — `Location`; a validator requires `ip` exactly when
   `source` is `"public-ip"`.
2. Keys — `slug(city)`: lower-case, ASCII-fold (NFKD, drop combining marks),
   runs of anything outside `[a-z0-9]` become `-`, trimmed. `parse_key`
   accepts only `{cc}/{slug}` with a two-letter `cc` and rejects anything
   else; this is also what keeps `grab --as` and `set` inside the cache.
   `{ip}` in a file name is the normalised text of `ipaddress.ip_address`.
3. `location/provider.py`
   - `by_ip(client, ip)` — `ipwho.is/{ip}`. The provider answers 200 with
     `"success": false` for bad or reserved addresses; that is a `ProviderError`.
   - `by_name(client, query)` — Open-Meteo geocoding, best match.
   - `timezone_at(client, lat, lon)` — for `grab --lat --lon`. The geocoder
     has no reverse lookup; use the Open-Meteo forecast endpoint with
     `timezone=auto` and no variables, and take `timezone` from the answer.
4. `location/refresh.py`
   - `current_ip(paths)` — `ipv4` from `std/public-ip`, else `ipv6`.
   - `refresh(paths, ip=None)` — without `ip`: look up the current ip, write,
     repoint `std/location-ip`, create `std/location → location-ip` only if it
     does not exist (`lexists`: a dangling link counts as existing). With
     `ip`: write only.
   - `grab(...)` — both forms; prints the key; never touches `std/`.
   - `set_(paths, target)` — `ip` or a key; fails if the manual file is missing.
   - `input_changed(paths)` — current ip ≠ the file name `std/location-ip`
     points at; true when the link does not exist; false when `std/public-ip`
     does not exist.
5. `location/cli.py` — `refresh [ip]`, `grab`, `set`, `daemon` with watch
   `std/public-ip` and cadence 0. `grab` takes either a query or
   `--lat --lon --as`; Typer has no mutually exclusive groups, so the command
   checks the combination itself and raises `typer.BadParameter`.

## Decisions

- **`grab --lat --lon`**: `country_code` is the upper-cased `{country}` of
  `--as`; `city`, `region` and `country` are `null`, since nothing is looked
  up but the timezone.
- **Multi-word queries**: the Open-Meteo geocoder matches on the place name
  only, so "springfield illinois" may return nothing. `by_name` tries the full
  query first; if there is no result it searches on the leading words,
  dropping one trailing word at a time, and prefers the result whose region or
  country matches the dropped words. The command line stays free text; the
  printed key shows what was chosen. The geocoder's behaviour is checked
  against the live API at the start of this phase.
- **A geocoder match without a country code** cannot form a key: `grab` fails.

## Tests

- slug: `Amsterdam`, `New York`, `São Paulo`, `'s-Hertogenbosch`, `../x`.
- provider: fixtures for each endpoint, `success: false`, no match; a
  two-word query that needs the fallback and picks the matching region.
- refresh: no `std/public-ip` → exit 1; v6-only public ip; explicit ip leaves
  `std/location-ip` alone (§7); `std/location` created once and not repointed
  afterwards.
- set: manual → ip change → `std/location` still manual; `set ip` restores;
  not grabbed → exit 1.
- daemon: ip changes → one refresh; `cache/public-ip` rewritten with the same
  ip → none; started before `std/public-ip` exists → waits, then refreshes.

## Done when

- With both daemons running, `std/location` resolves to a `Location`, and
  `grab amsterdam` + `set nl/amsterdam` + `set ip` behave as in §5.


Phase 6 — tidewater-weather
===========================

Goal: §6 in full.

## Work

1. `weather/schema.py` — `Meta`, `Value`, `Point`, `Series`, `Day`, `Days`,
   and a `Weather` bundle of everything one refresh writes. The file layout of
   §6 is one table in this module (section → quantity → unit); the writer and
   the tests are both driven by it.
2. Directory name — `f"{round(x, 2):.2f}"`, with `-0.00` normalised to
   `0.00`. One function, used by the writer and by `input_changed`.
3. `weather/provider.py` — `fetch(client, lat, lon, forecast_days,
   history_days) -> Weather`, one request to the Open-Meteo forecast endpoint:

   | file | Open-Meteo variable |
   |---|---|
   | `temp` | `temperature_2m` |
   | `feels_like` | `apparent_temperature` |
   | `humidity` | `relative_humidity_2m` |
   | `cloud` | `cloud_cover` |
   | `rain` | `precipitation` (daily: `precipitation_sum`) |
   | `rain_chance` | `precipitation_probability` (daily: `…_max`) |
   | `wind`, `wind_dir` | `wind_speed_10m`, `wind_direction_10m` |
   | `pressure` | `pressure_msl` |
   | `condition_code` | `weather_code` |
   | `is_day` | `is_day` |
   | `temp_min`, `temp_max` | `temperature_2m_min`, `temperature_2m_max` |
   | `sunrise`, `sunset` | `sunrise`, `sunset` |

   Parameters: `timezone=auto` so that days are local days at the place,
   `timeformat=unixtime` so that hourly times and sunrise/sunset are
   unambiguous UTC instants, `past_days=history_days`,
   `forecast_days=forecast_days + 1` (daily covers today *and*
   `forecast-days` ahead). `Meta.timezone` comes from the answer. The local
   `date` of a day is its timestamp shifted by `utc_offset_seconds`; this is
   the one detail to confirm against the live API before building on it.
4. Splitting the hourly arrays at the current hour (from `age`):
   `forecast/` is the current hour and the `forecast-days × 24` hours after
   it; `history/` is the `history-days × 24` hours before it. `daily/` drops
   the past days.
5. `weather/refresh.py`
   - `refresh(paths, settings, place=None)` — `place` is nothing
     (`std/location`), coordinates, `--ip` or `--named`. The last two read the
     location cache and fail with the `tidewater-location` command to run.
     `Meta.location` is the `Location` when there is one, else `null`.
   - Writing: every quantity file atomically, then `meta`, then — only for
     the default place — `std/weather`. All with one `age`. Fetch and
     validation finish before the first write, so a failed refresh writes
     nothing (rule 5).
   - `input_changed(paths)` — directory name for `std/location` ≠ the
     directory `std/weather` points at; true without `std/weather`; false
     without `std/location`.
6. `weather/cli.py` — the four forms of `refresh`, `daemon` with watch
   `std/location` and cadence 30. The forms are mutually exclusive; as in
   `grab`, the command checks this itself. Negative coordinates
   (`refresh -33.87 151.21`) would be read as options by Click, so `refresh`
   is registered with `context_settings={"ignore_unknown_options": True}`;
   the same goes for `--lat`/`--lon` values of `tidewater-location grab` if
   they turn out to need it.

## Tests

- provider: a recorded response gives the exact file set of §6, with units;
  `forecast/temp` starts at the current hour; `history/temp` ends before it;
  lengths match the settings; a place with a non-UTC, non-integer-hour offset
  (e.g. Kathmandu) gets the right local dates; `null` values in a series.
- naming: `52.374, 4.8897` → `52.37/4.89`; negative values; `-0.001`.
- cli: `refresh -33.87 151.21` parses; two forms at once → exit 2.
- refresh: all files share one `age`; `meta` has the newest mtime; explicit
  place does not move `std/weather`; `--ip`/`--named` without the cache file
  → exit 1 naming the command; provider failure leaves the directory as it was.
- daemon: `set nl/amsterdam` → one refresh and `std/weather` repointed; an ip
  change within the same rounded cell → none; a re-grab that moved the place
  → one.
- monitor: `std/weather/meta` changes once per refresh.

## Done when

- The full chain runs: a change of public ip ends in a repointed
  `std/weather` with no manual step.


Phase 7 — packaging and end-to-end
==================================

Goal: installable and operable.

## Work

1. `systemd/tidewater-{public-ip,location,weather}.service` user units:
   `Restart=on-failure`, `WantedBy=default.target`. No ordering between them
   is needed — a daemon waits for its upstream (§3.2 step 5) — and none is
   declared.
2. End-to-end test: three daemons as subprocesses on one `tmp_path` root,
   against a local fake of the four provider endpoints (provider base URLs
   overridable through undocumented `TIDEWATER_*_URL` variables, for this test
   only). Scenario: start in reverse order → all `std/` links appear → fake a
   new public ip → `std/weather` moves → `set` a manual location →
   `std/weather` moves → new public ip → `std/weather` stays → kill one
   daemon mid-run → no partial file, no dangling temporary file.
3. `README.md`: install, enable the units, the consumer contract (read
   `std/`, judge by `age`, watch with `tidewater-monitor`), the commands.
4. CI: lint, unit tests, end-to-end test.

## Done when

- A fresh machine goes from `uv tool install` and `systemctl --user enable --now`
  to a populated `std/` without further steps.


Phase 8 — Nix flake and NixOS module
====================================

Goal: install and run tidewater on NixOS with one module import, with a
default config in `/etc` that can be replaced by a file of your own.

## Config location

The module writes the config to `/etc/xdg/tidewater/config.toml`. NixOS puts
`/etc/xdg` in `$XDG_CONFIG_DIRS`, so the lookup added in phase 1 finds it with
no `--config` flag. The daemons, and any `tidewater-location set` run by hand,
then read the same file. A user's own `~/.config/tidewater/config.toml` still
takes precedence over it, as the XDG lookup order says.

The units do not pass `--config`. Passing it would make the daemons ignore a
user's own file while the commands run by hand still read it, so the two
would see different settings.

## Work

1. `flake.nix` at the repository root. Inputs: `nixpkgs` (unstable, for
   `python315`). The outputs below are provided for `x86_64-linux` and
   `aarch64-linux`.
   - `packages.default`: `python315Packages.buildPythonApplication` with
     `pyproject = true`, `hatchling` as build system, dependencies from
     nixpkgs (`pydantic`, `httpx`, `watchfiles`, `typer`). The unit tests run
     in `checkPhase` (`pytestCheckHook`, `live` marker excluded), so a
     dependency version in nixpkgs that breaks tidewater fails the build. The
     package also installs the phase 7 unit files under
     `lib/systemd/user/`, for people who use the package without the module.
   - `apps`: one per executable, so `nix run .#tidewater-monitor -- …` works.
   - `overlays.default`: adds `tidewater` to `pkgs`.
   - `nixosModules.default`: the module below.
   - `devShells.default`: `python315`, `uv`, `ruff`. `uv` keeps working as
     the development tool from phase 1. Nix only builds the release package.
   - `checks`: the package build and the VM test from step 4.
2. The module: `services.tidewater`.

   | option | type | default |
   |---|---|---|
   | `enable` | bool | `false` |
   | `package` | package | the flake's package |
   | `settings` | TOML attrset (`pkgs.formats.toml`) | the §3.3 values, see below |
   | `configFile` | null or path | `null` |
   | `daemons` | list of `"public-ip"`, `"location"`, `"weather"` | all three |

   - Default `settings`:
     `{ public-ip.refresh-cadence = 10; location.refresh-cadence = 0;
     weather = { refresh-cadence = 30; forecast-days = 7; history-days = 7; }; }`.
     There is no `root` key, so each user gets their own
     `~/.local/state/tidewater`. The values are set with `mkDefault`, so a
     user can override one key and keep the rest.
   - `configFile`: when set, `/etc/xdg/tidewater/config.toml` is that file
     and `settings` is ignored. If both are set explicitly, the module raises
     an assertion; it does not silently ignore one of them. A path inside the
     user's flake is copied into the store. A string path outside the store
     (`"/home/me/tidewater.toml"`) is linked as is, so it can be edited
     without a rebuild.
   - The settings are not checked at build time. The pydantic models check
     them when a daemon starts (unknown keys are an error, §3.3), and a bad
     config shows up as a unit that fails at start.
   - `environment.systemPackages` gets the package, so the commands and
     `tidewater-monitor` are on every user's `PATH`.
   - `systemd.user.services.tidewater-{name}` for each entry of `daemons`:
     `ExecStart = "${package}/bin/tidewater-{name} daemon"`,
     `Restart = "on-failure"`, `wantedBy = [ "default.target" ]`, and
     `restartTriggers` on the config file so that a rebuild with new
     settings restarts the daemons. As in phase 7, there is no ordering
     between the units. These are user services, so they start for every
     user who logs in. That matches §3.2 (one state tree per user). A
     per-user selection belongs in a home-manager module, which is not in
     this plan.
3. Unit files: the module defines the units itself and does not reuse the
   files from phase 7. Phase 7's units assume the executables are on `PATH`,
   and on NixOS `ExecStart` has to point into the store.
4. VM test (`nixosTest`, under `checks`). The machine imports the module and
   has one user with linger enabled, so the user services start without a
   login. The VM has no network, so the providers are faked with the
   `TIDEWATER_*_URL` variables of phase 7 (set on the units through
   `systemd.user.services.*.environment` in the test only). The test checks:
   - `/etc/xdg/tidewater/config.toml` has the defaults;
   - all three units are active and the user's `std/weather` appears;
   - a second machine with `configFile` set gets that file in `/etc/xdg`;
   - a `settings` override of `weather.refresh-cadence` reaches the file
     while the other keys keep their defaults;
   - an unknown key leaves the unit failed, with the pydantic error in the
     journal.
5. README: a NixOS section with the flake input, the module import, and
   one example each for `settings` and `configFile`.

## Example

```nix
{
  inputs.tidewater.url = "github:…/tidewater";

  outputs = { nixpkgs, tidewater, ... }: {
    nixosConfigurations.host = nixpkgs.lib.nixosSystem {
      modules = [
        tidewater.nixosModules.default
        {
          services.tidewater.enable = true;
          services.tidewater.settings.weather.forecast-days = 3;
          # or: services.tidewater.configFile = ./tidewater.toml;
        }
      ];
    };
  };
}
```

## Done when

- `nix flake check` passes, including the VM test.
- On a NixOS machine, importing the module and setting `enable = true`, then
  `nixos-rebuild switch`, gives every user who logs in a populated `std/`
  without further steps. Changing `settings` or `configFile` and rebuilding
  restarts the daemons with the new config.


Not in this plan
================

Left out because the design does not ask for them: locking between two
instances of the same daemon (atomic writes make it harmless), removal of old
cache directories, provider selection or API keys, unit conversion, and
platforms without inotify-style watching beyond what `watchfiles` gives for free.
