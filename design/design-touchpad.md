# touchpad

Infrastructure: [design.md](design.md). This document has two parts: the `touchpad`
interface, and `hyprland_touchpad`, the plugin shipped with dome-of-the-rock. It follows
the pattern of [keyboard](design-keyboard.md): defaults for every touchpad, overrides per
device, saved and re-applied.

## Interface `touchpad`, version 1, singleton

### Files

| Path | Content |
|---|---|
| `cache/touchpad/devices/{device}` | One per touchpad, with its effective settings |
| `cache/touchpad/settings` | `{"default": {...}, "devices": {"{device}": {...}}}` |

Settings keys:

| Key | Type | Default | |
|---|---|---|---|
| `enabled` | bool | true | |
| `speed` | float, -1 to 1 | 0 | |
| `accel` | `"adaptive"` or `"flat"` | `adaptive` | |
| `natural_scroll` | bool | true | |
| `scroll_factor` | float | 1.0 | |
| `tap_to_click` | bool | true | |
| `tap_and_drag` | bool | true | |
| `disable_while_typing` | bool | true | |
| `click` | `"areas"` or `"fingers"` | `fingers` | Right click by bottom-right area, or by two-finger click |

### Std link

| Link | Points at | Condition |
|---|---|---|
| `std/touchpad` | `cache/touchpad/devices/{device}` | The first touchpad. Absent without one |

### Commands

As in [keyboard](design-keyboard.md): optional `device: str`, saved and applied.

| Command | Arguments |
|---|---|
| `set` | any of the settings keys |
| `toggle` | `device: str` (optional): flips `enabled`, for a touchpad key |
| `reset` | `device: str` |

### Events

| Event | Data | When |
|---|---|---|
| `changed` | `path` | A file was written with different content |
| `removed` | `path` | A touchpad was unplugged |

### Listens, timers, watches

None.

## Plugin `hyprland_touchpad`

Shares the base of [hyprland_keyboard](design-keyboard.md#plugin-hyprland_keyboard),
with the same streams and triggers.

**Which devices are touchpads.** `hyprctl devices -j` lists touchpads among `mice`
without saying which they are. The plugin asks libinput through udev: a device whose
`ID_INPUT_TOUCHPAD=1` (from `udevadm info`) is a touchpad. It matches udev devices to
Hyprland names by the device name, lowercased with spaces as dashes, as Hyprland does.

**apply**: every setting goes on each touchpad as `device[{name}]:...` (both defaults
and overrides), so the mouse defaults set on `input:` never reach a touchpad. The keys
map to `enabled`, `sensitivity`, `accel_profile`, `natural_scroll`, `scroll_factor`,
`tap-to-click`, `drag_lock`/tap-and-drag, `disable_while_typing` and
`clickfinger_behavior`.

### Settings

None.

## Open

1. **Name matching** between udev and Hyprland is a heuristic. A device whose names
   differ is treated as a mouse.
