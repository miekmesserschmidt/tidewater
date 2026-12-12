# dome-of-the-rock: infrastructure design

Status: draft, 2026-12-12. Sources: [brainstorm.md](brainstorm.md),
[std_plugin_interfaces.md](std_plugin_interfaces.md).

The plugins are designed in their own documents:
[location](design-location.md), [weather](design-weather.md),
[wallpaper](design-wallpaper.md),
[wallpaper-theme-setter](design-wallpaper-theme-setter.md),
[wallpaper-theme-computer](design-wallpaper-theme-computer.md),
[theme](design-theme.md),
[network](design-network.md), [wifi](design-wifi.md),
[bluetooth](design-bluetooth.md), [display](design-display.md),
[audio](design-audio.md), [power](design-power.md), [session](design-session.md),
[idle](design-idle.md), [lock](design-lock.md), [brightness](design-brightness.md),
[notifications](design-notifications.md), [keyboard](design-keyboard.md),
[mouse](design-mouse.md), [touchpad](design-touchpad.md), [media](design-media.md),
[timezone](design-timezone.md).

Interfaces a desktop still needs are listed in [outstanding.md](outstanding.md).

## 1. The whole thing in one paragraph

One Python daemon. It loads the plugins named in the config and runs each as one asyncio
task. A plugin writes JSON files under `{root}/cache/`, points symlinks in `{root}/std/`
at them, emits events, and receives commands, events, timer ticks and watch ticks. Each plugin
implements exactly one **interface**: a declarative spec of everything it may do. The
core provides two buses, timers, file watches and a small API, and refuses anything the spec does not
declare. Consumers read files in `std/` and follow the event bus.

The core knows nothing about weather, wallpapers or locations.

## 2. The tree

```
{root}/
  cache/...        JSON files, written by plugins
  std/...          symlinks, the stable paths consumers read
  bus/commands     unix socket: send commands
  bus/events       unix socket: receive events
```

`{root}` is `--root`, else `$DOMEOFTHEROCK_ROOT`, else `root` in the config, else
`$XDG_STATE_HOME/domeoftherock` (`~/.local/state/domeoftherock`).

Rules for files:

- Every file under `cache/` is one JSON document. Lists are JSON arrays.
- A file is written to a temp file next to it and renamed, so readers never see half a
  file. Links are replaced the same way.
- Links into `cache/` are relative, so the root can be moved.
- A file's age is its mtime. Files carry no "updated" field.
- The core never deletes anything under `cache/`. It is a cache; `rm -r` is safe while
  the daemon is stopped.

## 3. Interfaces

An interface is a contract with a name and a version. It is one Python object, built
from pydantic models, so it can be printed, compared and validated against.

```python
WEATHER = Interface(
    name="weather",
    version=1,
    singleton=True,
    commands=[
        Command("update", UpdateArgs, "Fetch a cell; std/location when no lat/lon given"),
    ],
    events=[
        Event("updated", Updated, "After all files of a cell were rewritten"),
    ],
    listens=[
        Listen("location", 1, "changed"),
    ],
    cache=[
        Cache("cache/weather/{lat}/{lon}/current/{quantity}", Record, "Latest observation"),
        Cache("cache/weather/{lat}/{lon}/forecast/{quantity}", list[Record], "Hourly, next 7 days"),
        Cache("cache/weather/{lat}/{lon}/history/{quantity}", list[Record], "Hourly, past 7 days"),
    ],
    std=[
        Std("std/weather", "cache/weather/{lat}/{lon}", "The cell of std/location"),
    ],
    timers=[
        Timer("refresh", every=900),
    ],
)
```

| Part | Declares |
|---|---|
| `name`, `version` | Identity. `version` is a whole number, raised on any change a plugin or consumer must adapt to |
| `singleton` | `True`: at most one plugin implementing this interface may run in a daemon |
| `commands` | Name, a pydantic model of the arguments, description |
| `events` | Events the plugin emits: name, a pydantic model of the data, when it is emitted |
| `listens` | Events the plugin reacts to: the emitting interface, its version, the event name |
| `cache` | Path templates under `cache/`, the model of the file's content, description |
| `std` | Link paths under `std/`, what each points at, and under what condition |
| `timers` | Name and either `every=<seconds>` or `at="HH:MM"` (local time, daily) |
| `watches` | Name and a path under `{root}` to watch (section 5.4) |

In a path template, `{x}` matches exactly one path segment.

