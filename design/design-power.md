# power

Infrastructure: [design.md](design.md). This document has two parts: the `power`
interface, and `upower`, the plugin shipped with dome-of-the-rock.

## Interface `power`, version 1, singleton

Batteries, mains power, and the power profile.

### Files

| Path | Content |
|---|---|
| `cache/power/status` | The whole machine |
| `cache/power/batteries/{battery}` | One per battery, by its kernel name (`BAT0`) |

`status`:

```json
{"ac": false, "percent": 64, "state": "discharging", "time_to_empty": 9840,
 "time_to_full": null, "profile": "balanced", "profiles": ["power-saver", "balanced", "performance"]}
```

| Key | Type | |
|---|---|---|
| `ac` | bool | On mains power |
| `percent` | 0 to 100 or `null` | All batteries together; `null` without a battery |
| `state` | `"charging"`, `"discharging"`, `"full"`, `"not-charging"` or `null` | |
| `time_to_empty`, `time_to_full` | seconds or `null` | Estimates |
| `profile` | string or `null` | The current power profile; `null` if the system has none |
| `profiles` | list | The profiles that can be chosen |

`batteries/{battery}`: `battery`, `percent`, `state`, `time_to_empty`, `time_to_full`,
`health` (capacity now against design capacity, percent), `model`.

### Std link

| Link | Points at | Condition |
|---|---|---|
| `std/power` | `cache/power/status` | Always |

### Commands

| Command | Arguments | Effect |
|---|---|---|
| `profile` | `name: str` | Switches the power profile; must be one of `profiles` |
| `update` | none | Re-reads all state |

### Events

| Event | Data | When |
|---|---|---|
| `changed` | `path` | A file was written with different content |
| `removed` | `path` | A battery disappeared |
| `low` | `percent` | Discharging and `percent` fell to or below `low_percent` |
| `critical` | `percent` | Discharging and `percent` fell to or below `critical_percent` |

`low` and `critical` are emitted once per discharge: on crossing the threshold, not on
every percent below it. Plugging in resets them. What to do about it (a notification,
suspending) is for listeners.

### Listens, timers, watches

None.

## Plugin `upower`

Wraps UPower (`upower`) and power-profiles-daemon (`powerprofilesctl`).

### Settings

| Setting | Default | |
|---|---|---|
| `low_percent` | 15 | |
| `critical_percent` | 5 | |

### Streams

| Stream | Program |
|---|---|
| `up` | `upower --monitor` |

### Timers

| Timer | Default | Purpose |
|---|---|---|
| `profile` | every 30 s | powerprofilesctl has no change stream; a profile changed elsewhere shows up within 30 seconds |

### Behaviour

**sync**: `upower -e` lists devices; `upower -i {path}` for the display device and each
battery and line power; `powerprofilesctl get` and `powerprofilesctl list`. Write and
remove files; emit `low` and `critical` on crossing.

| Trigger | Does |
|---|---|
| `start()`, `up` line, `profile` timer, `update` | **sync** |
| `profile` | `powerprofilesctl set {name}`, **sync** |

The profile is not saved by dome-of-the-rock: power-profiles-daemon already restores
it after a reboot.

## Open

None.
