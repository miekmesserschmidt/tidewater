# wifi

Infrastructure: [design.md](design.md). This document has two parts: the `wifi`
interface, and `nm_wifi`, the plugin shipped with dome-of-the-rock.

## Interface `wifi`, version 1, singleton

The wifi radio, the networks in range, the networks the machine knows, and connecting
to them. Addresses and online state of the wifi link are in [network](design-network.md).

### Credentials

dome-of-the-rock never stores, returns or shows a wifi password.

- A password is given once, to `connect`, as a `SecretStr` argument (design.md
  section 5.6). The plugin hands it straight to the backend through stdin.
- The backend stores it in its own place: NetworkManager in its root-only connection
  files, iwd in `/var/lib/iwd`. A known network reconnects without the password.
- No file, event, log line or error message contains it. `known` files say only that a
  network is known.
- From the CLI, `password=-` reads it from the terminal without echo, so it is not in
  the shell history.
- `forget` removes the network and its password from the backend.

That is backend-agnostic: every wifi backend already has a secret store, and adding a
second one would only create a second copy to leak.

Enterprise networks (802.1X, with a username and certificates) are not supported by
`connect`; configure them with the backend's own tool. They then appear as known
networks and `connect` without a password works.

### Files

| Path | Content |
|---|---|
| `cache/wifi/status` | Radio and current connection |
| `cache/wifi/networks/{ssid}` | One per network in range |
| `cache/wifi/known/{ssid}` | One per network the backend has stored |

`{ssid}` is the SSID percent-encoded, so any SSID is a valid file name (`/` becomes
`%2F`). The real SSID is inside the file.

`status`:

```json
{"enabled": true, "ssid": "home", "signal": 72, "scanning": false}
```

`ssid` and `signal` are `null` when not connected. `signal` is 0 to 100.

`networks/{ssid}`:

```json
{"ssid": "home", "signal": 72, "security": "wpa2", "known": true, "connected": true}
```

`security` is `"open"`, `"wep"`, `"wpa"`, `"wpa2"`, `"wpa3"` or `"enterprise"`. When
several access points share an SSID, the strongest one is shown.

`known/{ssid}`:

```json
{"ssid": "home", "security": "wpa2", "autoconnect": true}
```

Files of networks that go out of range, or are forgotten, are removed.

### Std link

| Link | Points at | Condition |
|---|---|---|
| `std/wifi` | `cache/wifi/status` | Always |

### Commands

| Command | Arguments | Effect |
|---|---|---|
| `enable` | `on: bool` | Switches the radio on or off |
| `scan` | none | Scans now; returns when the scan is done and `networks/` is written |
| `connect` | `ssid: str`, `password: SecretStr` (optional), `hidden: bool` (default false) | Connects. Without a password: to a known or open network. Fails if the password is wrong or missing; nothing is stored then |
| `disconnect` | none | Disconnects; autoconnect stays as it is, so it may reconnect later |
| `forget` | `ssid: str` | Removes the known network and its password |
| `autoconnect` | `ssid: str`, `on: bool` | Whether the backend joins this known network on its own |

### Events

| Event | Data | When |
|---|---|---|
| `changed` | `path` | A file was written with different content |
| `removed` | `path` | A network went out of range or was forgotten, and its file was removed |

### Listens, timers, watches

None. Backends scan on their own while disconnected; `scan` is for a fresh list.

## Plugin `nm_wifi`

Wraps NetworkManager through `nmcli`.

### Settings

None.

### Streams

| Stream | Program |
|---|---|
| `nm` | `nmcli monitor` |

### Behaviour

One routine, **sync**: read the radio state (`nmcli radio wifi`), the list in range
(`nmcli -t -f SSID,SIGNAL,SECURITY,IN-USE device wifi list --rescan no`), and the known
wifi connections (`nmcli -t -f NAME,TYPE,AUTOCONNECT connection`); write and remove
files as for [network](design-network.md).

| Trigger | Does |
|---|---|
| `start()`, `nm` line | **sync** |
| `enable` | `nmcli radio wifi on|off`, **sync** |
| `scan` | `nmcli device wifi rescan`, wait for it, **sync** |
| `connect` | See below |
| `disconnect` | `nmcli device disconnect {wifi device}`, **sync** |
| `forget` | `nmcli connection delete id {ssid}`, **sync** |
| `autoconnect` | `nmcli connection modify id {ssid} connection.autoconnect yes|no`, **sync** |

`connect`:

- Known network, no password: `nmcli connection up id {ssid}`.
- Otherwise: create the connection without a secret
  (`nmcli connection add type wifi con-name {ssid} ssid {ssid} [802-11-wireless.hidden yes]`,
  plus `wifi-sec.key-mgmt wpa-psk` for a secured network), then
  `nmcli connection up id {ssid} passwd-file /dev/stdin` with
  `802-11-wireless-security.psk:{password}` written to its stdin. The password never
  appears in `argv`; NetworkManager stores it once the connection succeeds. If it
  fails, the connection is deleted so no wrong password is kept.

## Open

1. **Does NetworkManager keep a password given through `passwd-file`?** I have not
   tested it here (nmcli 1.58.1). If it only uses it for that one activation, the plugin
   must store it afterwards without `argv`, for example by writing a keyfile through
   `nmcli connection load`. To be confirmed when the plugin is built; the interface does
   not change either way.
