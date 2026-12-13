import asyncio
import json
from ipaddress import IPv4Address
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from tidewater.core import http
from tidewater.core.daemon import Loop
from tidewater.core.errors import ProviderError, RefreshError
from tidewater.core.files import now, point_link, read_json, write_json
from tidewater.core.paths import Paths
from tidewater.location import provider
from tidewater.location.cli import app, setup
from tidewater.location.refresh import grab, input_changed, refresh, set_
from tidewater.location.schema import Key, Location, ip_name, parse_key, slug
from tidewater.public_ip.schema import PublicIp

FIXTURES = Path(__file__).parent / "fixtures"
V4 = "203.0.113.7"
V6 = "2001:db8::7"


def fixture(name):
    return json.loads((FIXTURES / name).read_text())


class Providers:
    """A fake of ipwho.is and Open-Meteo built from the recorded answers."""

    def __init__(self):
        self.ip_lookups = []
        self.searches = []

    def handle(self, request):
        host = request.url.host
        if host == "ipwho.is":
            ip = request.url.path.strip("/")
            self.ip_lookups.append(ip)
            if ip.startswith("10."):
                return httpx.Response(200, json=fixture("ipwhois-private.json"))
            return httpx.Response(200, json={**fixture("ipwhois-8.8.8.8.json"), "ip": ip})
        if host == "geocoding-api.open-meteo.com":
            name = request.url.params["name"]
            self.searches.append(name)
            file = {
                "amsterdam": "geocode-amsterdam.json",
                "springfield": "geocode-springfield.json",
                "new york": "geocode-new-york.json",
            }.get(name, "geocode-none.json")
            return httpx.Response(200, json=fixture(file))
        if host == "api.open-meteo.com":
            return httpx.Response(200, json=fixture("forecast-timezone.json"))
        raise AssertionError(f"unexpected request {request.url}")

    def client(self):
        return http.client(httpx.MockTransport(self.handle))


@pytest.fixture
def providers():
    return Providers()


@pytest.fixture
def mock_http(monkeypatch, providers):
    monkeypatch.setattr(http, "client", lambda real=http.client: real(
        httpx.MockTransport(providers.handle)))  # fmt: skip
    return providers


@pytest.fixture
def paths(tmp_path):
    return Paths(tmp_path / "root")


def set_public_ip(paths, ipv4=V4, ipv6=None):
    write_json(paths.public_ip_file, PublicIp(ipv4=ipv4, ipv6=ipv6, age=now()))
    point_link(paths.public_ip_link, paths.public_ip_file)


# keys


@pytest.mark.parametrize(
    "city, expected",
    [
        ("Amsterdam", "amsterdam"),
        ("New York", "new-york"),
        ("São Paulo", "sao-paulo"),
        ("'s-Hertogenbosch", "s-hertogenbosch"),
        ("Łódź", "lodz"),
        ("Straße", "strasse"),
        ("../x", "x"),
    ],
)
def test_slug(city, expected):
    assert slug(city) == expected


def test_parse_key():
    assert parse_key("nl/amsterdam") == Key("nl", "amsterdam")
    assert parse_key("NL/amsterdam") == Key("nl", "amsterdam")
    assert str(parse_key("us/new-york")) == "us/new-york"


@pytest.mark.parametrize(
    "text", ["../x", "nl/../x", "nl/x/y", "nl/Amsterdam", "nld/x", "nl/", "nl", "", "n1/x"]
)
def test_parse_key_rejects(text):
    with pytest.raises(ValueError):
        parse_key(text)


def test_ip_name():
    assert ip_name("2001:DB8:0::0007") == "2001:db8::7"
    with pytest.raises(ValueError):
        ip_name("../etc")


def test_ip_set_exactly_for_public_ip():
    common = dict(lat=1, lon=2, city=None, region=None, country=None, country_code=None,
                  timezone="UTC", age=now())  # fmt: skip
    Location(**common, source="public-ip", ip=V4)
    Location(**common, source="manual", ip=None)
    with pytest.raises(ValueError):
        Location(**common, source="public-ip", ip=None)
    with pytest.raises(ValueError):
        Location(**common, source="manual", ip=V4)


# provider


async def test_by_ip(providers):
    async with providers.client() as c:
        location = await provider.by_ip(c, "8.8.8.8")
    assert (location.city, location.region, location.country_code) == (
        "San Jose", "California", "US")  # fmt: skip
    assert location.timezone == "America/Los_Angeles"
    assert location.source == "public-ip"
    assert location.ip == IPv4Address("8.8.8.8")