The standard interfaces live in `domeoftherock.interfaces`. A plugin package may define
its own `Interface` object the same way; there is no registration step.

## 4. Plugins

A plugin is a class that names the interface it implements and has exactly one handler
for each thing that interface declares.

```python
class OpenMeteo(Plugin):
    interface = WEATHER

    class Settings(BaseModel):
        url: str = Field("https://api.open-meteo.com/v1/forecast", description="Forecast endpoint")

    async def start(self) -> None: ...                         # optional
    async def stop(self) -> None: ...                          # optional

    async def cmd_update(self, args: UpdateArgs) -> None: ...  # one per command
    async def on_location_changed(self, data: Changed) -> None: ...  # one per listen
    async def timer_refresh(self) -> None: ...                 # one per timer
    # async def watch_{name}(self) -> None: ...                # one per watch
    # async def stream_{name}(self, line: str) -> None: ...    # one per stream

    streams = [Stream("nm", ["nmcli", "monitor"])]            # optional, section 5.5
```

Handler names are `cmd_{command}`, `on_{interface}_{event}`, `timer_{name}` and `watch_{name}`, with `-`
written as `_`. Arguments arrive already validated, as model instances.

A plugin reaches the world only through `self.ctx`:

| Call | Does | Refused when |
|---|---|---|
| `ctx.settings` | The plugin's `Settings`, filled from the config | |
| `ctx.write(path, data)` | Writes a JSON file. Returns `True` if the content changed | `path` matches no `cache` template, or `data` fails its model |
| `ctx.link(path, target)` | Points a symlink at `target` | `path` is not a declared `std` path |
| `ctx.read(path)` | Reads any JSON file under `{root}`; `None` if missing | |
| `ctx.emit(event, data)` | Puts an event on the event bus | `event` is not declared, or `data` fails its model |
| `ctx.command(to, command, args)` | Puts a command on the command bus | The target is not running or does not declare the command (section 5.1) |
| `ctx.run(*argv, input=None)` | Runs a program without blocking; writes `input` to its stdin; returns its stdout, raises on non-zero exit | |
| `ctx.send(stream, line)` | Writes a line to the stdin of one of the plugin's streams (section 5.5) | The stream is not declared or not running |
| `ctx.restart(stream)` | Stops and restarts one of the plugin's streams at once, for a program that must re-read its config | The stream is not declared |
| `ctx.log` | A logger named after the plugin | |

A refused call raises `ContractError` inside the handler.

**Exactness.** "A plugin must implement the stated interface exactly" is enforced at two
moments:

1. At load: the class must have a handler for every declared command, listen, timer,
   watch and stream, and no `cmd_*`, `on_*`, `timer_*`, `watch_*` or `stream_*` method
   that is not declared. Otherwise the daemon does not start.
2. At run time: `ctx` refuses undeclared paths, links and events, and invalid data.

What cannot be checked mechanically (that an event is emitted *when* the spec says) is
the plugin author's job.

**Not blocking each other.** Each plugin has its own inbox and its own task, and handles
one message at a time, so a plugin needs no locks and a slow plugin delays only itself.
Three rules keep it that way:

- External programs are run with `ctx.run`; other blocking work goes through
  `asyncio.to_thread`.
- A handler may `await ctx.command(...)`, which returns when the target's handler has
  finished. Only the waiting plugin is held up. A cycle of plugins waiting on each other
  is broken by the timeout below.
- A handler that runs longer than 60 seconds is cancelled.

**Failure.** An exception in a handler (including `ContractError` and the timeout) is
logged and emitted as a `core` `error` event. The plugin stays loaded and handles its
next message. There is no restart logic.

**Starting.** No events are replayed. In `start()` a plugin brings its own files and
links up to date and reads the `std/` files it depends on, then follows events. It
emits an event at start only if something actually changed.

## 5. The buses

Both carry JSON lines: one JSON object per line.

### 5.1 Command bus: `{root}/bus/commands`

A client writes a command line and reads one reply line. A connection may send several.

```json
{"to": "weather", "command": "update", "args": {"lat": 52.37, "lon": 4.89}}
```

`to` is an interface name, which reaches every running plugin implementing it, or
`interface/plugin`, which reaches that one plugin. For a singleton the two are the same.

The core validates the command against the interface (known target, declared command,
arguments pass the model) and puts it in the inbox of each receiving plugin. When every
receiving handler has finished, it replies:

