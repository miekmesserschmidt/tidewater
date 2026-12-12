# location

Infrastructure: [design.md](design.md). This document has two parts: the `location`
interface, which any location plugin must implement exactly, and `geoip`, the plugin
shipped with dome-of-the-rock.

## Interface `location`, version 1, singleton

Keeps the location of the device from three sources and says which one is in use.

### Files

| Path | Content |
|---|---|
| `cache/location/ip` | Location derived from the public IP address |
| `cache/location/system` | Location the system is configured for |
| `cache/location/manual` | Location set by the user |

All three have the same format:

```json
{"lat": 52.37, "lon": 4.89, "timezone": "Europe/Amsterdam", "city": "Amsterdam", "country": "NL"}
```

| Key | Type | |
|---|---|---|
| `lat` | float, -90 to 90 | required |
| `lon` | float, -180 to 180 | required |
| `timezone` | IANA zone name | required |
| `city` | string or `null` | |
| `country` | ISO 3166 two-letter code or `null` | |

### Std link

| Link | Points at | Condition |
|---|---|---|
| `std/location` | `cache/location/{source}` | The source chosen with `use` or `set`. `ip` until one is chosen. If the chosen file does not exist: the first of `ip`, `system` that does |

The chosen source is not stored anywhere else: it is where the link points.

### Commands

| Command | Arguments | Effect |
|---|---|---|
| `set` | `lat: float`, `lon: float`, `timezone: str` (optional) | Writes `manual` and points `std/location` at it. Without `timezone`, the system's zone is used |
| `use` | `source: "ip" \| "system" \| "manual"` | Points `std/location` at that source. Fails (nothing changes, `core` `error`) if the file does not exist |
| `update` | none | Refreshes `ip` and `system` now |

### Events

| Event | Data | When |
|---|---|---|
| `changed` | `source`, `lat`, `lon`, `timezone` | What `std/location` resolves to has different content than before: the link was re-pointed, or the file it points at changed |

A change to a source that `std/location` does not point at produces no event.

### Listens

Nothing.

### Timers

| Timer | Default | Purpose |
|---|---|---|
| `refresh` | every 1800 s | Same as the `update` command |

## Plugin `geoip`

| Source | How |
|---|---|
| `ip` | `curl` to a geolocation service that answers for the caller's public IP |
| `system` | The zone name from the `/etc/localtime` link, and that zone's reference coordinates from `zone1970.tab`. Offline, city-level at best |
| `manual` | The arguments of `set` |

### Settings

| Setting | Default | |
|---|---|---|
| `url` | `https://ipapi.co/json/` | Must answer with `latitude`, `longitude`, `timezone`, `city`, `country_code` |

### Behaviour

- `start()`: write `system`; fetch `ip`; make sure `std/location` resolves.
- `update` and the timer: write `system`; fetch `ip`. If the fetch fails the old `ip`
  file stays and the handler's exception becomes a `core` `error` event.
- After every write or re-point: compare what `std/location` now reads with what was
  last announced, and emit `changed` if it differs. The same check serves all commands.

## Open

1. **`system` from the timezone** can be hundreds of kilometres off. A GeoClue-based
   plugin would be precise; it would be a second plugin for this same interface.
2. **`set` without `timezone`** uses the system zone, which is wrong when setting a
   far-away place. The alternative is an offline lookup library as a dependency.
3. **Network change** does not trigger a refresh; only the timer and `update` do.
