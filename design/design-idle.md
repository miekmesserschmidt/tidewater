# idle

Infrastructure: [design.md](design.md). This document has two parts: the `idle`
interface, and `hypridle`, the plugin shipped with dome-of-the-rock.

## Interface `idle`, version 1, singleton

Measures inactivity and, after configurable times, asks other interfaces to act. Idle
itself dims nothing and locks nothing: it sends commands to
[brightness](design-brightness.md), [lock](design-lock.md) and
[session](design-session.md), so each of those can be swapped on its own.

### Stages

| Stage | After inactivity | Action | On activity |
|---|---|---|---|
| `dim` | `dim` seconds | `brightness dim on=true` | `brightness dim on=false` |
| `lock` | `lock` seconds | `lock lock` | |
| `screen-off` | `screen_off` seconds | Outputs off | Outputs on |
| `suspend` | `suspend` seconds | `session suspend` | |

Each time is seconds of inactivity, or `null` to skip the stage. Defaults: dim 240,
lock 300, screen-off 330, suspend 900.

In addition, before every sleep, from whatever cause, the screen is locked
(`lock lock`), so the machine never wakes unlocked.

### Files

| Path | Content |
|---|---|
| `cache/idle/settings` | The stage times, as changed with `timeout`. Absent until the first change |
| `cache/idle/status` | `{"inhibited": false, "times": {"dim": 240, "lock": 300, "screen-off": 330, "suspend": 900}}` |

`settings` is the saved state: it is read at start and wins over the defaults.

### Std link

| Link | Points at | Condition |
|---|---|---|
| `std/idle` | `cache/idle/status` | Always |

### Commands

| Command | Arguments | Effect |
|---|---|---|
| `timeout` | `stage: "dim" \| "lock" \| "screen-off" \| "suspend"`, `seconds: int \| null` | Sets one stage's time, saves it, applies it |
| `inhibit` | `on: bool` | "Keep awake": while on, no stage runs. Not saved; a restart clears it |

Programs that inhibit idle themselves (a video player) are respected too; they are
listed by [session](design-session.md).

### Events

| Event | Data | When |
|---|---|---|
| `changed` | `path` | A file was written with different content |

### Listens, timers, watches

None.

## Plugin `hypridle`

Runs `hypridle` with a config generated from the stage times.

### Settings

None. The stage times are the interface's, in `cache/idle/settings`.

### Streams

| Stream | Program |
|---|---|
| `hypridle` | `hypridle -c $XDG_RUNTIME_DIR/domeoftherock/hypridle.conf` |

### Behaviour

**configure**: write `$XDG_RUNTIME_DIR/domeoftherock/hypridle.conf`, outside the tree
because it is not JSON, with one `listener` per stage that has a time:

```
general {
    before_sleep_cmd = domeoftherock send lock lock
    after_sleep_cmd = hyprctl dispatch dpms on
}
listener {
    timeout = 240
    on-timeout = domeoftherock send brightness dim on=true
    on-resume = domeoftherock send brightness dim on=false
}
listener {
    timeout = 330
    on-timeout = hyprctl dispatch dpms off
    on-resume = hyprctl dispatch dpms on
}
...
```

Then `ctx.restart("hypridle")`.

| Trigger | Does |
|---|---|
| `start()` | Read `settings`; **configure**; write `status` |
| `timeout` | Update the time; write `settings` and `status`; **configure** |
| `inhibit on=true` | Start `systemd-inhibit --what=idle --who=domeoftherock --why="keep awake" sleep infinity`; write `status` |
| `inhibit on=false` | Terminate it; write `status` |
| `hypridle` line | Ignored (log output) |

hypridle honours logind idle inhibitors, which is how `inhibit` and video players stop
it.

**Screen-off** uses `hyprctl dispatch dpms` directly, which ties this plugin to Hyprland.
Moving it to a `display` command (`power on|off`) would make it agnostic; it is a small
change to [display](design-display.md) if wanted.

## Open

1. **Screen-off through `display`**, as above.
