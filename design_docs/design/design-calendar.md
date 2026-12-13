tidewater — calendars
=====================

This document adds `tidewater-calendar` to tidewater (`design.md`, referred to
as §n; `design-wallpaper.md` as W§n). It follows the shared rules of §1–§3 and
is described with the same headings as §4–§6.

```
tidewater-calendar set / config.toml ──► cache/calendars/{name}/data
                                                   │ refresh (ics URL or file)
                                                   ▼
                    std/calendars ──► cache/calendars/{name}/ics, events
```

A calendar is an iCalendar (`.ics`) source: an http(s) URL — including the
"secret address" URLs of Google, Outlook, Proton and Fastmail — or a local
file. tidewater keeps a copy of the raw ics and a JSON list of the events in a
window around today, with recurring events expanded, so consumers never parse
iCalendar.


1. Changes to the shared design
===============================

## 1.1 Files

| path | owner | content |
|---|---|---|
| `cache/calendars/{name}/data` | calendar | file: the calendar's definition |
| `cache/calendars/{name}/ics` | calendar | file: the raw iCalendar data, as fetched |
| `cache/calendars/{name}/events` | calendar | file: the events in the window |
| `std/calendars` | calendar | → `../cache/calendars` (a directory) |

`ics` is the one non-JSON file under `cache/` (rule 2): it is kept as fetched,
for consumers that want the full calendar. It is still written atomically.

## 1.2 Settings

`config.toml` gains a `[calendar]` table and an array of `[[calendar.source]]`
tables (§2 Settings).

## 1.3 Package

```
tidewater/
  calendar/   schema.py  provider.py  refresh.py  cli.py
```

New dependencies: `icalendar` and `recurring-ical-events` (both in nixpkgs).


2. tidewater-calendar
=====================

## Files

```
{root}/cache/calendars/{name}/data
{root}/cache/calendars/{name}/ics
{root}/cache/calendars/{name}/events
{root}/std/calendars                    → ../cache/calendars
```

- `{name}` is lower case, `[a-z0-9-]+`: `work`, `nl-holidays`.
- A calendar comes from one of two places, its *origin*:
  - **command**: `tidewater-calendar set` writes `data`; `rm` removes the
    directory. These are per user, so private URLs stay in the user's state
    directory.
  - **config**: a `[[calendar.source]]` in `config.toml`. `refresh` writes its
    `data` from the config, and removes the directory of a config calendar
    that is no longer in the config. `set` and `rm` refuse a name that the
    config defines.
- `std/calendars` is created on the first `set` or `refresh` and not changed
  afterwards. Consumers list it and read `std/calendars/{name}/events`.

## Schema

```python
class CalendarData(BaseModel):          # data
    name: str
    url: str | None                     # exactly one of url, url_file and path
    url_file: str | None                # a file whose content is the URL (not stored)
    path: str | None                    # absolute path of a local .ics file
    color: Color | None                 # "#rrggbb", for consumers to show it in
    origin: Literal["command", "config"]
    age: datetime                       # when the definition was written

class Event(BaseModel):
    uid: str
    summary: str | None
    location: str | None
    description: str | None
    all_day: bool
    start: datetime | date              # UTC datetime; local date when all_day
    end: datetime | date                # exclusive, as in iCalendar
    recurring: bool                     # an occurrence of a recurring event
    status: Literal["confirmed", "tentative", "cancelled"] | None

class Events(BaseModel):                # events
    name: str
    color: Color | None
    window_start: datetime              # UTC; events overlapping the window
    window_end: datetime
    events: list[Event]                 # sorted by start
    definition: str                     # hash of `data` the events were made from
    age: datetime
```

- The window is `past-days` before the start of today (local time of the
  machine) to `future-days` after it.
- An event is included when it overlaps the window. Recurring events are
  expanded into occurrences, with their exceptions and cancellations
  (`RECURRENCE-ID`, `EXDATE`) applied by `recurring-ical-events`.
- Timed events are converted to UTC; floating times (no time zone) are taken
  as the machine's local time. All-day events keep their dates.
- `definition` lets the daemon tell its own writes from a changed definition
  (§Daemon).

## Commands

```
tidewater-calendar set {name} [URL-OR-PATH] [--color COLOR]
tidewater-calendar rm {name}
tidewater-calendar ls
tidewater-calendar refresh [name]
```

- `set` writes `data` and ensures `std/calendars`. For a new calendar the
  source is required; for an existing one it is optional, so `set work
  --color '#4285f4'` changes only the color. A source starting with
  `http://` or `https://` is a URL; anything else is a path, made absolute,
  which must be a readable file. `set` fetches nothing: the daemon refreshes
  the calendar, or run `refresh`.
- `rm` removes `cache/calendars/{name}/` (its data, ics and events).
- `ls` prints one line per calendar: name, origin, color and source, with the
  secret part of a URL shortened (`https://calendar.google.com/…/basic.ics`).
- `refresh` without a name refreshes every calendar, config calendars first
  written or removed as above (rule 6). With a name, only that one.
  For each calendar: fetch the URL (through `core.http`) or read the file,
  parse it, expand the window, then write `ics` and `events`. A calendar that
  fails keeps its old files (rule 5); the others are still written. Exit 1
  when any failed, with every failure on stderr.

## Daemon

| | |
|---|---|
| refresh | `tidewater-calendar refresh` |
| watch | `std/calendars` (recursively: a `set` or `rm` is a change) |
| cadence | 5 minutes |

Input changed: a calendar's `data` differs from the `definition` its `events`
were made from, a calendar has no `events` yet, or a config calendar is
missing or no longer configured. Refreshes write only `ics` and `events`,
which leave this unchanged, so the daemon does not trigger itself.

A local file source is re-read on the cadence; edits to the file are not
watched.

With no calendars at all, a refresh does nothing and succeeds.

## Settings

```toml
[calendar]
refresh-cadence = 5            # minutes
past-days = 7
future-days = 60

[[calendar.source]]
name = "nl-holidays"
url = "https://example.org/holidays/nl.ics"
color = "#e8710a"

[[calendar.source]]
name = "work"
url-file = "/run/agenix/work-calendar-url"    # the URL is the file's content
```

A `[[calendar.source]]` has a `name`, exactly one of `url`, `url-file` and
`path`, and an optional `color`. `url-file` is for private URLs: the config
(world-readable in the Nix store under NixOS) holds only the path of a secret
file, and the URL is read from it at refresh time. `data` of such a calendar
records the `url-file`, not the URL.


3. Decisions
============

Settled with the user (December 2026):

- Consumers get the raw ics and JSON events with recurrences expanded; there
  is no merged agenda across calendars.
- Calendars come from commands and from config.toml; the config wins, and
  `set`/`rm` refuse its names.
- Private URLs in the config go through `url-file`.
- Sources: ics over http(s), and local files. No CalDAV with logins.
- Window 7 days back, 60 ahead; refresh every 5 minutes.

Settled here:

- The brainstorm's `data` holds the definition only; fetched data goes into
  `ics` and `events`, so a failed refresh never touches the definition.
- `set` does not fetch; the daemon (or `refresh`) does, as in the brainstorm.
- Local files are not watched, only re-read on the cadence.
