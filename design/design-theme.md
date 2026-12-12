# theme

Infrastructure: [design.md](design.md). This document has two parts: the `theme`
interface, and `theme_link`, the plugin shipped with dome-of-the-rock.

## Interface `theme`, version 1, singleton

Owns `std/theme/colors`, the colour theme of the desktop, and announces every change to
it. Plugins that apply the theme to applications (terminal, GTK, bar) listen to this
interface only, whatever the theme's source.

A **source** is a directory `std/themes/{source}/` with a `colors` file in the format of
[wallpaper-theme-computer](design-wallpaper-theme-computer.md). Today there is one:
`wallpaper`, kept by the [setter](design-wallpaper-theme-setter.md).

### Files

None.

### Std link

| Link | Points at | Condition |
|---|---|---|
| `std/theme/colors` | `std/themes/{source}/colors` | The source chosen with `use`. `wallpaper` until one is chosen |

The chosen source is not stored anywhere else: it is where the link points.

### Commands

| Command | Arguments | Effect |
|---|---|---|
| `use` | `source: str` | Points `std/theme/colors` at that source. Fails (nothing changes, `core` `error`) if `std/themes/{source}/colors` does not exist |

### Events

| Event | Data | When |
|---|---|---|
| `changed` | `path` | `std/theme/colors` resolves to a different file than before: the link itself was re-pointed (by `use` or by hand), or any link it goes through was. `path` is the file it now resolves to, relative to `{root}`, or `null` if it no longer resolves |

The interface knows nothing about where a source's link comes from. The wallpaper setter
re-pointing `std/themes/wallpaper/colors` produces `changed` only because the link
chain moved.

### Listens

Nothing.

### Timers

None.

### Watches

| Watch | Path |
|---|---|
| `colors` | `std/theme/colors` |

## Plugin `theme_link`

### Settings

None.

### Behaviour

The plugin remembers one value, the file `std/theme/colors` last resolved to. One
routine, **check**, compares what the link resolves to now with that value, and emits
`changed` and updates the value if they differ.

| Trigger | Does |
|---|---|
| `start()` | Create `std/theme/colors` pointing at `std/themes/wallpaper/colors` if missing. Remember what it resolves to; no event |
| `use` | Point the link at the source. The watch does the rest |
| `colors` watch tick | **check** |

Because **check** compares resolved files, a tick that changed nothing that matters
(for example a source that is not chosen) emits nothing.

## Open

None.
