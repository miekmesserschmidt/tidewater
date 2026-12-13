import asyncio
import json
import os
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from tidewater.core import http
from tidewater.core.cli import Context
from tidewater.core.config import Config, WeatherSettings
from tidewater.core.daemon import Loop
from tidewater.core.errors import ProviderError, RefreshError
from tidewater.core.files import point_link, read_json, write_json
from tidewater.core.paths import Paths
from tidewater.location.schema import Key, Location
from tidewater.weather import provider
from tidewater.weather import refresh as refresh_module
from tidewater.weather.cli import app, setup
from tidewater.weather.refresh import input_changed, refresh
from tidewater.weather.schema import LAYOUT, Days, Meta, Series, Value, cell

FIXTURES = Path(__file__).parent / "fixtures"
# The recorded answers were fetched at 2026-12-13T12:0xZ with past_days=2 and
# forecast_days=3, which is what these settings ask for.
AGE = datetime(2026, 12, 13, 12, 10, tzinfo=UTC)
SETTINGS = WeatherSettings(forecast_days=2, history_days=2)
FILES = {f"{section}/{q}" for section, quantities in LAYOUT.items() for q in quantities}


def fixture(name):
    return json.loads((FIXTURES / name).read_text())


class OpenMeteo:
    """Kathmandu's recorded answer near 27.7 N, Amsterdam's anywhere else."""

    def __init__(self):
        self.requests = []
        self.answer = None

    def handle(self, request):
        assert request.url.host == "api.open-meteo.com"
        self.requests.append(request.url.params)
        if self.answer is not None:
            return self.answer
        lat = float(request.url.params["latitude"])
        name = "forecast-kathmandu.json" if 27 < lat < 28 else "forecast-amsterdam.json"
        return httpx.Response(200, json=fixture(name))

    def client(self):
        return http.client(httpx.MockTransport(self.handle))


@pytest.fixture
def meteo():
    return OpenMeteo()


@pytest.fixture
def frozen(monkeypatch):
    monkeypatch.setattr(refresh_module, "now", lambda: AGE)


@pytest.fixture
def mock_http(monkeypatch, meteo, frozen):
    real = http.client
    monkeypatch.setattr(http, "client", lambda: real(httpx.MockTransport(meteo.handle)))
    return meteo


@pytest.fixture
def paths(tmp_path):
    return Paths(tmp_path / "root")


def location(lat=52.374, lon=4.8897, city="Amsterdam", source="manual", ip=None):
    return Location(lat=lat, lon=lon, city=city, region=None, country=None, country_code="NL",
                    timezone="Europe/Amsterdam", source=source, ip=ip, age=AGE)  # fmt: skip


AMSTERDAM = Key("nl", "amsterdam")


def set_location(paths, loc=None, key=AMSTERDAM):
    """Write a manual location and point std/location at it."""
    file = paths.location_manual_file(key.country, key.city)
    write_json(file, loc or location())
    point_link(paths.location_link, file)


async def fetch(meteo, lat=52.37, lon=4.89, settings=SETTINGS):
    async with meteo.client() as c:
        return await provider.fetch(
            c,
            lat,
            lon,
            forecast_days=settings.forecast_days,
            history_days=settings.history_days,
            location=None,
            age=AGE,
        )


# naming


@pytest.mark.parametrize(
    "x, expected",
    [
        (52.374, "52.37"),
        (4.8897, "4.89"),
        (-33.8688, "-33.87"),
        (-0.001, "0.00"),
        (0, "0.00"),
        (151.2, "151.20"),
    ],  # fmt: skip
)
def test_cell(x, expected):
    assert cell(x) == expected


# provider


