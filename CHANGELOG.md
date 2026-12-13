# Changelog

All notable changes to tidewater are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 0.5.0 - 2026-12-13

### Added

- `tidewater-calendar` (`set`, `rm`, `ls`, `refresh`, `daemon`): iCalendar
  calendars from an http(s)/webcal URL or a local file, kept under
  `std/calendars/{name}/` as the raw `ics` and as JSON `events` from 7 days
  back to 60 ahead, recurring events expanded, refreshed every 5 minutes.
  Calendars can also be declared in `config.toml` (`[[calendar.source]]`),
  with `url-file` for private URLs. On by default in the NixOS module.

### Changed

- `ruff format` no longer touches `design_docs` (it had been reformatting the
  Python blocks inside the Markdown).

## 0.4.0 - 2026-12-13

### Added

- A logo (`assets/logo.svg`) and a wallpaper made from it
  (`assets/wallpaper.png`, 3840×2160, from `assets/wallpaper.svg`).
- `config/config.toml`: the default settings, with two matugen color profiles,
  `matugen-dark` and `matugen-light`. The NixOS module installs it to
  `/etc/xdg/tidewater/config.toml` when nothing is set, and merges `settings`
  over it otherwise.
- The Nix package finds matugen and `tidewater-matugen-to-color-schema` on its
  own (appended to `PATH`), and installs the config, the logo and the
  wallpaper under `share/tidewater/`. The dev shell has matugen.

### Changed

- The two matugen profiles are the built-in default: a config without
  `[[wallpaper-colors.profile]]` (such as a user's own) keeps them;
  `profile = []` turns them off.
- The NixOS module runs all four daemons by default, wallpaper-colors
  included: `services.tidewater.enable = true` is a complete install.
- A daemon whose input does not exist yet (no wallpaper, no `std/location`,
  no `std/public-ip`) logs that once and waits for its watch, instead of
  logging a failed refresh every minute.

## 0.3.0 - 2026-12-13

### Added

- `tidewater-wallpaper set IMAGE` / `show`: records the wallpaper as
  `std/wallpaper`, an absolute link to the image.
- `tidewater-wallpaper-colors`: computes color profiles of the wallpaper by
  running commands you configure (`[[wallpaper-colors.profile]]`), and keeps
  `std/color-profile` pointing at the selected one. A profile holds the 37
  Material Design 3 color roles and the six tonal palettes (`error-0`,
  `error-10`, …). Profiles are cached per image content and command.
  `profile list` and `profile set` choose the profile; the daemon follows the
  wallpaper and the selection.
- The NixOS module can run the wallpaper-colors daemon (opt-in through
  `services.tidewater.daemons`), with `services.tidewater.wallpaperColors.path`
  for the tools its commands need.
- `tidewater-matugen-to-color-schema`: converts matugen 4's `--json hex`
  output into the color schema, for use in a profile command.
- The README documents the whole color schema.
- A daemon can watch several endpoints.

### Fixed

- `tidewater-monitor` and the daemons could miss every later change of an
  endpoint when a directory on the way to it appeared while the watches were
  being moved, as on a fresh root.

## 0.2.1 - 2026-12-13

### Fixed

- `nix flake check` passes. The NixOS VM test checks that settings merge over
  the defaults, that the daemons run for a user and fill `std/`, that a rebuild
  with new settings restarts them, that `configFile` replaces the settings, and
  that an unknown key shows up in the journal.

### Changed

- README: how to run the Nix checks.

## 0.2.0 - 2026-12-13

### Changed

- Requires Python 3.14 instead of 3.15. 3.14 is what nixpkgs builds by
  default, so the Nix package uses dependencies from the binary cache instead
  of building them for 3.15.

### Fixed

- The Nix package builds, with the full test suite passing in the build.

## 0.1.0 - 2026-12-13

The first version: everything in [the design](design_docs/design/design.md).

### Added

- `tidewater-public-ip`: keeps `std/public-ip` (IPv4 and IPv6, from ipify)
  fresh. When one address family fails a lookup, the daemon keeps the previous
  address for two failures before writing `null`.
- `tidewater-location`: keeps `std/location` fresh from the public ip
  (ipwho.is). `grab` fetches a place by name (Open-Meteo geocoding) or by
  coordinates; `set` switches `std/location` between the public-ip location and
  a grabbed place. A manual choice survives ip changes.
- `tidewater-weather`: keeps `std/weather` fresh from Open-Meteo for the place
  in `std/location`: current values, an hourly forecast and history, and one
  value per local day, each quantity in its own file, `meta` written last.
  `refresh` also takes coordinates, `--ip` or `--named` to fill the cache for
  another place.
- `tidewater-monitor PATH`: prints `PATH` once per change of a file, a
  directory or a symlink chain, also one that does not exist yet.
- `daemon` command for all three: refreshes on start, on a timer
  (`--refresh-cadence`), and when its upstream's input changes. Retries every
  minute after a failure; stops cleanly on SIGTERM/SIGINT, never between the
  files of one refresh.
- Settings in `config.toml` (`~/.config/tidewater/`, then `$XDG_CONFIG_DIRS`);
  unknown keys are an error.
- systemd user units in `systemd/`.
- Nix flake: package, apps, overlay, dev shell, and a NixOS module
  (`services.tidewater`) that writes `/etc/xdg/tidewater/config.toml` from
  `settings` or `configFile` and runs the daemons as user services.
- MIT license.

### Known issues

- The Nix package does not build yet: nixpkgs' Python 3.15 build of
  `exceptiongroup`, a dependency of httpx, fails one of its own tests.
