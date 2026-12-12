# media

Infrastructure: [design.md](design.md). This document has two parts: the `media`
interface, and `playerctl`, the plugin shipped with dome-of-the-rock.

## Interface `media`, version 1, singleton

Media players (music, video, browser tabs playing audio): what each is playing, and
play, pause, skip, seek.

### Files

| Path | Content |
|---|---|
| `cache/media/players/{player}` | One per running player, by its MPRIS name (`spotify`, `firefox.instance_1_23`) |

```json
{"player": "spotify", "status": "playing", "title": "Teardrop", "artist": "Massive Attack",
 "album": "Mezzanine", "art_url": "https://...", "length": 330.0, "position": 42.5,
 "position_time": "2026-12-12T09:30:00Z", "volume": 80, "shuffle": false, "loop": "none"}
```

| Key | Type | |
|---|---|---|
| `status` | `"playing"`, `"paused"`, `"stopped"` | |
| `title`, `artist`, `album`, `art_url` | string or `null` | |
| `length` | seconds or `null` | |
| `position`, `position_time` | seconds, UTC time | The position at `position_time`. While playing, the position now is `position + (now − position_time)`. The file is not rewritten every second |
| `volume` | 0 to 100 or `null` | The player's own volume, if it has one |
| `shuffle` | bool or `null` | |
| `loop` | `"none"`, `"track"`, `"playlist"` or `null` | |

Files of players that exit are removed.

### Std link

| Link | Points at | Condition |
|---|---|---|
| `std/media` | `cache/media/players/{player}` | The **active** player: the one that most recently started playing. If it exits, the most recent of the others. Absent without players |

A bar's "now playing" reads `std/media` and nothing else.

### Commands

Each takes `player: str`, default `active`.

| Command | Arguments | Effect |
|---|---|---|
| `play`, `pause`, `toggle`, `stop` | `player` | |
| `next`, `previous` | `player` | |
| `seek` | `player`, `seconds: float`, `relative: bool` (default true) | |
| `volume` | `player`, `value: int`, `relative: bool` (default false) | The player's own volume, not the system's |
| `shuffle` | `player`, `on: bool` | |
| `loop` | `player`, `mode: "none" \| "track" \| "playlist"` | |

### Events

| Event | Data | When |
|---|---|---|
| `changed` | `path` | A file was written with different content, or `std/media` moved to another player |
| `removed` | `path` | A player exited |

### Listens, timers, watches

None.

## Plugin `playerctl`

Wraps MPRIS through `playerctl`.

### Settings

None.

### Streams

| Stream | Program |
|---|---|
| `follow` | `playerctl --all-players --follow metadata --format '{{playerName}}\t{{status}}\t...'`: one tab-separated line per change of any player |

### Behaviour

| Trigger | Does |
|---|---|
| `start()` | `playerctl --list-all`; read each with `playerctl -p {player} metadata --format ...`, `position`, `volume`, `shuffle`, `loop`; write files; choose the active player |
| `follow` line | Write that player's file. If it changed to `playing`, it becomes active. Players no longer in `--list-all` are removed |
| Commands | `playerctl -p {player} {play|pause|play-pause|stop|next|previous}`, `position {s}[+-]`, `volume {v}`, `shuffle On|Off`, `loop None|Track|Playlist`; then re-read that player |

The order in which players became active is kept in memory. After a restart, the active
player is the first one playing, else the first one listed.

## Open

1. **`--follow` and exiting players.** `playerctl --follow` does not print a line when a
   player exits. The plugin re-lists players on each line; a player that exits while all
   others are quiet stays until the next line. A slow timer would fix it if it matters.