async def test_file_set_and_units(meteo):
    weather = await fetch(meteo)
    assert set(weather.files) == FILES
    for name, model in weather.files.items():
        section, quantity = name.split("/")
        assert model.unit == LAYOUT[section][quantity]
        assert model.age == AGE
        assert isinstance(model, {"current": Value, "forecast": Series, "history": Series,
                                  "daily": Days}[section])  # fmt: skip
    assert weather.files["current/temp"].value == 10.0
    assert weather.files["current/is_day"].value is True
    assert weather.files["current/condition_code"].value == 3


async def test_request(meteo):
    await fetch(meteo)
    params = meteo.requests[0]
    assert params["timezone"] == "auto"
    assert params["timeformat"] == "unixtime"
    assert params["past_days"] == "2"
    assert params["forecast_days"] == "3"


async def test_forecast_and_history_split_at_current_hour(meteo):
    weather = await fetch(meteo)
    forecast = weather.files["forecast/temp"].values
    history = weather.files["history/temp"].values
    assert forecast[0].time == datetime(2026, 12, 13, 12, tzinfo=UTC)
    assert history[-1].time == datetime(2026, 12, 13, 11, tzinfo=UTC)
    assert len(forecast) == 48
    assert len(history) == 48


async def test_shorter_settings_give_shorter_series(meteo):
    weather = await fetch(meteo, settings=WeatherSettings(forecast_days=1, history_days=1))
    assert len(weather.files["forecast/temp"].values) == 24
    assert len(weather.files["history/temp"].values) == 24
    assert len(weather.files["daily/temp_max"].values) == 2


async def test_daily_local_dates_amsterdam(meteo):
    weather = await fetch(meteo)
    days = weather.files["daily/sunrise"].values
    assert [d.date for d in days] == [date(2026, 12, 13), date(2026, 12, 14), date(2026, 12, 15)]
    assert days[0].value == datetime(2026, 12, 13, 7, 41, 59, tzinfo=UTC)


async def test_daily_local_dates_kathmandu(meteo):
    """+05:45: at 12:10Z it is 17:55 on the 13th; hours start at :15 UTC."""
    weather = await fetch(meteo, lat=27.71, lon=85.32)
    assert weather.meta.timezone == "Asia/Kathmandu"
    days = weather.files["daily/sunrise"].values
    assert [d.date for d in days] == [date(2026, 12, 13), date(2026, 12, 14), date(2026, 12, 15)]
    sunrise = days[0].value
    assert sunrise.date() == date(2026, 12, 13) and sunrise.hour == 1  # 06:4x local
    assert weather.files["forecast/temp"].values[0].time == datetime(2026, 12, 13, 11, 15,
                                                                      tzinfo=UTC)  # fmt: skip


async def test_null_values(meteo):
    answer = fixture("forecast-amsterdam.json")
    answer["hourly"]["temperature_2m"] = [None] * len(answer["hourly"]["temperature_2m"])
    answer["daily"]["precipitation_probability_max"][2] = None
    meteo.answer = httpx.Response(200, json=answer)
    weather = await fetch(meteo)
    assert all(p.value is None for p in weather.files["forecast/temp"].values)
    assert weather.files["daily/rain_chance"].values[0].value is None


async def test_overloaded(meteo):
    meteo.answer = httpx.Response(429, json={"error": True, "reason": "The service is overloaded"})
    with pytest.raises(ProviderError, match="overloaded"):
        await fetch(meteo)


async def test_error_in_200(meteo):
    meteo.answer = httpx.Response(200, json={"error": True, "reason": "Latitude out of range"})
    with pytest.raises(ProviderError, match="Latitude out of range"):
        await fetch(meteo)


async def test_unexpected_unit(meteo):
    answer = fixture("forecast-amsterdam.json")
    answer["hourly_units"]["temperature_2m"] = "°F"
    meteo.answer = httpx.Response(200, json=answer)
    with pytest.raises(ProviderError, match="°F"):
        await fetch(meteo)


async def test_missing_variable(meteo):
    answer = fixture("forecast-amsterdam.json")
    del answer["daily"]["sunset"]
    meteo.answer = httpx.Response(200, json=answer)
    with pytest.raises(ProviderError):
        await fetch(meteo)


