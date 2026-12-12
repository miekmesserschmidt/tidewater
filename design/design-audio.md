# audio

Infrastructure: [design.md](design.md). This document has two parts: the `audio`
interface, and `pulse_audio`, the plugin shipped with dome-of-the-rock.

## Interface `audio`, version 1, singleton

Output and input devices: which is the default, and the volume and mute of each.
Per-application volume and card profiles are not in this version.

### Files

| Path | Content |
|---|---|
| `cache/audio/outputs/{device}` | One per output device (sink) |
| `cache/audio/inputs/{device}` | One per input device (source) |

`{device}` is the backend's stable device name, for example
`alsa_output.pci-0000_00_1f.3.analog-stereo`. It stays the same across reboots, unlike
numeric ids.

```json
{"device": "alsa_output.pci-0000_00_1f.3.analog-stereo", "description": "Built-in Audio Analog Stereo",
 "volume": 45, "muted": false, "default": true}
```

| Key | Type | |
|---|---|---|
| `description` | string | Human-readable name |
| `volume` | int, percent, 0 to `max_volume` | The average over channels |
| `muted` | bool | |
| `default` | bool | Exactly one output and one input is the default, when any exist |

Monitor sources (the capture side of an output) are not listed as inputs.

Files of devices that disappear are removed.

### Std links

| Link | Points at | Condition |
|---|---|---|
| `std/audio/output` | `cache/audio/outputs/{device}` | The default output. Re-pointed whenever the default changes, whoever changed it. Absent when there is no output |
| `std/audio/input` | `cache/audio/inputs/{device}` | The default input, likewise |

A volume slider in a bar reads `std/audio/output` and needs nothing else.

### Commands

| Command | Arguments | Effect |
|---|---|---|
| `default` | `kind: "output" \| "input"`, `device: str` | Makes the device the default. Streams playing on the old default move to it |
| `volume` | `target: str`, `value: int`, `relative: bool` (default false) | Sets the volume in percent, or changes it by `value` (may be negative). Clamped to 0 .. `max_volume` |
| `mute` | `target: str`, `state: "on" \| "off" \| "toggle"` | |
| `update` | none | Re-reads all state |

`target` is `output` (the default output), `input` (the default input), or a device
name. So a volume key sends `volume target=output value=5 relative=true`.

### Events

| Event | Data | When |
|---|---|---|
| `changed` | `path` | A file was written with different content, or a std link was re-pointed |
| `removed` | `path` | A device disappeared and its file was removed |

### Listens, timers, watches

None.

## Plugin `pulse_audio`

Wraps PipeWire (through its PulseAudio server, `pipewire-pulse`) or PulseAudio itself,
with `pactl`. `pactl` speaks JSON and has a change stream, which `wpctl` lacks.

### Settings

| Setting | Default | |
|---|---|---|
| `max_volume` | 100 | Highest volume `volume` will set. Up to 150 allows amplification |

### Streams

| Stream | Program |
|---|---|
| `pa` | `pactl subscribe` |

### Behaviour

**sync**: `pactl -f json list sinks`, `pactl -f json list sources` (dropping those with
a `monitor_of_sink`), `pactl get-default-sink`, `pactl get-default-source`. Write and
remove files, point both std links, emit for what changed.

| Trigger | Does |
|---|---|
| `start()`, `update` | **sync** |
| `pa` line about a sink, source or server | **sync**. Lines about clients, sink inputs and cards are ignored |
| `default` | `pactl set-default-sink|set-default-source {device}`, **sync** |
| `volume` | Compute the new percent from the file, clamp, `pactl set-sink-volume|set-source-volume {device} {n}%`, **sync** |
| `mute` | `pactl set-sink-mute|set-source-mute {device} 1|0|toggle`, **sync** |

A volume key held down produces a burst of `pa` lines; each **sync** writes the files,
and only real changes emit.

## Open

None.
