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
three daemons run as systemd user services for every user who logs in (or has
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
tidewater-{public-ip,location,weather} daemon [--refresh-cadence MINUTES]
```

A refresh with an argument only fills the cache; without one it also updates
`std/`. Commands exit 0 on success, 1 on failure (reason on stderr), 2 on a
usage error.


Settings
--------

`~/.config/tidewater/config.toml` (then `$XDG_CONFIG_DIRS`, e.g.
`/etc/xdg/tidewater/config.toml`). Every key is optional; these are the
defaults:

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
