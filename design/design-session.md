# session

Infrastructure: [design.md](design.md). This document has two parts: the `session`
interface, and `logind`, the plugin shipped with dome-of-the-rock.

## Interface `session`, version 1, singleton

Ending or pausing the session: log out, suspend, hibernate, reboot, power off. Locking
the screen is [lock](design-lock.md); inactivity is [idle](design-idle.md).

### Files

| Path | Content |
|---|---|
| `cache/session/status` | What the system allows and what is holding it back |

```json
{"user": "miek", "session": "2", "can": {"suspend": true, "hibernate": false,
 "reboot": true, "poweroff": true}, "inhibitors": [{"who": "firefox", "what": "idle",
 "why": "Playing video", "mode": "block"}]}
```

| Key | Type | |
|---|---|---|
| `can` | bool per action | Whether the system allows it now (hibernate needs swap, for example) |
| `inhibitors` | list | Programs blocking sleep, shutdown or idle. `what` is `sleep`, `shutdown`, `idle`, `handle-lid-switch`, ...; `mode` is `block` or `delay` |

### Std link

| Link | Points at | Condition |
|---|---|---|
| `std/session` | `cache/session/status` | Always |

### Commands

| Command | Arguments | Effect |
|---|---|---|
| `logout` | none | Ends the graphical session |
| `suspend` | none | Suspends to RAM |
| `hibernate` | none | Suspends to disk |
| `reboot` | none | |
| `poweroff` | none | |
| `update` | none | Re-reads the status |

Each fails if `can` says no. A `block` inhibitor makes the system refuse; the command
then fails and the inhibitor is named in the error. There is no confirmation dialog:
that is the UI's job, before it sends the command.

Locking before suspend is not done here. The [idle](design-idle.md) plugin locks before
every sleep, whoever started it (this command, the lid, the power button).

### Events

| Event | Data | When |
|---|---|---|
| `changed` | `path` | `status` was written with different content |
| `sleeping` | none | The system is about to sleep |
| `woke` | none | The system woke up |

### Listens, watches

None.

## Plugin `logind`

Wraps systemd-logind through `loginctl` and `systemctl`.

### Settings

None.

### Streams

| Stream | Program |
|---|---|
| `sleep` | `dbus-monitor --system "type='signal',interface='org.freedesktop.login1.Manager',member='PrepareForSleep'"` |

### Timers

| Timer | Default | Purpose |
|---|---|---|
| `refresh` | every 30 s | Inhibitors come and go without a signal that is cheap to follow |

### Behaviour

**sync**: `loginctl show-session $XDG_SESSION_ID` for user and session;
`busctl call org.freedesktop.login1 /org/freedesktop/login1
org.freedesktop.login1.Manager CanSuspend` (and `CanHibernate`, `CanReboot`,
`CanPowerOff`), where `yes` and `challenge` count as allowed; `systemd-inhibit --list`.
Write `status`.

| Trigger | Does |
|---|---|
| `start()`, `refresh` timer, `update` | **sync** |
| `logout` | `loginctl terminate-session $XDG_SESSION_ID` |
| `suspend`, `hibernate`, `reboot`, `poweroff` | `systemctl suspend`, `hibernate`, `reboot`, `poweroff` |
| `sleep` line with `boolean true` | Emit `sleeping` |
| `sleep` line with `boolean false` | Emit `woke`; **sync** |

`terminate-session` ends every program in the session, including the compositor, which
is the same as Hyprland's own exit but works for any compositor.

## Open

None.
