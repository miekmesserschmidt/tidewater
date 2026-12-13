"""Open-Meteo forecast: current, hourly, daily and past days in one request."""

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from pydantic import ValidationError

from tidewater.core.errors import ProviderError
from tidewater.core.http import get_json, url
from tidewater.location.schema import Location
from tidewater.weather.schema import LAYOUT, Day, Days, Meta, Point, Series, Value, Weather

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# Open-Meteo variable of each quantity, per section of the response.
VARIABLES = {
    "current": {
        "temp": "temperature_2m",
        "feels_like": "apparent_temperature",
        "humidity": "relative_humidity_2m",
        "cloud": "cloud_cover",
        "rain": "precipitation",
        "wind": "wind_speed_10m",
        "wind_dir": "wind_direction_10m",
        "pressure": "pressure_msl",
        "condition_code": "weather_code",
        "is_day": "is_day",
    },
    "hourly": {
        "temp": "temperature_2m",
        "feels_like": "apparent_temperature",
        "humidity": "relative_humidity_2m",
        "cloud": "cloud_cover",
        "rain": "precipitation",
        "rain_chance": "precipitation_probability",
        "wind": "wind_speed_10m",
        "wind_dir": "wind_direction_10m",
        "condition_code": "weather_code",
    },
    "daily": {
        "temp_min": "temperature_2m_min",
        "temp_max": "temperature_2m_max",
        "rain": "precipitation_sum",
        "rain_chance": "precipitation_probability_max",
        "condition_code": "weather_code",
        "sunrise": "sunrise",
        "sunset": "sunset",
    },
}

# How Open-Meteo writes the units that are `None` in LAYOUT.
NO_UNIT = {"wmo code", "", "unixtime"}


def _utc(timestamp: int) -> datetime:
    return datetime.fromtimestamp(timestamp, UTC)


def _check_units(data: dict[str, Any], section: str, layout: dict[str, str | None]) -> None:
    units = data.get(f"{section}_units") or {}
    for quantity, variable in VARIABLES[section].items():
        if quantity not in layout:
            continue
        got = units.get(variable)
        expected = layout[quantity]
        if (expected is None and got not in NO_UNIT) or (expected is not None and got != expected):
            raise ProviderError(f"open-meteo: {variable} is in {got!r}, expected {expected!r}")


def _current(data: dict[str, Any], age: datetime) -> dict[str, Value]:
    current = data["current"]
    files = {}
    for quantity, unit in LAYOUT["current"].items():
        value = current[VARIABLES["current"][quantity]]
        if quantity == "is_day":
            value = bool(value)
        files[f"current/{quantity}"] = Value(value=value, unit=unit, age=age)
    return files


def _hourly(
    data: dict[str, Any], age: datetime, forecast_days: int, history_days: int
) -> dict[str, Series]:
    hourly = data["hourly"]
    times = [_utc(t) for t in hourly["time"]]
    # The current hour: the last one that started at or before `age`. Hours are
    # local hours, so they need not start on a UTC hour (Kathmandu: :15).
    now = max((i for i, t in enumerate(times) if t <= age), default=None)
    if now is None:
        raise ProviderError("open-meteo: no hourly data for the current hour")
    spans = {
        "forecast": slice(now, now + forecast_days * 24),
        "history": slice(max(0, now - history_days * 24), now),
    }
    files = {}
    for section, span in spans.items():
        for quantity, unit in LAYOUT[section].items():
            values = hourly[VARIABLES["hourly"][quantity]][span]
            points = [Point(time=t, value=v) for t, v in zip(times[span], values, strict=True)]
            files[f"{section}/{quantity}"] = Series(values=points, unit=unit, age=age)
    return files


def _daily(data: dict[str, Any], age: datetime, forecast_days: int) -> dict[str, Days]:
    daily = data["daily"]
    offset = timedelta(seconds=data["utc_offset_seconds"])
    # A day's timestamp is local midnight; shifted by the offset it reads as the local date.
    dates = [(_utc(t) + offset).date() for t in daily["time"]]
    today = (age + offset).date()
    keep = [i for i, d in enumerate(dates) if d >= today][: forecast_days + 1]
    files = {}
    for quantity, unit in LAYOUT["daily"].items():
        values = daily[VARIABLES["daily"][quantity]]
        if quantity in ("sunrise", "sunset"):
            values = [None if v is None else _utc(v) for v in values]
        days = [Day(date=dates[i], value=values[i]) for i in keep]
        files[f"daily/{quantity}"] = Days(values=days, unit=unit, age=age)
    return files


async def fetch(
    client: httpx.AsyncClient,
    lat: float,
    lon: float,
    *,
    forecast_days: int,
    history_days: int,
    location: Location | None,
    age: datetime,
) -> Weather:
    params = {
        "latitude": lat,
        "longitude": lon,
        "timezone": "auto",
        "timeformat": "unixtime",
        "past_days": history_days,
        # daily/ covers today and `forecast_days` ahead.
        "forecast_days": forecast_days + 1,
        "current": ",".join(VARIABLES["current"].values()),
        "hourly": ",".join(VARIABLES["hourly"].values()),
        "daily": ",".join(VARIABLES["daily"].values()),
    }
    data = await get_json(client, url("FORECAST", FORECAST_URL), params)
    if not isinstance(data, dict) or data.get("error"):
        reason = data.get("reason") if isinstance(data, dict) else None
        raise ProviderError(f"open-meteo: {reason or 'unexpected answer'}")
    try:
        _check_units(data, "current", LAYOUT["current"])
        _check_units(data, "hourly", LAYOUT["forecast"])
        _check_units(data, "daily", LAYOUT["daily"])
        files = {
            **_current(data, age),
            **_hourly(data, age, forecast_days, history_days),
            **_daily(data, age, forecast_days),
        }
        meta = Meta(lat=lat, lon=lon, timezone=data["timezone"], location=location, age=age)
    except (KeyError, TypeError, ValueError, ValidationError) as e:
        raise ProviderError(f"open-meteo: unexpected answer: {e!r}") from None
    return Weather(meta=meta, files=files)
