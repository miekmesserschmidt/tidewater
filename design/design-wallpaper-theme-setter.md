# wallpaper-theme-setter

Infrastructure: [design.md](design.md). This document has two parts: the
`wallpaper-theme-setter` interface, and `wallpaper_theme`, the plugin shipped with
dome-of-the-rock.

## Interface `wallpaper-theme-setter`, version 1, singleton

Keeps the active colour theme in step with the wallpaper. It computes nothing itself: it
asks the [computers](design-wallpaper-theme-computer.md) and links to what they cached.

### Files

None.

### Std link

| Link | Points at | Condition |
|---|---|---|
| `std/themes/wallpaper/colors` | `cache/img-themes/{hash}/{theme}/colors` | The chosen theme for the image `std/wallpaper` points at. Re-pointed only once that file exists, so it never dangles. Absent until the first theme has been computed |

This makes `wallpaper` a theme source for the [theme](design-theme.md) interface, which
owns `std/theme/colors` and announces its changes.

The chosen theme is not stored anywhere else: it is the `{theme}` segment of where
`std/themes/wallpaper/colors` points.

### Commands

| Command | Arguments | Effect |
|---|---|---|
| `use` | `theme: str`, for example `matugen_light` | Chooses the theme and applies it to the current wallpaper |

### Events

| Event | Data | When |
|---|---|---|
| `updated` | `theme`, `path` | `std/themes/wallpaper/colors` was pointed at a different file. `path` is that file, relative to `{root}` |

### Listens

| Event | Reaction |
|---|---|
| `wallpaper` v1 `changed` | **apply** the wanted theme to the new image |

### Timers

None.

## Plugin `wallpaper_theme`

### Settings

| Setting | Default | |
|---|---|---|
| `theme` | `matugen_dark` | The theme to use when the link does not say yet (first run) |

### Behaviour

The plugin holds one value in memory, the wanted theme. One routine does everything:

**apply**:

1. Read where `std/wallpaper` points. If nowhere, stop.
2. `await` the command `ensure {image}` to `wallpaper-theme-computer/{theme}`, the one
   computer that produces the wanted theme (a theme's name is its computer's plugin
   name). This blocks the setter until the theme is computed, or found in the cache.
   Other computers are never asked, so nothing is computed that is not used.
3. Point `std/themes/wallpaper/colors` at
   `cache/img-themes/{hash of image}/{theme}/colors`. If the link moved, emit `updated`.

| Trigger | Does |
|---|---|
| `start()` | Wanted theme = the theme in the existing link, else the `theme` setting. **apply** |
| `wallpaper changed` | **apply** |
| `use` | Set the wanted theme. **apply** |

The setter hashes the image itself to find the path; commands return no data
([design.md](design.md) section 5.1).

While the setter waits it handles nothing else. A wallpaper that changes during a
computation is handled next, in order, so the link ends on the latest wallpaper. A `use`
command sent from the CLI replies only once the link has been set.

If the `ensure` fails (no running computer is named after the theme, matugen fails, or
it takes longer than 60 seconds) the link stays where it was and the failure is a `core`
`error` event; from the CLI, `use` replies `ok: false`.

## Open

None.

## Not in this version

- **Dark and light by time of day**: something that sends `use matugen_light` at
  sunrise.
