# brightness

Infrastructure: [design.md](design.md). This document has two parts: the `brightness`
interface, and `brightnessctl`, the plugin shipped with dome-of-the-rock.

## Interface `brightness`, version 1, singleton

Screen brightness, and dimming for [idle](design-idle.md). Devices are listed one per
file, so a plugin covering external monitors (DDC/CI) can implement the same interface
later.

### Files

| Path | Content |
|---|---|
| `cache/brightness/devices/{device}` | One per device, by its kernel name (`intel_backlight`) |
| `cache/brightness/saved` | `{"{device}": percent, ...}`: the last brightness set by command, per device |

`devices/{device}`:

```json
{"device": "intel_backlight", "percent": 60, "dimmed": false}
```

### Std link

| Link | Points at | Condition |
|---|---|---|
| `std/brightness` | `cache/brightness/devices/{device}` | The built-in panel: the first device, or the `device` setting |

### Commands

| Command | Arguments | Effect |
|---|---|---|
| `set` | `value: int`, `relative: bool` (default false), `device: str` (default: the `std/brightness` device) | Sets the brightness in percent, or changes it by `value`. Clamped to `min_percent` .. 100. Saved |
| `dim` | `on: bool` | On: lower every device to `dim_percent` of its current value, remembering it. Off: restore. Not saved |

A `set` while dimmed ends the dim, and sets that value.

### Events

| Event | Data | When |
|---|---|---|
| `changed` | `path` | A device file was written with different content |

Brightness keys handled by the firmware also produce `changed`.

### Listens, timers, watches

None.

## Plugin `brightnessctl`

Wraps `brightnessctl`, which works for backlight devices without root (through logind).
External monitors do not appear.

### Settings

| Setting | Default | |
|---|---|---|
| `device` | `null` | Which backlight is the panel. `null`: the first one |
| `min_percent` | 1 | `set` never goes lower, so the screen never goes black |
| `dim_percent` | 30 | Dimmed brightness, as a percentage of the current one |

### Streams

| Stream | Program |
|---|---|
| `udev` | `udevadm monitor --udev --subsystem-match=backlight` |

### Behaviour

**read**: `brightnessctl --class=backlight -m -l` lists every device with its current and
maximum value, as CSV. Write the files.

| Trigger | Does |
|---|---|
| `start()` | **read**; apply `saved`; **read** |
| `udev` line | **read** |
| `set` | `brightnessctl -d {device} set {n}%`; update `saved`; **read** |
| `dim on` | Remember each device's percent; set each to that × `dim_percent` / 100; **read** |
| `dim off` | Set each back; **read** |

## Open

1. **Firmware key changes and `udev`.** Most laptops send a udev change event when the
   firmware changes the backlight; some do not, and their key presses then show up only
   on the next **read**. A slow timer would cover those, if needed.