async def test_by_ip_not_success(providers):
    async with providers.client() as c:
        with pytest.raises(ProviderError, match="Reserved range"):
            await provider.by_ip(c, "10.0.0.1")


async def test_by_name(providers):
    async with providers.client() as c:
        key, location = await provider.by_name(c, "amsterdam")
    assert key == Key("nl", "amsterdam")
    assert (location.city, location.region, location.country) == (
        "Amsterdam", "North Holland", "The Netherlands")  # fmt: skip
    assert location.timezone == "Europe/Amsterdam"
    assert location.source == "manual"
    assert location.ip is None


async def test_by_name_two_words(providers):
    async with providers.client() as c:
        key, location = await provider.by_name(c, "new york")
    assert key == Key("us", "new-york")
    assert providers.searches == ["new york"]


async def test_by_name_fallback_picks_region(providers):
    async with providers.client() as c:
        key, location = await provider.by_name(c, "springfield illinois")
    assert providers.searches == ["springfield illinois", "springfield"]
    assert key == Key("us", "springfield")
    assert location.region == "Illinois"


async def test_by_name_fallback_without_match_takes_first(providers):
    async with providers.client() as c:
        _, location = await provider.by_name(c, "springfield atlantis")
    assert location.region == "Missouri"


async def test_by_name_no_match(providers):
    async with providers.client() as c:
        with pytest.raises(ProviderError, match="no place found"):
            await provider.by_name(c, "xqzzyv")


async def test_by_name_without_country_code():
    answer = fixture("geocode-amsterdam.json")
    del answer["results"][0]["country_code"]
    transport = httpx.MockTransport(lambda r: httpx.Response(200, json=answer))
    async with http.client(transport) as c:
        with pytest.raises(ProviderError, match="no country code"):
            await provider.by_name(c, "amsterdam")


async def test_timezone_at(providers):
    async with providers.client() as c:
        assert await provider.timezone_at(c, 52.37, 4.89) == "Europe/Amsterdam"


# refresh


async def test_refresh_without_public_ip(paths, providers):
    with pytest.raises(RefreshError, match="tidewater-public-ip refresh"):
        await refresh(paths, client=providers.client())


async def test_refresh_default(paths, providers):
    set_public_ip(paths)
    await refresh(paths, client=providers.client())
    assert paths.location_ip_link.readlink().as_posix() == f"../cache/location/public-ip/{V4}"
    assert paths.location_link.readlink().as_posix() == "location-ip"
    assert read_json(paths.location_link, Location).ip == IPv4Address(V4)


async def test_refresh_v6_only(paths, providers):
    set_public_ip(paths, ipv4=None, ipv6=V6)
    await refresh(paths, client=providers.client())
    assert providers.ip_lookups == [V6]
    assert paths.location_ip_file(V6).is_file()


async def test_refresh_explicit_ip_fills_cache_only(paths, providers):
    set_public_ip(paths)
    await refresh(paths, client=providers.client())
    await refresh(paths, "8.8.8.8", client=providers.client())
    assert paths.location_ip_file("8.8.8.8").is_file()
    assert paths.location_ip_link.readlink().name == V4


async def test_explicit_ip_without_public_ip(paths, providers):
    await refresh(paths, "8.8.8.8", client=providers.client())
    assert not paths.location_link.exists()


async def test_refresh_failure_writes_nothing(paths, providers):
    set_public_ip(paths, ipv4="10.0.0.1")
    with pytest.raises(ProviderError):
        await refresh(paths, client=providers.client())
    assert not (paths.cache / "location").exists()
    assert not paths.location_link.is_symlink()


async def test_manual_choice_survives_ip_change(paths, providers):
    set_public_ip(paths)
    await refresh(paths, client=providers.client())
    await grab(paths, "amsterdam", client=providers.client())
    set_(paths, "nl/amsterdam")
    set_public_ip(paths, ipv4="198.51.100.1")
    await refresh(paths, client=providers.client())
    assert paths.location_ip_link.readlink().name == "198.51.100.1"
    assert read_json(paths.location_link, Location).city == "Amsterdam"
    set_(paths, "ip")
    assert read_json(paths.location_link, Location).ip == IPv4Address("198.51.100.1")


async def test_dangling_std_location_is_kept(paths, providers):
    point_link(paths.location_link, paths.location_manual_file("nl", "gone"))
    set_public_ip(paths)
    await refresh(paths, client=providers.client())
    assert paths.location_link.readlink().name == "gone"


# grab and set


