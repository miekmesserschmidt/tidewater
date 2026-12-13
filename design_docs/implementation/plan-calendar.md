tidewater — implementation plan: calendars
==========================================

This plan implements `../design/design-calendar.md` (referred to as C§n) on
top of tidewater 0.4.0. The conventions of `plan.md` hold. A phase is done
when its "done when" holds and the whole suite and `nix flake check` pass.

| phase | delivers | design |
|---|---|---|
| 1 | settings, schema, paths, dependencies | C§1, C§2 Schema, Settings |
| 2 | provider: fetch or read, parse, expand | C§2 Schema |
| 3 | commands: `set`, `rm`, `ls`, `refresh` | C§2 Commands |
| 4 | the daemon | C§2 Daemon |
| 5 | packaging: Nix, end-to-end test, docs, release | C§1.1 |

Tests use recorded `.ics` fixtures in `tests/fixtures/calendars/`: a plain
event, an all-day event, a weekly recurring event with an `EXDATE` and a
moved occurrence (`RECURRENCE-ID`), an event in another time zone, a floating
event, and a cancelled event. URLs are served by `httpx.MockTransport` in unit
tests and by the fake providers (`tests/fake_providers.py`, extended with
`/calendars/{name}.ics`) in the end-to-end and VM tests. Time is fixed through
an injected `now`, as in the weather tests.


Phase 1 — settings, schema, paths
=================================

1. `pyproject.toml` and `nix/package.nix`: `icalendar`, `recurring-ical-events`.
2. `core/config.py`: `CalendarSourceSettings` (`name` pattern `[a-z0-9-]+`,
   exactly one of `url`, `url-file`, `path`; optional `color` validated by the
   `rrggbb` of `wallpaper_colors.schema`, moved to `core` for sharing) and
   `CalendarSettings` (`refresh-cadence` 5, `past-days` 7 ≥ 0, `future-days`
   60 ≥ 1, `source` list with unique names). `config/config.toml` gains the
   `[calendar]` defaults, no sources.
3. `core/paths.py`: `calendars_dir`, `calendar_dir(name)`, `calendars_link`.
4. `calendar/schema.py`: `CalendarData`, `Event`, `Events` (C§2), and
   `definition_hash(data)` over the definition fields (not `age`).

Tests: config — url / url-file / path exclusive, bad name, duplicate names,
bad color, defaults; schema — exactly one source in `CalendarData`, all-day
events take dates and timed ones UTC datetimes.


Phase 2 — provider
==================

`calendar/provider.py`:

1. `async source_bytes(data, client)`: GET the URL (`core.http`, which gains a
   `get_bytes` next to `get_json`), read `url-file` then GET, or read the
   path. Errors become `ProviderError` naming the calendar, never the URL
   (it may be secret).
2. `parse(ics_bytes, name, color, window_start, window_end, local_tz)
   -> Events`: `icalendar.Calendar.from_ical`, then
   `recurring_ical_events.of(cal).between(start, end)`; map each component to
   `Event` (C§2 rules for UTC, floating times, all-day dates, status), sort by
   start. Invalid iCalendar is a `ProviderError`.
3. `window(now, past_days, future_days, local_tz)`.

Tests, one per fixture: counts and times in the window; the `EXDATE`
occurrence absent and the moved one at its new time; the other-zone event in
UTC; the floating event in the machine's zone (`TZ` set in the test);
all-day dates; cancelled status; garbage input → `ProviderError`; an http
404 → `ProviderError` without the URL in the message.


Phase 3 — commands
==================

1. `calendar/refresh.py`:
   - `set_calendar(paths, settings, name, source, color)`, `remove(paths,
     settings, name)`, `list_calendars(paths, settings)`; refusing config names.
   - `sync_config(paths, settings)`: write `data` for each configured source
     whose definition changed, remove config calendars no longer configured.
   - `async refresh(paths, settings, name=None, *, client=None, now=None)`:
     sync, then for each calendar fetch and parse concurrently (`gather` with
     `return_exceptions`), then — no await from here on — write `ics` and
     `events` of the successful ones, ensure `std/calendars`, and raise one
     `RefreshError` listing the failures.
2. `calendar/cli.py`: `set` (source optional for an existing calendar, a URL
   when it starts with `http://`/`https://`, else a readable file), `rm`,
   `ls` (URLs shortened to scheme, host, `…` and the last path segment),
   `refresh [name]` (unknown name → exit 2), `daemon`.
3. Entry point `tidewater-calendar`.

Tests: `set` new without source → exit 2; `set` existing with only `--color`
keeps the source; relative path made absolute; `set`/`rm` of a config name →
exit 1; `rm` removes the directory; `ls` hides the URL's secret part;
`refresh` writes `ics` and `events` for each, one failing calendar keeps its
old files and the exit status is 1; `refresh NAME` touches only that one; a
config calendar removed from the config disappears on refresh; `url-file`
read at refresh, its content never in `data`, `ls`, logs or errors.


Phase 4 — daemon
================

1. `input_changed(paths, settings)`: C§2 Daemon — per calendar, `events`
   missing or its `definition` ≠ `definition_hash(data)`; or config sources ≠
   config calendars on disk.
2. `add_daemon` with watch `(std/calendars,)`, cadence from settings. The
   watch is recursive (a directory endpoint), so `set`/`rm` are changes.

Tests (real watches, mocked HTTP): `set` → one refresh of that calendar;
`rm` → no fetch; `set --color` → a refresh; the daemon's own writes of `ics`
and `events` → no refresh; started with no calendars → refresh succeeds and
nothing is logged as failed.


Phase 5 — packaging and release
===============================

1. `systemd/tidewater-calendar.service`; NixOS module: `"calendar"` in the
   daemon enum and the default list (with no calendars it only idles).
2. Fake providers serve `/calendars/{name}.ics` from the fixtures, shifted to
   the current week like the forecast.
3. End-to-end test: `set` two calendars (URL and file) with the daemon running,
   `rm` one, SIGTERM mid-refresh leaves whole files.
4. VM test: a config calendar with `url-file` pointing at a file created in
   the test; its events appear for alice; the URL is not in `/etc` or the
   journal.
5. README section (commands, the events schema, `url-file`), design and
   changelog; version 0.5.0.

Done when a NixOS machine with one `[[calendar.source]]` gives every user a
`std/calendars/{name}/events` that follows the calendar within 5 minutes.
