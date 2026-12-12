# bluetooth

Infrastructure: [design.md](design.md). This document has two parts: the `bluetooth`
interface, and `bluez`, the plugin shipped with dome-of-the-rock.

## Interface `bluetooth`, version 1, singleton

The adapter, the devices it sees or knows, pairing (including PIN and passkey
confirmation) and connecting.

### Files

| Path | Content |
|---|---|
| `cache/bluetooth/adapter` | The default adapter |
| `cache/bluetooth/devices/{mac}` | One per device seen or paired. `{mac}` is upper case with colons: `AA:BB:CC:DD:EE:FF` |

`adapter`:

```json
{"address": "00:1A:7D:DA:71:13", "name": "laptop", "powered": true,
 "discoverable": false, "scanning": false}
```

`devices/{mac}`:

```json
{"address": "AA:BB:CC:DD:EE:FF", "name": "WH-1000XM4", "kind": "audio-headset",
 "paired": true, "trusted": true, "connected": true, "battery": 80, "rssi": null}
```

| Key | Type | |
|---|---|---|
| `kind` | string or `null` | BlueZ's icon name (`audio-headset`, `input-mouse`, `phone`, ...), for choosing an icon |
| `battery` | 0 to 100 or `null` | Only for devices that report it |
| `rssi` | int (dBm) or `null` | Only while scanning |

A device that is neither paired nor seen in a scan any more is removed.

### Std link

| Link | Points at | Condition |
|---|---|---|
| `std/bluetooth` | `cache/bluetooth/adapter` | Always |

### Commands

| Command | Arguments | Effect |
|---|---|---|
| `power` | `on: bool` | Switches the adapter on or off |
| `scan` | `on: bool` | Starts or stops discovery. A scan stops by itself after `scan_seconds` |
| `discoverable` | `on: bool` | Whether other devices can find this one |
| `pair` | `mac: str` | **Starts** pairing and returns. The result is a `changed` on the device (`paired: true`) or a `pair-failed` event |
| `confirm` | `mac: str`, `accept: bool`, `code: SecretStr` (optional) | Answers a `pair-request`. `code` is the PIN or passkey when the request asked for one |
| `connect` | `mac: str` | Connects a paired device |
| `disconnect` | `mac: str` | Disconnects |
| `trust` | `mac: str`, `on: bool` | A trusted device may connect on its own |
| `forget` | `mac: str` | Unpairs and removes the device |

**Why `pair` does not wait for the result.** Commands normally return when they are
done (design.md section 5.1). Pairing can need a `confirm` from the user halfway, and a
plugin handles one message at a time: a `pair` that waited would hold up the very
`confirm` it waits for. So `pair` returns once pairing has started.

### Events

| Event | Data | When |
|---|---|---|
| `changed` | `path` | A file was written with different content |
| `removed` | `path` | A device was forgotten or vanished, and its file was removed |
| `pair-request` | `mac`, `name`, `kind`, `passkey` | Pairing needs the user. `kind` is `confirm` (does `passkey` match the one on the device? answer `accept`), `enter-pin` or `enter-passkey` (type the code shown on the device into `code`; `passkey` is `null`), or `authorize` (allow this device to connect? answer `accept`) |
| `pair-failed` | `mac`, `reason` | Pairing failed, was rejected, or a `pair-request` went unanswered for 30 seconds |

A `pair-request` is for a UI: a notification daemon or a bar shows the question and
sends `confirm`. A request can also come from a device that started pairing itself.
Only one request is open at a time; `confirm` for any other `mac` fails.

### Listens, timers, watches

None.

## Plugin `bluez`

Wraps BlueZ through `bluetoothctl`.

### Settings

| Setting | Default | |
|---|---|---|
| `scan_seconds` | 30 | Discovery stops by itself after this |

### Streams

| Stream | Program |
|---|---|
| `ctl` | `bluetoothctl`, interactive. At start the plugin sends `agent KeyboardDisplay` and `default-agent` |

The one interactive `bluetoothctl` is both the event source (it prints `[CHG] Device
... Connected: yes`, `[NEW] Device ...`, `[DEL] Device ...`) and the pairing agent (it
prints `[agent] Confirm passkey 123456 (yes/no):`, `[agent] Enter PIN code:`, and reads
the answer from stdin).

### Behaviour

| Trigger | Does |
|---|---|
| `start()` | **sync** |
| `ctl` line `[NEW]`, `[CHG]`, `[DEL]` | Re-read that device (`bluetoothctl info {mac}`) or the adapter (`bluetoothctl show`); write or remove its file |
| `ctl` line `[agent] ...` | Remember the open request, emit `pair-request`, start a 30-second timer that answers `no` |
| `ctl` line `Failed to pair` | Emit `pair-failed` |
| `confirm` | `ctx.send("ctl", "yes" / "no" / code)`; close the request |
| `pair` | `ctx.send("ctl", "pair {mac}")` and return |
| `power`, `scan`, `discoverable`, `connect`, `disconnect`, `trust` | `bluetoothctl power on|off`, `--timeout {scan_seconds} scan on`, ... as a separate `ctx.run`, then re-read |
| `forget` | `bluetoothctl remove {mac}` |

**sync** reads `bluetoothctl show` and `bluetoothctl devices`, then `info` for each,
and writes all files. `battery` comes from the `Battery Percentage` line of `info`.

The 30-second timer is an `asyncio` task inside the plugin that posts a `confirm`
command to itself, so it goes through the inbox like everything else.

## Open

1. **Parsing `bluetoothctl` output is fragile.** Its text is meant for people and has
   changed between BlueZ versions. A plugin talking to BlueZ over D-Bus would be
   robust, at the cost of a D-Bus library as a dependency. It would implement this same
   interface, so it can replace `bluez` later without consumers noticing.
