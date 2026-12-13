<p align="center"><img src="assets/logo.svg" alt="tidewater" width="160"></p>

tidewater
=========

Small daemons that keep data fresh for consumers. Data is JSON in files;
consumers read files and never talk to a daemon.

```
tidewater-public-ip ──► std/public-ip ──► tidewater-location ──► std/location ──► tidewater-weather ──► std/weather
```

The design is in [`design_docs/design/design.md`](design_docs/design/design.md).


Install
-------

Requires Python 3.14 and [uv](https://docs.astral.sh/uv/).

```sh
uv tool install git+https://github.com/miekmesserschmidt/tidewater
```

This puts `tidewater-public-ip`, `tidewater-location`, `tidewater-weather` and
`tidewater-monitor` in `~/.local/bin`.

Run the daemons as systemd user units:

```sh
mkdir -p ~/.config/systemd/user
curl -fsSL -o ~/.config/systemd/user/tidewater-public-ip.service \
  https://raw.githubusercontent.com/miekmesserschmidt/tidewater/main/systemd/tidewater-public-ip.service
curl -fsSL -o ~/.config/systemd/user/tidewater-location.service \
  https://raw.githubusercontent.com/miekmesserschmidt/tidewater/main/systemd/tidewater-location.service
curl -fsSL -o ~/.config/systemd/user/tidewater-weather.service \
  https://raw.githubusercontent.com/miekmesserschmidt/tidewater/main/systemd/tidewater-weather.service
systemctl --user daemon-reload
systemctl --user enable --now tidewater-public-ip tidewater-location tidewater-weather
```

(From a clone: `cp systemd/*.service ~/.config/systemd/user/`.) The order does
not matter; a daemon waits for its upstream. If uv puts tools somewhere other
than `~/.local/bin`, edit `ExecStart` in the units.

Logs: `journalctl --user -u 'tidewater-*'`.


Install on NixOS
----------------

Add the flake as an input and import its module:

```nix
{
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  inputs.tidewater.url = "github:miekmesserschmidt/tidewater";
  inputs.tidewater.inputs.nixpkgs.follows = "nixpkgs";

  outputs = { nixpkgs, tidewater, ... }: {
    nixosConfigurations.myhost = nixpkgs.lib.nixosSystem {
      modules = [
        ./configuration.nix
        tidewater.nixosModules.default
        { services.tidewater.enable = true; }
      ];
    };
  };
}
```

After `nixos-rebuild switch`, the commands are on every user's `PATH`, and the
five daemons run as systemd user services for every user who logs in (or has
lingering enabled), each with their own `~/.local/state/tidewater`.

The module writes the config to `/etc/xdg/tidewater/config.toml`. Change
single keys with `settings`; the other keys keep their defaults:

```nix
services.tidewater.settings = {
  weather.forecast-days = 3;
  location.refresh-cadence = 60;
};
```

Or use a file of your own instead (not both):

```nix
services.tidewater.configFile = ./tidewater.toml;           # copied into the store
services.tidewater.configFile = "/home/me/tidewater.toml";  # linked; edit without a rebuild
```

A user's own `~/.config/tidewater/config.toml` takes precedence over the one
in `/etc`. To run only some daemons:
`services.tidewater.daemons = [ "public-ip" "location" ];`.

The default config (below) comes with two color profiles, `matugen-dark`
and `matugen-light`; the packaged commands find matugen by themselves. The
wallpaper-colors daemon waits quietly until a user sets a wallpaper, for
example the one that comes with tidewater:

```sh
tidewater-wallpaper set /run/current-system/sw/share/tidewater/wallpaper.png
```

Without NixOS, the flake still gives the package and the executables:

```sh
nix profile install github:miekmesserschmidt/tidewater
nix run github:miekmesserschmidt/tidewater#tidewater-monitor -- ~/.local/state/tidewater/std/weather/meta
```

The package also contains the user units, pointing into the store, in
`lib/systemd/user/`.

For development, `nix develop` gives Python 3.14, uv and ruff.


Reading the data
----------------

Everything lives under `~/.local/state/tidewater` (`$TIDEWATER_ROOT`, or
`--root`). Read only `std/`:

| path | content |
|---|---|
| `std/public-ip` | `{"ipv4", "ipv6", "age"}` |
| `std/location` | `{"lat", "lon", "city", "region", "country", "country_code", "timezone", "source", "ip", "age"}` |
| `std/weather/meta` | the place and `age` of the last weather refresh |
| `std/weather/current/{quantity}` | `{"value", "unit", "age"}` |
| `std/weather/forecast/{quantity}`, `history/{quantity}` | hourly series: `{"values": [{"time", "value"}], "unit", "age"}` |
| `std/weather/daily/{quantity}` | one value per local day: `{"values": [{"date", "value"}], "unit", "age"}` |

- Files are replaced atomically: a reader never sees a partial file.
- A failed refresh leaves the old file in place. Judge staleness by `age`
  (UTC, ISO 8601).
- Units are fixed (°C, %, mm, km/h, °, hPa); `condition_code` is a WMO code.

To react to changes instead of polling:

```sh
tidewater-monitor ~/.local/state/tidewater/std/weather/meta | while read -r _; do update-bar; done
```

`tidewater-monitor PATH` prints `PATH` once per change. `PATH` may be a file,
a directory or a symlink chain, and need not exist yet.


Commands
--------

Every executable takes `--root DIR` and `--config FILE`.

```sh
tidewater-public-ip refresh                    # fetch the public addresses
tidewater-location refresh [IP]                # location of the current (or given) ip
tidewater-location grab springfield illinois   # fetch a place by name; prints its key
tidewater-location grab --lat 52.37 --lon 4.89 --as nl/home
tidewater-location set nl/amsterdam            # use a grabbed place
tidewater-location set ip                      # back to the public-ip location
tidewater-weather refresh                      # weather for std/location
tidewater-weather refresh -33.87 151.21        # or for a place: LAT LON, --ip IP, --named KEY
tidewater-wallpaper set ~/Pictures/beach.png     # make an image the wallpaper
tidewater-wallpaper show                       # print its path
tidewater-wallpaper-colors refresh             # color profiles of the wallpaper
tidewater-wallpaper-colors refresh --profile matugen-light --image IMAGE --force
tidewater-wallpaper-colors profile list        # configured profiles; * is selected
tidewater-wallpaper-colors profile set matugen-light
tidewater-{public-ip,location,weather,wallpaper-colors} daemon [--refresh-cadence MINUTES]
```

A refresh with an argument only fills the cache; without one it also updates
`std/`. Commands exit 0 on success, 1 on failure (reason on stderr), 2 on a
usage error.


Settings
--------

`~/.config/tidewater/config.toml` (then `$XDG_CONFIG_DIRS`, e.g.
`/etc/xdg/tidewater/config.toml`). Every key is optional, and a file replaces
the defaults only for the keys it sets: a config that does not mention
`[[wallpaper-colors.profile]]` keeps the two default matugen profiles
(`[wallpaper-colors]` with `profile = []` turns them off).
[`config/config.toml`](config/config.toml) spells out every default, and is
what the NixOS module installs to `/etc`.

```toml
# root = "~/.local/state/tidewater"

[public-ip]
refresh-cadence = 10           # minutes

[location]
refresh-cadence = 0            # minutes; 0 = only when the public ip changes

[weather]
refresh-cadence = 30           # minutes
forecast-days = 7
history-days = 7
```

Restart the daemons after editing it.


Wallpaper and colors
--------------------

`tidewater-wallpaper set IMAGE` points `std/wallpaper` at an image (an
absolute link to your file). `tidewater-wallpaper-colors` turns the wallpaper
into color profiles and keeps `std/color-profile` pointing at the selected one.
Neither changes your desktop; consumers do:

```sh
tidewater-monitor ~/.local/state/tidewater/std/wallpaper | while read -r p; do swww img "$p"; done
tidewater-monitor ~/.local/state/tidewater/std/color-profile | while read -r _; do reload-theme; done
```

A profile is a command you configure. It gets the image path (as `{image}` in
the command, or appended at the end, and in `$TIDEWATER_IMAGE`), must exit 0
within its `timeout`, and prints one JSON object in the schema below.
Anything it writes to stderr goes to the daemon's log.

With [matugen](https://github.com/InioX/matugen) 4:

```toml
[[wallpaper-colors.profile]]
name = "matugen-dark"
command = ["sh", "-c", "matugen image \"$1\" --dry-run --json hex --source-color-index 0 | tidewater-matugen-to-color-schema --mode dark", "sh", "{image}"]
active = true                  # computed on every refresh; default true
timeout = 60                   # seconds; default 60

[[wallpaper-colors.profile]]
name = "matugen-light"
command = ["sh", "-c", "matugen image \"$1\" --dry-run --json hex --source-color-index 0 | tidewater-matugen-to-color-schema --mode light", "sh", "{image}"]
active = false                 # computed only when selected
```

`tidewater-matugen-to-color-schema [--mode dark|light]` reads matugen's
`--json hex` output on stdin and prints the schema below for one mode (by
default the mode matugen ran in). It exits 1, with the reason on stderr, when
its input is not matugen output or lacks a role or tone. matugen needs
`--source-color-index 0` (or another index) when it runs without a terminal.

Results are cached per image (by content) and command, so returning to an
earlier wallpaper is instant. The selected profile is the one of
`profile set`, else the first active one; it is always computed, active or not.

### Color schema

What a profile command prints:

```json
{
  "mode": "dark",
  "colors": {
    "primary": "#b0c6ff",
    "on_primary": "#162e60",
    "...": "..."
  },
  "palettes": {
    "primary-0": "#000000",
    "primary-10": "#001a41",
    "...": "...",
    "error-10": "#410002",
    "...": "..."
  }
}
```

| key | value |
|---|---|
| `mode` | `"dark"` or `"light"` |
| `colors` | an object with every color role below |
| `palettes` | an object with every palette tone below |

Every color is a string `#rrggbb`; upper case is accepted and stored lower
case. Keys beyond the required ones (matugen adds roles such as
`primary_fixed` and `source_color`, and tones such as `primary-35`) are kept,
and must be colors too.

**Color roles** (`colors`), the 37 roles of Material Design 3:

| group | roles |
|---|---|
| primary | `primary`, `on_primary`, `primary_container`, `on_primary_container` |
| secondary | `secondary`, `on_secondary`, `secondary_container`, `on_secondary_container` |
| tertiary | `tertiary`, `on_tertiary`, `tertiary_container`, `on_tertiary_container` |
| error | `error`, `on_error`, `error_container`, `on_error_container` |
| background | `background`, `on_background` |
| surface | `surface`, `on_surface`, `surface_variant`, `on_surface_variant`, `surface_dim`, `surface_bright`, `surface_tint` |
| surface containers | `surface_container_lowest`, `surface_container_low`, `surface_container`, `surface_container_high`, `surface_container_highest` |
| inverse | `inverse_surface`, `inverse_on_surface`, `inverse_primary` |
| outline | `outline`, `outline_variant` |
| other | `shadow`, `scrim` |

`on_X` is the color for text and icons on `X`.

**Tonal palettes** (`palettes`): for each of the six palettes `primary`,
`secondary`, `tertiary`, `error`, `neutral` and `neutral_variant`, the
palette's color at each of the tones 0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 95,
99 and 100 (0 is black, 100 white), keyed `{palette}-{tone}`: `primary-0` …
`primary-100`, …, `neutral_variant-0` … `neutral_variant-100`. That is 78
required keys. The roles are picked from these palettes; use the palettes for
shades no role names.

**`std/color-profile`** is what a profile command printed, plus:

| key | value |
|---|---|
| `name` | the profile, e.g. `"matugen-dark"` |
| `image` | the first 16 hex digits of the SHA-256 of the image |
| `wallpaper` | the path of the image it was computed from |
| `command` | the profile's command, as configured |
| `age` | when it was computed, UTC (`"2026-12-13T11:04:00Z"`) |

`std/color-profile-name` holds the selected profile: `{"name": …, "age": …}`.


Calendars
---------

`tidewater-calendar` keeps iCalendar (`.ics`) calendars: an http(s) or
`webcal://` URL — such as the private "secret address" of a Google, Outlook,
Proton or Fastmail calendar — or a local file.

```sh
tidewater-calendar set work 'https://calendar.google.com/…/basic.ics' --color '#4285f4'
tidewater-calendar set home ~/calendars/home.ics
tidewater-calendar set work --color '#0b8043'   # change only the color
tidewater-calendar ls                           # URLs shortened: they hold a secret
tidewater-calendar rm home
tidewater-calendar refresh [NAME]
```

`set` fetches nothing; the daemon notices the change and refreshes that
calendar, and refreshes all of them every 5 minutes. For each calendar,
`std/calendars/{name}/` holds:

| file | content |
|---|---|
| `data` | the definition: `name`, `url` / `url_file` / `path`, `color`, `origin`, `age` |
| `ics` | the calendar as fetched |
| `events` | the events from 7 days before today to 60 days after it |

`events` is `{"name", "color", "window_start", "window_end", "events": [...],
"definition", "age"}`, with each event:

| key | value |
|---|---|
| `uid`, `summary`, `location`, `description` | text, or `null` |
| `all_day` | `true` for an all-day event |
| `start`, `end` | UTC times (`"2026-12-15T10:00:00Z"`), or local dates (`"2026-12-25"`) when `all_day`; `end` is exclusive |
| `recurring` | `true` for an occurrence of a recurring event |
| `status` | `"confirmed"`, `"tentative"`, `"cancelled"` or `null` |

Recurring events are expanded, with their exceptions applied, and the events
are sorted by start. A failed refresh keeps a calendar's old files.

Calendars can also be declared in `config.toml`; `set` and `rm` refuse those
names. For a private URL, give `url-file`, a file holding the URL (an agenix
or sops secret), so the URL stays out of the config and the Nix store:

```toml
[calendar]
refresh-cadence = 5            # minutes
past-days = 7
future-days = 60

[[calendar.source]]
name = "work"
url-file = "/run/agenix/work-calendar-url"    # or url = "https://…", or path = "/…/x.ics"
color = "#4285f4"
```

With the NixOS module: `services.tidewater.settings.calendar.source = [ { name
= "work"; url-file = config.age.secrets.work-calendar.path; } ];`.


Development
-----------

```sh
uv sync
uv run pytest               # unit and end-to-end tests; no network
uv run pytest -m live       # the providers, for real
uv run ruff check . && uv run ruff format --check .
```

With Nix:

```sh
nix develop                 # Python 3.14, uv and ruff
nix build                   # the package; runs the test suite in the build
nix flake check             # the package, plus a NixOS VM test of the module
```


License
-------

MIT; see [LICENSE](LICENSE).