```json
{"ok": true, "delivered": ["openmeteo"]}
{"ok": false, "error": "weather has no command 'refresh'"}
{"ok": false, "error": "openmeteo: curl exited with 6"}
```

`ok` means *done*: the command was valid and every handler finished without raising.
Commands return no data: the result is a file and an event, like everything else. A
handler that fails also produces a `core` `error` event.

`ctx.command` goes through the same validation and delivery, without the socket. It
returns when the reply would be sent, and raises `CommandError` instead of replying
`ok: false`.

### 5.2 Event bus: `{root}/bus/events`

Clients only read. Every event goes to every connected client, and into the inbox of
every plugin whose interface lists it under `listens`.

```json
{"time": "2026-12-12T09:30:00Z", "interface": "location", "plugin": "geoip", "event": "changed", "data": {"source": "ip", "lat": 52.37, "lon": 4.89, "timezone": "Europe/Amsterdam"}}
```

The core itself emits one event, as interface `core`:

| Event | Data | When |
|---|---|---|
| `error` | `plugin`, `message` | A handler raised, was refused by `ctx`, or timed out |

### 5.3 Timers

For each declared timer the core puts a tick in the plugin's inbox: every `every`
seconds counted from startup, or daily at `at`. Ticks go only to the owning plugin and
do not appear on the event bus; what the plugin does in response does. A tick is skipped
if the previous tick of the same timer is still waiting in the inbox.

An interval can be overridden per plugin in the config (section 6).

### 5.4 Watches

For each declared watch the core puts a tick in the plugin's inbox whenever the path,
or any symlink on the way from the path to the file it finally resolves to, is created,
removed, re-pointed or rewritten. Re-pointing a link the path goes through, such as
`std/themes/wallpaper/colors` for a watch on `std/theme/colors`, counts. Hand edits
(`ln -sf`) count too.

The core uses inotify on the directory of every link in the chain and re-resolves the
chain after each tick, so a re-pointed link starts being followed at once. Like timer
ticks, watch ticks are private to the plugin and coalesced: one waiting tick per watch.
A tick says only *something changed*; the plugin looks at the files itself.

### 5.5 Streams

System services change state on their own: a monitor is unplugged, a Bluetooth device
disconnects. Most have a program that prints a line when that happens (`nmcli monitor`,
`pactl subscribe`). A **stream** is such a program.

Streams are declared on the plugin, not the interface, because the program depends on
the backend. The core starts each stream with the plugin, and puts every line it prints
into the plugin's inbox as a call to `stream_{name}(line)`, in order and not coalesced.
`ctx.send` writes to the stream's stdin, for interactive programs such as
`bluetoothctl`. A stream that exits is restarted after 5 seconds, with a `core` `error`
event. Lines are private to the plugin and never appear on the event bus.

A stream line handler should be quick: typically it notes what changed and re-reads the
state with `ctx.run`.

### 5.6 Secrets

A command argument typed `SecretStr` (pydantic) is a secret. The core never logs it,
never puts it in an `error` event, and shows it as `**********` in `interface NAME`
output. A plugin passes secrets to programs through `ctx.run(..., input=...)`, never in
`argv`, where every user could read them in the process list. dome-of-the-rock stores no
secret on disk; that is the backend's job.

## 6. Config

`$XDG_CONFIG_HOME/domeoftherock/config.toml`, or `--config`.

```toml
# Where the tree lives. Optional.
root = "~/.local/state/domeoftherock"

# The plugins to run, by name.
plugins = [
    "geoip", "openmeteo",
    "wallpaper_cmd", "wallpaper_theme", "matugen_dark", "matugen_light", "theme_link",
    "nm_network", "nm_wifi", "bluez", "hyprland_display", "pulse_audio",
    "upower", "logind", "hypridle", "hyprlock", "brightnessctl", "dunst",
    "hyprland_keyboard", "hyprland_mouse", "hyprland_touchpad", "playerctl", "zoneinfo",
]

# One optional table per plugin: its settings.
[openmeteo]
url = "https://api.open-meteo.com/v1/forecast"
timers.refresh = 600        # override the interface's interval, in seconds
```

**Discovery.** `domeoftherock_plugins` is a namespace package (no `__init__.py`), so any
installed distribution can add modules to it. A plugin's name is its module name, and
the module exposes the class as `PLUGIN`. `plugins = ["openmeteo"]` therefore imports
`domeoftherock_plugins.openmeteo`.

**Checked at startup.** The daemon refuses to start, naming the problem, when:

