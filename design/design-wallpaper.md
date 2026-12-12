# wallpaper

Infrastructure: [design.md](design.md). This document has two parts: the `wallpaper`
interface, and `wallpaper_cmd`, the plugin shipped with dome-of-the-rock.

## Interface `wallpaper`, version 1, singleton

Says which image is the wallpaper, and puts it on screen.

### Files

None. The interface caches nothing.

### Std link

| Link | Points at | Condition |
|---|---|---|
| `std/wallpaper` | An image file anywhere on the system | The image given to the last `set`. Absent until the first `set` |

This is the one std link that is absolute and points outside `{root}`.

### Commands

| Command | Arguments | Effect |
|---|---|---|
| `set` | `path: str`, absolute path of an image | Points `std/wallpaper` at it and displays it. Fails (nothing changes, `core` `error`) if the file does not exist |

### Events

| Event | Data | When |
|---|---|---|
| `changed` | `path` | `std/wallpaper` now points at a different file |

`set` with the path that is already current emits nothing.

### Listens

Nothing.

### Timers

None.

## Plugin `wallpaper_cmd`

Displays the wallpaper by running a command from the config, so one plugin serves any
compositor that has a wallpaper tool.

### Settings

| Setting | Default | |
|---|---|---|
| `command` | `["swaybg", "-m", "fill", "-i", "{path}"]` | The program to run. `{path}` is replaced by the image path |

### Behaviour

Wallpaper tools come in two kinds: those that stay running while the image is shown
(`swaybg`) and those that hand the image to a daemon and exit (`swww img`). One rule
covers both: the plugin starts the command and does not wait for it, and before starting
it again it terminates the previous one if that is still running.

- `set`: check the file exists; point the link; terminate the previous command; start
  the new one; emit `changed`.
- `start()`: if `std/wallpaper` resolves, start the command for it. No event, since
  nothing changed.
- `stop()`: terminate the command.

This plugin starts its program directly instead of using `ctx.run`, because `ctx.run`
waits for the program to exit.

## Open

1. **Default command.** `swaybg` assumes a wlroots compositor. Tell me which compositor
   you run and I will set the default to match.
2. **One image for all outputs.** There is no per-monitor wallpaper.
3. **No slideshow.** Rotating wallpapers would be a timer and a directory setting in
   another plugin for this interface.
