# notifications

Infrastructure: [design.md](design.md). This document has two parts: the
`notifications` interface, and `dunst`, the plugin shipped with dome-of-the-rock.

## Interface `notifications`, version 1, singleton

Notifications that applications send to the desktop: the recent ones, how many are
showing, do-not-disturb, and closing them. Drawing the popups is the notification
server's job, not this interface's.

### Files

| Path | Content |
|---|---|
| `cache/notifications/status` | Counts and do-not-disturb |
| `cache/notifications/recent` | JSON array, newest first, of the last `keep` notifications |

`status`:

```json
{"showing": 2, "waiting": 0, "history": 14, "paused": false}
```

`showing` are on screen, `waiting` are held back (while paused), `history` are closed
ones the server can bring back.

`recent` entry:

```json
{"time": "2026-12-12T09:30:00Z", "app": "Signal", "summary": "Alex", "body": "Lunch?",
 "urgency": "normal", "icon": "signal-desktop"}
```

`urgency` is `low`, `normal` or `critical`.

### Std link

| Link | Points at | Condition |
|---|---|---|
| `std/notifications` | `cache/notifications/status` | Always |

### Commands

| Command | Arguments | Effect |
|---|---|---|
| `close` | none | Closes the newest notification on screen |
| `close-all` | none | Closes every notification on screen |
| `restore` | none | Brings the last closed notification back on screen |
| `pause` | `state: "on" \| "off" \| "toggle"` | Do-not-disturb. While on, notifications are held back (`waiting`) and shown when it goes off |
| `clear` | none | Empties the server's history and `recent` |

### Events

| Event | Data | When |
|---|---|---|
| `received` | The `recent` entry | An application sent a notification |
| `changed` | `path` | A file was written with different content |

### Listens, timers, watches

None.

## Plugin `dunst`

Wraps dunst, which stays the notification server.

### Settings

| Setting | Default | |
|---|---|---|
| `keep` | 50 | Length of `recent` |

### Streams

| Stream | Program |
|---|---|
| `bus` | `dbus-monitor --session "type='method_call',interface='org.freedesktop.Notifications',member='Notify'"` |

`dbus-monitor` prints each call over several lines: a header, then the arguments in
order (app name, replaces id, icon, summary, body, actions, hints, timeout). The plugin
collects lines from one header to the next, and takes `urgency` from the hints.

### Timers

| Timer | Default | Purpose |
|---|---|---|
| `count` | every 5 s | dunst has no stream for notifications closing; counts are re-read |

### Behaviour

**count**: `dunstctl count displayed`, `count waiting`, `count history`,
`dunstctl is-paused`. Write `status`.

| Trigger | Does |
|---|---|
| `start()`, `count` timer | **count** |
| A complete `Notify` call on `bus` | Prepend to `recent`, trim to `keep`, write; emit `received`; **count** |
| `close`, `close-all`, `restore` | `dunstctl close`, `close-all`, `history-pop`; **count** |
| `pause` | `dunstctl set-paused true|false|toggle`; **count** |
| `clear` | `dunstctl history-clear`; empty `recent`; **count** |

`recent` is kept by the plugin, from what it saw on the bus. Notifications sent while
the daemon was not running are not in it.

## Open

1. **Parsing `dbus-monitor` output** is fragile in the same way as `bluetoothctl`
   ([bluetooth](design-bluetooth.md)). A D-Bus library would let the plugin subscribe
   properly; the same dependency would serve both.
2. **Notification actions** ("Reply", "Open") are not exposed.
