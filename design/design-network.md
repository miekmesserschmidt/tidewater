# network

Infrastructure: [design.md](design.md). This document has two parts: the `network`
interface, and `nm_network`, the plugin shipped with dome-of-the-rock.

## Interface `network`, version 1, singleton

Connectivity as a whole: whether the machine is online, which link carries the traffic,
the state of every link, and VPNs. Wifi radio, scanning and wifi credentials belong to
[wifi](design-wifi.md); a wifi device still shows up here as a link.

### Files

| Path | Content |
|---|---|
| `cache/network/status` | The overall state |
| `cache/network/links/{link}` | One per network device, by its kernel name (`enp3s0`, `wlan0`) |
| `cache/network/vpns/{vpn}` | One per configured VPN, by its name in the backend |

`status`:

```json
{"online": "full", "primary": "wlan0", "metered": false, "vpns": ["work"]}
```

| Key | Type | |
|---|---|---|
| `online` | `"full"`, `"limited"` (local network, no internet), `"portal"` (captive portal), `"none"` | |
| `primary` | link name or `null` | The link holding the default route |
| `metered` | bool | The primary link is metered (phone hotspot) |
| `vpns` | list of names | VPNs that are up |

`links/{link}`:

```json
{"link": "wlan0", "type": "wifi", "state": "up", "ipv4": ["192.168.1.23/24"],
 "ipv6": ["fe80::1c2b/64"], "gateway": "192.168.1.1", "dns": ["192.168.1.1"]}
```

| Key | Type |
|---|---|
| `type` | `"ethernet"`, `"wifi"`, `"vpn"`, `"other"` |
| `state` | `"up"`, `"connecting"`, `"down"`, `"unavailable"` (no cable, radio off) |
| `ipv4`, `ipv6` | addresses with prefix length |
| `gateway` | address or `null` |
| `dns` | addresses |

`vpns/{vpn}`: `{"vpn": "work", "up": true}`.

Files of links and VPNs that disappear are removed.

### Std link

| Link | Points at | Condition |
|---|---|---|
| `std/network` | `cache/network/status` | Always |

### Commands

| Command | Arguments | Effect |
|---|---|---|
| `up` | `link: str` | Brings the link up with the backend's settings for it |
| `down` | `link: str` | Takes the link down; the backend does not bring it back up on its own |
| `vpn-up` | `vpn: str` | Connects the VPN |
| `vpn-down` | `vpn: str` | Disconnects the VPN |
| `update` | none | Re-reads all state |

Configuring links and VPNs (addresses, VPN credentials) is the backend's own tool's job.

### Events

| Event | Data | When |
|---|---|---|
| `changed` | `path` | A file was written with different content |
| `removed` | `path` | A link or VPN disappeared and its file was removed |

### Listens, timers, watches

None.

## Plugin `nm_network`

Wraps NetworkManager through `nmcli`.

### Settings

None.

### Streams

| Stream | Program |
|---|---|
| `nm` | `nmcli monitor` |

### Behaviour

One routine, **sync**: read everything, write every file (`ctx.write` reports which
changed; emit `changed` for those), remove files for links and VPNs that are gone (emit
`removed`).

| Source | `nmcli` |
|---|---|
| `online` | `nmcli -t networking connectivity` (`full`, `limited`, `portal`, `none`) |
| links | `nmcli -t -f DEVICE,TYPE,STATE device`, then `nmcli -t device show {link}` |
| `primary` | The device of the active connection with the default route |
| `metered` | `GENERAL.METERED` of the primary device |
| VPNs | `nmcli -t -f NAME,TYPE,ACTIVE connection`, types `vpn` and `wireguard` |

| Trigger | Does |
|---|---|
| `start()` | **sync** |
| `nm` line | **sync** |
| `up`, `down` | `nmcli device connect {link}`, `nmcli device disconnect {link}`, then **sync** |
| `vpn-up`, `vpn-down` | `nmcli connection up {vpn}`, `nmcli connection down {vpn}`, then **sync** |
| `update` | **sync** |

Running **sync** for every monitor line costs a few `nmcli` calls; NetworkManager prints
several lines per change, but the inbox serialises them and unchanged files emit
nothing.

## Open

None.
