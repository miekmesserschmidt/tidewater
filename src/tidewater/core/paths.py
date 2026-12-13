"""Root, cache and std paths (§1.1, §1.3)."""

import os
from dataclasses import dataclass
from pathlib import Path


def default_root() -> Path:
    if root := os.environ.get("TIDEWATER_ROOT"):
        return Path(root).expanduser()
    state = os.environ.get("XDG_STATE_HOME") or "~/.local/state"
    return Path(state).expanduser() / "tidewater"


def resolve_root(cli_root: Path | str | None, config_root: str | None) -> Path:
    """--root, then `root` in the config file, then the environment."""
    if cli_root:
        return Path(cli_root).expanduser()
    if config_root:
        return Path(config_root).expanduser()
    return default_root()


@dataclass(frozen=True)
class Paths:
    root: Path

    @property
    def cache(self) -> Path:
        return self.root / "cache"

    @property
    def std(self) -> Path:
        return self.root / "std"

    # public-ip

    @property
    def public_ip_file(self) -> Path:
        return self.cache / "public-ip"

    @property
    def public_ip_link(self) -> Path:
        return self.std / "public-ip"

    # location

    def location_ip_file(self, ip: str) -> Path:
        return self.cache / "location" / "public-ip" / ip

    def location_manual_file(self, country: str, city: str) -> Path:
        return self.cache / "location" / "manual" / country / city

    @property
    def location_ip_link(self) -> Path:
        return self.std / "location-ip"

    @property
    def location_link(self) -> Path:
        return self.std / "location"

    # weather

    def weather_dir(self, lat: str, lon: str) -> Path:
        return self.cache / "weather" / lat / lon

    @property
    def weather_link(self) -> Path:
        return self.std / "weather"

    # wallpaper

    @property
    def wallpaper_link(self) -> Path:
        return self.std / "wallpaper"

    # wallpaper-colors

    @property
    def color_profile_name_file(self) -> Path:
        return self.cache / "color-profile-name"

    @property
    def color_profile_name_link(self) -> Path:
        return self.std / "color-profile-name"

    def color_profile_file(self, image: str, profile: str) -> Path:
        return self.cache / "color-profile-of-wallpaper" / image / profile

    @property
    def color_profile_of_wallpaper_link(self) -> Path:
        return self.std / "color-profile-of-wallpaper"

    @property
    def color_profile_link(self) -> Path:
        return self.std / "color-profile"

    # calendars

    @property
    def calendars_dir(self) -> Path:
        return self.cache / "calendars"

    def calendar_dir(self, name: str) -> Path:
        return self.calendars_dir / name

    @property
    def calendars_link(self) -> Path:
        return self.std / "calendars"
