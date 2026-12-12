# timezone

Infrastructure: [design.md](design.md). This document has two parts: the `timezone`
interface, and `zoneinfo`, the plugin shipped with dome-of-the-rock.

## Interface `timezone`, version 1, singleton

The timezone of the system clock and of `std/location`, with offset and daylight saving,
and optionally keeping the system zone equal to the location's.

### Files

| Path | Content |
|---|---|
| `cache/timezone/system` | The zone the system clock uses (`/etc/localtime`) |
| `cache/timezone/location` | The zone of `std/location` |

Both have the same format:

```json
{"zone": "Europe/Amsterdam", "utc": "UTC+1", "offset_seconds": 3600, "dst": false,
 "next_transition": "2027-03-28T01:00:00Z"}
```

| Key | Type | |
|---|---|---|
| `zone` | IANA name | |
| `utc` | string | For display |
| `offset_seconds` | int | |
| `dst` | bool | Daylight saving in effect |
| `next_transition` | UTC time or `null` | The next offset change |

### Std link

| Link | Points at | Condition |
|---|---|---|
| `std/timezone` | `cache/timezone/system` | Always. The system zone is what clocks show, so it is the standard one |

### Commands

| Command | Arguments | Effect |
|---|---|---|
| `apply` | none | Sets the system zone to the location's zone |

### Events

| Event | Data | When |
|---|---|---|
| `changed` | `path` | A file was written with different content: the zone changed, or daylight saving started or ended |
| `differs` | `system`, `location` | The location's zone differs from the system's and `auto` is off: a hint for a UI to offer `apply`. Emitted when the difference appears, not repeatedly |

### Listens

| Event | Reaction |
|---|---|
| `location` v1 `changed` | Rewrite `location`; if `auto`, `apply`; else maybe `differs` |

### Timers

| Timer | Default | Purpose |
|---|---|---|
| `tick` | every 60 s | Notices daylight saving transitions and a system zone changed elsewhere |

## Plugin `zoneinfo`

Computes everything with Python's `zoneinfo`; no program and no network, except
`timedatectl` for `apply`.

### Settings

| Setting | Default | |
|---|---|---|
| `auto` | false | Keep the system zone equal to the location's |

### Behaviour

The location's zone comes from the `timezone` key of `std/location`
([location](design-location.md)), so this plugin looks nothing up.

**write(file, zone)**: compute offset, DST and the next transition for the zone now;
write.

| Trigger | Does |
|---|---|
| `start()`, `tick` | **write** `system` from the `/etc/localtime` link; **write** `location` from `std/location` |
| `location changed` | **write** `location`; then as in Listens |
| `apply` | `timedatectl set-timezone {zone}`; **write** `system` |

`timedatectl set-timezone` asks polkit. Depending on the system's polkit rules it may
show a password prompt, or fail without one; a failure is a `core` `error` event. On
NixOS with `time.timeZone` set in the system configuration, `/etc/localtime` is
read-only and `apply` always fails.

## Open

None.
