"""config.toml: one table per daemon, every key optional (§3.3)."""

import os
import tomllib
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from tidewater.core.color import Color
from tidewater.core.errors import ConfigError


class Section(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        alias_generator=lambda name: name.replace("_", "-"),
        populate_by_name=True,
    )


class PublicIpSettings(Section):
    refresh_cadence: int = Field(10, ge=0)


class LocationSettings(Section):
    refresh_cadence: int = Field(0, ge=0)


class WeatherSettings(Section):
    refresh_cadence: int = Field(30, ge=0)
    forecast_days: int = Field(7, ge=1, le=15)
    history_days: int = Field(7, ge=0, le=92)


class ColorProfileSettings(Section):
    name: str = Field(pattern=r"^[a-z0-9-]+$")
    command: tuple[str, ...] = Field(min_length=1)
    active: bool = True
    timeout: float = Field(60, gt=0)  # seconds


def _matugen(mode: str) -> ColorProfileSettings:
    return ColorProfileSettings(
        name=f"matugen-{mode}",
        command=(
            "sh",
            "-c",
            'matugen image "$1" --dry-run --json hex --source-color-index 0'
            f" | tidewater-matugen-to-color-schema --mode {mode}",
            "sh",
            "{image}",
        ),
    )


# Used when a config has no [[wallpaper-colors.profile]]; `profile = []` turns them off.
DEFAULT_PROFILES = (_matugen("dark"), _matugen("light"))


class WallpaperColorsSettings(Section):
    refresh_cadence: int = Field(0, ge=0)
    profile: tuple[ColorProfileSettings, ...] = DEFAULT_PROFILES

    @model_validator(mode="after")
    def unique_names(self) -> Self:
        names = [p.name for p in self.profile]
        if duplicates := sorted({n for n in names if names.count(n) > 1}):
            raise ValueError(f"profile names must be unique: {', '.join(duplicates)}")
        return self

    def get(self, name: str) -> ColorProfileSettings | None:
        return next((p for p in self.profile if p.name == name), None)


class CalendarSourceSettings(Section):
    """A [[calendar.source]]: exactly one of url, url-file and path."""

    name: str = Field(pattern=r"^[a-z0-9-]+$")
    url: str | None = Field(None, pattern=r"^https?://")
    url_file: str | None = None  # a file whose content is the URL (a secret)
    path: str | None = None  # a local .ics file
    color: Color | None = None

    @model_validator(mode="after")
    def one_source(self) -> Self:
        given = [k for k in ("url", "url-file", "path") if getattr(self, k.replace("-", "_"))]
        if len(given) != 1:
            raise ValueError(f"calendar {self.name}: give exactly one of url, url-file, path")
        return self


class CalendarSettings(Section):
    refresh_cadence: int = Field(5, ge=0)
    past_days: int = Field(7, ge=0)
    future_days: int = Field(60, ge=1)
    source: tuple[CalendarSourceSettings, ...] = ()

    @model_validator(mode="after")
    def unique_names(self) -> Self:
        names = [s.name for s in self.source]
        if duplicates := sorted({n for n in names if names.count(n) > 1}):
            raise ValueError(f"calendar names must be unique: {', '.join(duplicates)}")
        return self

    def get(self, name: str) -> CalendarSourceSettings | None:
        return next((s for s in self.source if s.name == name), None)


class Config(Section):
    root: str | None = None
    public_ip: PublicIpSettings = PublicIpSettings()
    location: LocationSettings = LocationSettings()
    weather: WeatherSettings = WeatherSettings()
    wallpaper_colors: WallpaperColorsSettings = WallpaperColorsSettings()
    calendar: CalendarSettings = CalendarSettings()


def find() -> Path | None:
    """$XDG_CONFIG_HOME first, then each of $XDG_CONFIG_DIRS; the first file found."""
    home = os.environ.get("XDG_CONFIG_HOME") or "~/.config"
    dirs = os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg"
    for base in [home, *dirs.split(":")]:
        if not base:
            continue
        path = Path(base).expanduser() / "tidewater" / "config.toml"
        if path.is_file():
            return path
    return None


def load(path: Path | None = None) -> Config:
    """Load `path`, or the file `find()` returns; no file gives all defaults.

    An explicit `path` must exist.
    """
    if path is None:
        path = find()
        if path is None:
            return Config()
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        raise ConfigError(f"config file {path} does not exist") from None
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from None
    try:
        # Keys in the file are kebab-case only; snake_case is for Python callers.
        return Config.model_validate(data, by_alias=True, by_name=False)
    except ValidationError as e:
        raise ConfigError(f"{path}: {e}") from None
