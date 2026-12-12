# lock

Infrastructure: [design.md](design.md). This document has two parts: the `lock`
interface, and `hyprlock`, the plugin shipped with dome-of-the-rock.

## Interface `lock`, version 1, singleton

Locks the screen, and says whether it is locked.

### Files

| Path | Content |
|---|---|
| `cache/lock/status` | `{"locked": true, "since": "2026-12-12T09:30:00Z"}`; `since` is `null` when unlocked |

### Std link

| Link | Points at | Condition |
|---|---|---|
| `std/lock` | `cache/lock/status` | Always |

### Commands

| Command | Arguments | Effect |
|---|---|---|
| `lock` | none | Locks the screen. Returns once the locker is running. Does nothing if already locked |

There is no `unlock` command. Only the locker unlocks, after the user authenticates;
a command that could unlock would be a way around the password.

### Events

| Event | Data | When |
|---|---|---|
| `changed` | `path` | `status` changed: locked or unlocked |

### Listens, timers, watches

None.

## Plugin `hyprlock`

### Settings

| Setting | Default | |
|---|---|---|
| `command` | `["hyprlock"]` | The locker to run. Any locker that stays running while locked and exits on unlock works |

### Behaviour

The plugin starts the locker itself (as `wallpaper_cmd` does, not as a stream, which
would be restarted on exit) and keeps a task waiting for it to exit.

| Trigger | Does |
|---|---|
| `start()` | If a locker is already running (`pidof hyprlock`), adopt it as locked; write `status` |
| `lock` | If not locked: start the locker, write `status` with `locked: true` |
| Locker exits | The waiting task posts a message to the inbox; write `status` with `locked: false` |

If the locker exits with an error (it crashed), `status` still says unlocked, because
the session is in fact unlocked, and a `core` `error` event names the exit code. Hyprland
itself keeps the screen covered when hyprlock crashes, until a new locker is started.

## Open

1. **hyprlock is not installed** on this machine yet.
2. **hyprlock's colours.** Its config could be generated from `std/theme/colors`; that is
   one of the theme appliers in [outstanding.md](outstanding.md).
