# keyboard

Infrastructure: [design.md](design.md). This document has two parts: the `keyboard`
interface, and `hyprland_keyboard`, the plugin shipped with dome-of-the-rock.

[mouse](design-mouse.md) and [touchpad](design-touchpad.md) follow the same pattern.

## Interface `keyboard`, version 1, singleton

Keyboard layouts and switching between them, and key repeat. Settings apply to every
keyboard, and can be overridden per keyboard.

### Files

| Path | Content |
|---|---|
| `cache/keyboard/devices/{device}` | One per connected keyboard, by the compositor's device name |
| `cache/keyboard/settings` | The saved settings: defaults, and overrides per device name |

`devices/{device}`:

```json
{"device": "at-translated-set-2-keyboard", "layout": "us", "layouts": ["us", "de"],
 "variant": ["", "nodeadkeys"], "options": "caps:escape", "repeat_rate": 25,
 "repeat_delay": 600}
```

`layout` is the active one; `layouts` and `variant` are parallel lists. The values are
what the device has now: the defaults, with its override on top.

`settings`:

```json
{"default": {"layouts": ["us", "de"], "variant": ["", "nodeadkeys"],
 "options": "caps:escape", "repeat_rate": 25, "repeat_delay": 600},
 "devices": {"keychron-k2": {"layouts": ["us"]}}}
```

An override holds only the keys it changes. Devices not connected keep their override.

### Std link

| Link | Points at | Condition |
|---|---|---|
| `std/keyboard` | `cache/keyboard/devices/{device}` | The main keyboard: the one marked main by the compositor, else the first |

### Commands

Each takes an optional `device: str`. Without it, the default for all keyboards is
changed; with it, that keyboard's override. Changes are saved in `settings` and applied.

| Command | Arguments | Effect |
|---|---|---|
| `layouts` | `layouts: list[str]`, `variant: list[str]` (optional), `options: str` (optional) | Sets the layouts to switch between |
| `repeat` | `rate: int` (per second), `delay: int` (ms) | |
| `reset` | `device: str` | Removes that keyboard's override |
| `next` | `device: str` (optional; default all) | Switches to the next layout. Not saved |

### Events

| Event | Data | When |
|---|---|---|
| `changed` | `path` | A file was written with different content, including when the active layout switched |
| `removed` | `path` | A keyboard was unplugged |

### Listens, timers, watches

None.

## Plugin `hyprland_keyboard`

`hyprland_keyboard`, `hyprland_mouse` and `hyprland_touchpad` share one base: reading
devices, applying settings with `hyprctl keyword`, and re-applying on change. They
differ in which devices they take and which keys they set.

### Settings

None.

### Streams

| Stream | Program |
|---|---|
| `hypr` | Hyprland's event socket, as in [display](design-display.md) |
| `udev` | `udevadm monitor --udev --subsystem-match=input`, for keyboards plugged in or out (Hyprland has no event for that) |

### Behaviour

**read**: `hyprctl devices -j`, the `keyboards` list, which gives name, active keymap and
`main`. Layouts and repeat come from the applied settings. Write and remove files.

**apply**: defaults go to `hyprctl keyword input:kb_layout`, `input:kb_variant`,
`input:kb_options`, `input:repeat_rate`, `input:repeat_delay`. Each override goes to
`hyprctl keyword device[{name}]:kb_layout` and so on.

| Trigger | Does |
|---|---|
| `start()` | **apply** `settings`; **read** |
| `hypr` line `activelayout>>` | **read** |
| `hypr` line `configreloaded>>` | **apply**; **read**. A reload resets everything to Hyprland's config file |
| `udev` line | **apply** (a new device needs its override); **read** |
| `layouts`, `repeat`, `reset` | Update `settings`; **apply**; **read** |
| `next` | `hyprctl switchxkblayout {device|all} next`; **read** |

## Open

1. **`device[...]` keywords.** Setting per-device options at run time with
   `hyprctl keyword device[name]:...` needs a recent Hyprland; untested here (Hyprland
   was not running).
