# display

Infrastructure: [design.md](design.md). This document has two parts: the `display`
interface, and `hyprland_display`, the plugin shipped with dome-of-the-rock.

## Interface `display`, version 1, singleton

The connected outputs (monitors): mode, scale, rotation, whether each is on, and where
they sit relative to each other. Layouts are remembered per set of monitors and
re-applied when the same monitors are plugged in again.

### Files

| Path | Content |
|---|---|
| `cache/display/outputs/{output}` | One per connected output, by its connector name (`eDP-1`, `DP-2`) |
| `cache/display/layouts/{set}` | A remembered layout for one set of monitors |

`outputs/{output}`:

```json
{"output": "DP-2", "make": "Dell Inc.", "model": "U2720Q", "serial": "8XYZ123",
 "enabled": true, "mode": {"width": 3840, "height": 2160, "refresh": 60.0},
 "modes": [{"width": 3840, "height": 2160, "refresh": 60.0}, "..."],
 "scale": 1.5, "transform": 0, "position": {"x": 1920, "y": 0}}
```

| Key | Type | |
|---|---|---|
| `mode` | width, height in pixels, refresh in Hz | The current mode |
| `modes` | list of the same | Every mode the output offers |
| `scale` | float | |
| `transform` | 0, 90, 180, 270 | Clockwise rotation |
| `position` | x, y | Top-left corner in the compositor's layout coordinates, which are in logical pixels (pixels divided by scale) |

**Monitor identity.** Connector names change when a monitor moves to another port.
`make`, `model` and `serial` identify the monitor itself; layouts use those.

**`layouts/{set}`.** `{set}` is the first 16 hex digits of the SHA-256 of the sorted
`make|model|serial` of every connected output. The file is a JSON array with one entry
per monitor: `make`, `model`, `serial`, `enabled`, `mode`, `scale`, `transform`,
`position`. Connector names are not stored.

Files of outputs that are unplugged are removed. Layouts are never removed.

### Std link

| Link | Points at | Condition |
|---|---|---|
| `std/display` | `cache/display/outputs` | Always |

### Commands

| Command | Arguments | Effect |
|---|---|---|
| `set` | `output: str`, and any of `width`, `height`, `refresh`, `scale`, `transform`, `enabled` | Changes those properties. `width`/`height`/`refresh` must match one of `modes` (refresh to within 0.5 Hz); omitted `refresh` picks the highest for that size |
| `place` | `output: str`, `relation: "left-of" \| "right-of" \| "above" \| "below" \| "mirror"`, `of: str`, `align: "start" \| "center" \| "end"` (default `start`) | Moves `output` next to `of`. `align` lines up top edges (`start`), centres or bottom edges for left/right; left edges, centres or right edges for above/below |
| `position` | `output: str`, `x: int`, `y: int` | Absolute placement, for layouts `place` cannot express |
| `update` | none | Re-reads all state |

After every successful `set`, `place` or `position` the current layout is saved under
the current `{set}`.

**`place`** works in logical pixels, so mixed scales line up. `output` is moved; `of`
and every other output stay where they are. Then the whole layout is shifted so the
smallest x and y are 0. Example: `DP-2` (2560x1440 logical) `right-of eDP-1`
(1920x1200 logical, at 0,0) with `align=center` puts `DP-2` at x 1920, y −120, and the
shift moves everything down by 120.

`mirror` shows `of`'s picture on `output`.

Overlaps that `position` creates are the user's to fix; `place` never creates one
unless another output was already in the way.

### Events

| Event | Data | When |
|---|---|---|
| `changed` | `path` | An output file was written with different content, or a layout was saved |
| `removed` | `path` | An output was unplugged |
| `layout-applied` | `set` | A remembered layout was applied because its set of monitors became connected |

### Listens, timers, watches

None.

## Plugin `hyprland_display`

Wraps Hyprland through `hyprctl`.

### Settings

None.

### Streams

| Stream | Program |
|---|---|
| `hypr` | `socat -U - UNIX-CONNECT:$XDG_RUNTIME_DIR/hypr/$HYPRLAND_INSTANCE_SIGNATURE/.socket2.sock`: Hyprland's event socket, one line per event |

### Behaviour

**read**: `hyprctl monitors all -j` gives every output with its make, model, serial,
modes, current mode, scale, transform, position and `disabled` flag. Write or remove
output files.

**apply(output, props)**: `hyprctl keyword monitor "{output},{w}x{h}@{r},{x}x{y},{scale},transform,{t}"`,
or `"{output},disable"`. Hyprland applies it at once. Hyprland's transform numbers 0 to
3 are 0, 90, 180, 270 degrees; 4 to 7 (flipped) are not exposed.

| Trigger | Does |
|---|---|
| `start()` | **read**; if a layout is saved for the current set, apply it |
| `hypr` line `monitoraddedv2>>` or `monitorremovedv2>>` | **read**; if a layout is saved for the new set, apply it, **read**, emit `layout-applied` |
| `hypr` line `configreloaded>>` | Re-apply the saved layout for the current set: `hyprctl reload` resets monitors to the config file's `monitor=` lines |
| `set`, `place`, `position` | Compute the new properties, **apply** each changed output, **read**, save the layout |
| `update` | **read** |

`mirror` is `hyprctl keyword monitor "{output},preferred,auto,1,mirror,{of}"`.

When no layout is saved for a set, nothing is applied and Hyprland's own `monitor=`
lines decide; the first change through dome-of-the-rock saves one.

## Open

1. **Brightness** is not here. External monitors need DDC/CI (`ddcutil`) and laptop
   panels the backlight; it is listed in [outstanding.md](outstanding.md) as its own
   interface.