- a listed plugin is not installed, or fails the exactness check;
- two listed plugins implement the same singleton interface;
- a plugin listens to an interface that no listed plugin implements at that version;
- a table names a plugin that is not installed, or a setting is unknown or has the wrong
  type.

**Documented.** Every setting is a pydantic field with a description. `domeoftherock
config` prints a complete `config.toml` for all installed plugins, with every setting at
its default and its description as a comment. That output is the config documentation;
there is no hand-written copy to go stale.

## 7. CLI

Typer. Only `send` and `events` need a running daemon.

```
domeoftherock daemon                       run the daemon
domeoftherock send TO COMMAND [KEY=VALUE]  send a command, print the reply
domeoftherock events                       print the event bus
domeoftherock plugins                      installed plugins and the interface each implements
domeoftherock interfaces                   installed interfaces: name, version, singleton, plugins
domeoftherock interface NAME               the full spec of one interface, as JSON
domeoftherock config                       a documented default config.toml
```

`send` is generic: `domeoftherock send location set lat=52.37 lon=4.89`. A value is
parsed as JSON when possible, otherwise taken as a string. A value of `-` is read from
stdin, without echo when stdin is a terminal, so a password never lands in shell
history: `domeoftherock send wifi connect ssid=home password=-`. There are no per-plugin
subcommands.

`plugins`, `interfaces` and `interface` are how interfaces are probed. They work from
the installed packages alone. `interface NAME` prints the commands, events, listens,
cache paths, std links and timers, with the JSON Schema of every model.

## 8. Daemon lifecycle

Start:

1. Read the config; import the listed plugins; run the checks of section 6.
2. Create `{root}`, open both sockets.
3. Create every plugin with its `ctx` and inbox. Events and commands are now delivered.
4. Start every plugin's task. It calls `start()`, then handles its inbox forever.
5. Start the timers, watches and streams.

Stop (SIGINT, SIGTERM): stop the timers, watches and streams, call every `stop()`, cancel the tasks, remove
the sockets.

## 9. Code layout

```
domeoftherock/
  cli.py          typer app
  daemon.py       lifecycle, plugin tasks, timers, watches
  bus.py          the two sockets, routing
  interface.py    Interface, Command, Event, Listen, Cache, Std, Timer, Watch, Stream
  plugin.py       Plugin base class, ctx, exactness check
  config.py       loading, checking, `config` output
  interfaces/     the standard interfaces, one module each
domeoftherock_plugins/
  geoip.py  openmeteo.py  wallpaper_cmd.py  wallpaper_theme.py  theme_link.py
  nm_network.py  nm_wifi.py  bluez.py  hyprland_display.py  pulse_audio.py
  upower.py  logind.py  hypridle.py  hyprlock.py  brightnessctl.py  dunst.py
  hyprland_keyboard.py  hyprland_mouse.py  hyprland_touchpad.py  playerctl.py  zoneinfo.py
  matugen_dark.py  matugen_light.py  _matugen.py (shared base)
```

Dependencies: `pydantic`, `typer`, `watchfiles` (inotify). Nothing else; plugins fetch URLs with `curl` through
`ctx.run`.

## 10. Deliberately left out

- **Per-interface frontends.** The old design put a layer between interface and plugin.
  Here the plugin does the work and `ctx` polices it.
- **Std fallback and mirroring in the core.** Each plugin keeps its own links valid.
- **Command results.** A command succeeds or fails; data comes back as files.
- **Plugin restart and backoff.** A failed handler is reported; the plugin carries on.
- **Event replay.** Read the file, then follow the events.
- **Cache eviction.**

## 11. Decisions made without you

You answered the structural questions. These I chose myself; say so if any is wrong.

1. The root defaults to `$XDG_STATE_HOME`, not `$XDG_CACHE_HOME`: `std/` holds choices
   (which wallpaper, which location source) that a cache cleaner must not wipe.
2. Commands return no data, only done/failed (section 5.1).
3. Timer ticks are private to the plugin and not on the event bus (section 5.3).
4. A plugin that listens to an interface nobody provides stops the daemon from starting,
   rather than warning.
5. Handler names are derived from the spec (`cmd_update`), not registered with
   decorators, so the exactness check is a comparison of two sets of names.
6. Plugin names are Python module names (`wallpaper_cmd`); interface names keep the
   hyphens of your document (`wallpaper-theme-setter`).
7. HTTP goes through `curl` rather than a Python HTTP library.
8. The interface spec is not also written into the tree as a file; it is probed with
   the CLI.
