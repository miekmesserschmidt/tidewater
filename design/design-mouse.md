# mouse

Infrastructure: [design.md](design.md). This document has two parts: the `mouse`
interface, and `hyprland_mouse`, the plugin shipped with dome-of-the-rock. It follows
the pattern of [keyboard](design-keyboard.md): defaults for every mouse, overrides per
device, saved and re-applied.

## Interface `mouse`, version 1, singleton

Pointer speed, acceleration, scrolling and handedness of mice. Touchpads are
[touchpad](design-touchpad.md).

### Files

| Path | Content |
|---|---|
| `cache/mouse/devices/{device}` | One per connected mouse, with its effective settings |
| `cache/mouse/settings` | `{"default": {...}, "devices": {"{device}": {...}}}` |

Settings keys:

| Key | Type | Default | |
|---|---|---|---|
| `speed` | float, -1 to 1 | 0 | Pointer speed |
| `accel` | `"adaptive"` or `"flat"` | `adaptive` | Pointer acceleration |
| `natural_scroll` | bool | false | |
| `scroll_factor` | float | 1.0 | |
| `left_handed` | bool | false | Swap buttons |

### Std link

None. There is no "main" mouse.

### Commands

As in [keyboard](design-keyboard.md): each takes an optional `device: str`, changes the
default or that device's override, saves and applies.

| Command | Arguments |
|---|---|
| `set` | any of `speed`, `accel`, `natural_scroll`, `scroll_factor`, `left_handed` |
| `reset` | `device: str` |

### Events

| Event | Data | When |
|---|---|---|
| `changed` | `path` | A file was written with different content |
| `removed` | `path` | A mouse was unplugged |

### Listens, timers, watches

None.

## Plugin `hyprland_mouse`

Shares the base of [hyprland_keyboard](design-keyboard.md#plugin-hyprland_keyboard),
with the same streams and triggers.

**read** takes the `mice` list of `hyprctl devices -j`, without the touchpads (see
[touchpad](design-touchpad.md) for how they are told apart).

**apply**: Hyprland's `input:` options apply to mice **and** touchpads. So the mouse
defaults are set as `input:sensitivity`, `input:accel_profile`, `input:natural_scroll`,
`input:scroll_factor`, `input:left_handed`, and the touchpad plugin sets its values on
each touchpad as a `device[...]` override, which wins. Mouse overrides are
`device[{name}]:...`.

### Settings

None.

## Open

None beyond [keyboard](design-keyboard.md)'s.
