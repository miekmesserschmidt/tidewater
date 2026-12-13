from datetime import date, datetime

from pydantic import BaseModel

from tidewater.location.schema import Location


class Meta(BaseModel):
    lat: float  # as requested, unrounded
    lon: float
    timezone: str  # IANA name of the place
    location: Location | None  # the location refreshed for, when known
    age: datetime


class Value(BaseModel):  # current/*
    value: float | int | bool
    unit: str | None
    age: datetime


class Point(BaseModel):
    time: datetime  # UTC, start of the (local) hour
    value: float | int | None


class Series(BaseModel):  # forecast/*, history/*
    values: list[Point]  # oldest first
    unit: str | None
    age: datetime


class Day(BaseModel):
    date: date  # local date at the place (meta.timezone)
    value: float | int | datetime | None


class Days(BaseModel):  # daily/*
    values: list[Day]
    unit: str | None
    age: datetime


# The files of one weather directory: section → quantity → unit (§6).
LAYOUT: dict[str, dict[str, str | None]] = {
    "current": {
        "temp": "°C",
        "feels_like": "°C",
        "humidity": "%",
        "cloud": "%",
        "rain": "mm",
        "wind": "km/h",
        "wind_dir": "°",
        "pressure": "hPa",
        "condition_code": None,
        "is_day": None,
    },
    "forecast": {
        "temp": "°C",
        "feels_like": "°C",
        "humidity": "%",
        "cloud": "%",
        "rain": "mm",
        "rain_chance": "%",
        "wind": "km/h",
        "wind_dir": "°",
        "condition_code": None,
    },
    "daily": {
        "temp_min": "°C",
        "temp_max": "°C",
        "rain": "mm",
        "rain_chance": "%",
        "condition_code": None,
        "sunrise": None,
        "sunset": None,
    },
    "history": {
        "temp": "°C",
        "cloud": "%",
        "rain": "mm",
        "wind": "km/h",
        "condition_code": None,
    },
}


class Weather(BaseModel):
    """Everything one refresh writes; `files` is keyed by `{section}/{quantity}`."""

    meta: Meta
    files: dict[str, Value | Series | Days]


def cell(x: float) -> str:
    """Directory name of a coordinate: two decimals, about 1 km."""
    text = f"{round(x, 2):.2f}"
    return "0.00" if text == "-0.00" else text
