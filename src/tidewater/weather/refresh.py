import os
from pathlib import Path

import httpx

from tidewater.core import http
from tidewater.core.config import WeatherSettings
from tidewater.core.errors import InputMissingError, MissingFileError, RefreshError
from tidewater.core.files import now, point_link, read_json, write_json
from tidewater.core.paths import Paths
from tidewater.location.schema import Key, Location
from tidewater.weather import provider
from tidewater.weather.schema import Weather, cell


def _read_location(file: Path, command: str) -> Location:
    try:
        return read_json(file, Location)
    except MissingFileError:
        raise InputMissingError(f"{file} does not exist; run {command}") from None


def weather_dir(paths: Paths, lat: float, lon: float) -> Path:
    return paths.weather_dir(cell(lat), cell(lon))


async def refresh(
    paths: Paths,
    settings: WeatherSettings,
    *,
    coords: tuple[float, float] | None = None,
    ip: str | None = None,
    named: Key | None = None,
    client: httpx.AsyncClient | None = None,
) -> Path:
    """Without a place: the place of std/location, and std/weather follows (rule 6).
    With coordinates, `ip` or `named`: fill that place's directory only."""
    location: Location | None = None
    if coords is not None:
        lat, lon = coords
    else:
        if ip is not None:
            file, command = paths.location_ip_file(ip), f"tidewater-location refresh {ip}"
        elif named is not None:
            file = paths.location_manual_file(named.country, named.city)
            command = f"tidewater-location grab {named.city.replace('-', ' ')}"
        else:
            file, command = paths.location_link, "tidewater-location refresh"
        location = _read_location(file, command)
        lat, lon = location.lat, location.lon

    age = now()
    async with http.session(client) as c:
        weather = await provider.fetch(
            c,
            lat,
            lon,
            forecast_days=settings.forecast_days,
            history_days=settings.history_days,
            location=location,
            age=age,
        )
    directory = weather_dir(paths, lat, lon)
    _write(directory, weather)
    if coords is None and ip is None and named is None:
        point_link(paths.weather_link, directory)
    return directory


def _write(directory: Path, weather: Weather) -> None:
    """Every quantity, then `meta` last. No awaits: a shutdown cannot split this."""
    for name, model in weather.files.items():
        write_json(directory / name, model)
    write_json(directory / "meta", weather.meta)


def input_changed(paths: Paths) -> bool:
    """The rounded place of std/location differs from the directory std/weather points at."""
    try:
        location = read_json(paths.location_link, Location)
    except RefreshError:
        return False
    try:
        pointed = os.readlink(paths.weather_link)
    except OSError:
        return True
    expected = os.path.relpath(weather_dir(paths, location.lat, location.lon), paths.std)
    return pointed != expected