async def test_grab_coordinates(paths, providers):
    key = await grab(paths, lat=52.37, lon=4.89, key=Key("nl", "home"), client=providers.client())
    location = read_json(paths.location_manual_file("nl", "home"), Location)
    assert key == Key("nl", "home")
    assert (location.lat, location.lon, location.country_code) == (52.37, 4.89, "NL")
    assert (location.city, location.region, location.country) == (None, None, None)
    assert location.timezone == "Europe/Amsterdam"


async def test_grab_does_not_touch_std(paths, providers):
    await grab(paths, "amsterdam", client=providers.client())
    assert not paths.std.exists()


def test_set_not_grabbed(paths):
    with pytest.raises(RefreshError, match="grab"):
        set_(paths, "nl/amsterdam")


# input changed


def test_input_changed(paths):
    assert not input_changed(paths)  # no std/public-ip
    set_public_ip(paths)
    assert input_changed(paths)  # no std/location-ip
    point_link(paths.location_ip_link, paths.location_ip_file(V4))
    assert not input_changed(paths)
    set_public_ip(paths, ipv4="198.51.100.1")
    assert input_changed(paths)


# cli


def invoke(tmp_path, *args):
    return CliRunner().invoke(app, ["--root", str(tmp_path), *args])


def test_cli_refresh_bad_ip(tmp_path):
    assert invoke(tmp_path, "refresh", "nope").exit_code == 2


def test_cli_refresh_without_public_ip(tmp_path, mock_http):
    result = invoke(tmp_path, "refresh")
    assert result.exit_code == 1
    assert "tidewater-public-ip refresh" in result.stderr


def test_cli_grab_prints_key(tmp_path, mock_http):
    result = invoke(tmp_path, "grab", "springfield", "illinois")
    assert result.exit_code == 0, result.output
    assert result.stdout == "us/springfield\n"


def test_cli_grab_negative_coordinates(tmp_path, mock_http):
    result = invoke(tmp_path, "grab", "--lat", "-33.87", "--lon", "151.21", "--as", "au/sydney")
    assert result.exit_code == 0, result.output
    assert result.stdout == "au/sydney\n"


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["amsterdam", "--lat", "1"],
        ["--lat", "1", "--lon", "2"],
        ["--lat", "1", "--lon", "2", "--as", "../etc"],
    ],
)
def test_cli_grab_usage_errors(tmp_path, args):
    assert invoke(tmp_path, "grab", *args).exit_code == 2


def test_cli_grab_no_match(tmp_path, mock_http):
    result = invoke(tmp_path, "grab", "xqzzyv")
    assert result.exit_code == 1
    assert "no place found" in result.stderr


def test_cli_set(tmp_path, mock_http):
    assert invoke(tmp_path, "set", "nl/amsterdam").exit_code == 1
    assert invoke(tmp_path, "set", "../../etc").exit_code == 2
    assert invoke(tmp_path, "grab", "amsterdam").exit_code == 0
    assert invoke(tmp_path, "set", "nl/amsterdam").exit_code == 0
    assert (tmp_path / "std" / "location").readlink().as_posix() == (
        "../cache/location/manual/nl/amsterdam")  # fmt: skip
    assert invoke(tmp_path, "set", "ip").exit_code == 0
    assert (tmp_path / "std" / "location").readlink().as_posix() == "location-ip"


# daemon, with real watches


async def wait_for(condition, timeout=3.0):
    for _ in range(int(timeout / 0.05)):
        if condition():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("condition not met")


async def test_daemon(paths, mock_http):
    from tidewater.core.cli import Context
    from tidewater.core.config import Config

    task = asyncio.create_task(Loop(setup(Context(paths, Config()), None)).run())
    try:
        await asyncio.sleep(0.3)
        assert mock_http.ip_lookups == []  # started before std/public-ip: waits
        set_public_ip(paths)
        await wait_for(lambda: paths.location_link.exists())
        assert mock_http.ip_lookups == [V4]

        set_public_ip(paths)  # rewritten, same ip
        await asyncio.sleep(0.8)
        assert mock_http.ip_lookups == [V4]

        set_public_ip(paths, ipv4="198.51.100.1")
        await wait_for(lambda: paths.location_ip_link.readlink().name == "198.51.100.1")
        await asyncio.sleep(0.5)
        assert mock_http.ip_lookups == [V4, "198.51.100.1"]
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.live
async def test_live():
    async with http.client() as c:
        key, _ = await provider.by_name(c, "springfield illinois")
        assert key == Key("us", "springfield")
        assert (await provider.by_ip(c, "8.8.8.8")).country_code == "US"
        assert await provider.timezone_at(c, 52.37, 4.89) == "Europe/Amsterdam"