# refresh


async def test_refresh_default(paths, meteo, frozen):
    set_location(paths)
    directory = await refresh(paths, SETTINGS, client=meteo.client())
    assert directory == paths.weather_dir("52.37", "4.89")
    assert paths.weather_link.readlink().as_posix() == "../cache/weather/52.37/4.89"
    meta = read_json(paths.weather_link / "meta", Meta)
    assert (meta.lat, meta.lon) == (52.374, 4.8897)
    assert meta.location.city == "Amsterdam"
    written = {str(p.relative_to(directory)) for p in directory.rglob("*") if p.is_file()}
    assert written == FILES | {"meta"}


async def test_all_files_share_age_and_meta_is_last(paths, meteo, frozen):
    set_location(paths)
    directory = await refresh(paths, SETTINGS, client=meteo.client())
    files = [p for p in directory.rglob("*") if p.is_file()]
    assert {json.loads(p.read_text())["age"] for p in files} == {"2026-12-13T12:10:00Z"}
    newest = max(files, key=lambda p: p.stat().st_mtime_ns)
    assert newest.name == "meta"


async def test_without_location(paths, meteo):
    with pytest.raises(RefreshError, match="run tidewater-location refresh"):
        await refresh(paths, SETTINGS, client=meteo.client())


async def test_explicit_places_do_not_move_std(paths, meteo, frozen):
    set_location(paths)
    await refresh(paths, SETTINGS, client=meteo.client())
    write_json(paths.location_ip_file("8.8.8.8"),
               location(lat=37.34, lon=-121.89, source="public-ip", ip="8.8.8.8"))  # fmt: skip
    set_location(paths, location(lat=40.71, lon=-74.01), Key("us", "new-york"))
    point_link(paths.location_link, paths.location_manual_file("nl", "amsterdam"))

    await refresh(paths, SETTINGS, coords=(-33.87, 151.21), client=meteo.client())
    await refresh(paths, SETTINGS, ip="8.8.8.8", client=meteo.client())
    await refresh(paths, SETTINGS, named=Key("us", "new-york"), client=meteo.client())
    for lat, lon in [("-33.87", "151.21"), ("37.34", "-121.89"), ("40.71", "-74.01")]:
        assert (paths.weather_dir(lat, lon) / "meta").is_file()
    assert paths.weather_link.readlink().as_posix() == "../cache/weather/52.37/4.89"


async def test_explicit_place_missing_from_cache(paths, meteo):
    with pytest.raises(RefreshError, match="tidewater-location refresh 8.8.8.8"):
        await refresh(paths, SETTINGS, ip="8.8.8.8", client=meteo.client())
    with pytest.raises(RefreshError, match="tidewater-location grab new york"):
        await refresh(paths, SETTINGS, named=Key("us", "new-york"), client=meteo.client())
    assert meteo.requests == []


async def test_failure_leaves_directory_alone(paths, meteo, frozen):
    set_location(paths)
    directory = await refresh(paths, SETTINGS, client=meteo.client())
    before = {p: p.read_bytes() for p in directory.rglob("*") if p.is_file()}
    meteo.answer = httpx.Response(503, json={"error": True, "reason": "overloaded"})
    with pytest.raises(ProviderError):
        await refresh(paths, SETTINGS, client=meteo.client())
    assert {p: p.read_bytes() for p in directory.rglob("*") if p.is_file()} == before


def test_input_changed(paths):
    assert not input_changed(paths)  # no std/location
    set_location(paths)
    assert input_changed(paths)  # no std/weather
    point_link(paths.weather_link, paths.weather_dir("52.37", "4.89"))
    assert not input_changed(paths)
    set_location(paths, location(lat=52.3741, lon=4.8902))  # same cell
    assert not input_changed(paths)
    set_location(paths, location(lat=52.40, lon=4.89))
    assert input_changed(paths)


# cli


def invoke(tmp_path, *args):
    return CliRunner().invoke(app, ["--root", str(tmp_path), *args])


def test_cli_negative_coordinates(tmp_path, mock_http):
    result = invoke(tmp_path, "refresh", "-33.87", "151.21")
    assert result.exit_code == 0, result.output
    assert (tmp_path / "cache/weather/-33.87/151.21/meta").is_file()
    assert not (tmp_path / "std" / "weather").exists()


@pytest.mark.parametrize(
    "args",
    [
        ["1", "2", "--ip", "8.8.8.8"],
        ["--ip", "8.8.8.8", "--named", "nl/amsterdam"],
        ["1"],
        ["1", "2", "3"],
        ["north", "east"],
        ["91", "0"],
        ["--ip", "nope"],
        ["--named", "../x"],
        ["--bogus"],
    ],
)
def test_cli_usage_errors(tmp_path, args):
    assert invoke(tmp_path, "refresh", *args).exit_code == 2


def test_cli_missing_cache_names_command(tmp_path):
    result = invoke(tmp_path, "refresh", "--named", "nl/amsterdam")
    assert result.exit_code == 1
    assert "tidewater-location grab amsterdam" in result.stderr


# daemon and monitor, with real watches


async def wait_for(condition, timeout=3.0):
    for _ in range(int(timeout / 0.05)):
        if condition():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("condition not met")


async def test_daemon(paths, mock_http):
    from tidewater.core.monitor import watch

    config = Config(weather=SETTINGS)
    set_location(paths, location(source="public-ip", ip="203.0.113.7"), Key("nl", "ip"))
    meta_changes = []

    async def count_meta():
        async for _ in watch(paths.weather_link / "meta"):
            meta_changes.append(1)

    counter = asyncio.create_task(count_meta())
    task = asyncio.create_task(Loop(setup(Context(paths, config), None)).run())
    try:
        await wait_for(lambda: len(mock_http.requests) == 1 and paths.weather_link.exists())
        await asyncio.sleep(0.5)
        assert len(meta_changes) == 1

        # An ip change within the same rounded cell: no refresh.
        set_location(paths, location(lat=52.3741, source="public-ip", ip="203.0.113.8"),
                     Key("nl", "ip"))  # fmt: skip
        await asyncio.sleep(0.8)
        assert len(mock_http.requests) == 1

        # `set` to another place: one refresh, std/weather repointed.
        write_json(paths.location_manual_file("us", "new-york"), location(lat=40.71, lon=-74.01))
        point_link(paths.location_link, paths.location_manual_file("us", "new-york"))
        await wait_for(lambda: os.readlink(paths.weather_link).endswith("40.71/-74.01"))
        await asyncio.sleep(0.5)
        assert len(mock_http.requests) == 2
        assert len(meta_changes) == 2

        # A re-grab that moved the place: one refresh.
        write_json(paths.location_manual_file("us", "new-york"), location(lat=40.75, lon=-74.01))
        await wait_for(lambda: os.readlink(paths.weather_link).endswith("40.75/-74.01"))
        await asyncio.sleep(0.5)
        assert len(mock_http.requests) == 3
        assert len(meta_changes) == 3
    finally:
        for t in (task, counter):
            t.cancel()
        await asyncio.gather(task, counter, return_exceptions=True)


@pytest.mark.live
async def test_live():
    async with http.client() as c:
        weather = await provider.fetch(
            c,
            27.71,
            85.32,
            forecast_days=7,
            history_days=7,
            location=None,
            age=datetime.now(UTC).replace(microsecond=0),
        )
    assert set(weather.files) == FILES
    assert len(weather.files["forecast/temp"].values) == 7 * 24
    assert len(weather.files["history/temp"].values) == 7 * 24
    assert len(weather.files["daily/temp_max"].values) == 8
