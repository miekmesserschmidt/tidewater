import json
from ipaddress import IPv4Address, IPv6Address

import httpx
import pytest
from typer.testing import CliRunner

from tidewater.core import http
from tidewater.core.cli import Context
from tidewater.core.config import Config, PublicIpSettings
from tidewater.core.errors import ProviderError
from tidewater.core.paths import Paths
from tidewater.public_ip import provider
from tidewater.public_ip.cli import app, setup
from tidewater.public_ip.refresh import Carry, refresh

V4 = "203.0.113.7"
V6 = "2001:db8::7"


def ok(ip):
    return lambda request: httpx.Response(200, json={"ip": ip})


def fail(request):
    raise httpx.ConnectError("unreachable", request=request)


def timeout(request):
    raise httpx.ReadTimeout("timed out", request=request)


def garbage(request):
    return httpx.Response(200, text="<html>nope</html>")


def transport(v4, v6):
    def handle(request):
        assert request.url.params["format"] == "json"
        assert request.headers["user-agent"].startswith("tidewater/")
        return {"api.ipify.org": v4, "api6.ipify.org": v6}[request.url.host](request)

    return httpx.MockTransport(handle)


async def fetch(v4, v6):
    async with http.client(transport(v4, v6)) as client:
        return await provider.fetch(client)


async def test_both():
    result = await fetch(ok(V4), ok(V6))
    assert result.ipv4 == IPv4Address(V4)
    assert result.ipv6 == IPv6Address(V6)


async def test_v4_only():
    result = await fetch(ok(V4), fail)
    assert (result.ipv4, result.ipv6) == (IPv4Address(V4), None)


async def test_v6_only():
    result = await fetch(fail, ok(V6))
    assert (result.ipv4, result.ipv6) == (None, IPv6Address(V6))


async def test_wrong_family_from_api6():
    result = await fetch(ok(V4), ok(V4))
    assert (result.ipv4, result.ipv6) == (IPv4Address(V4), None)


@pytest.mark.parametrize("v4", [fail, timeout, garbage, lambda r: httpx.Response(503)])
async def test_neither(v4):
    with pytest.raises(ProviderError, match="no public ip"):
        await fetch(v4, fail)


# refresh


@pytest.fixture
def paths(tmp_path):
    return Paths(tmp_path / "root")


async def run_refresh(paths, v4, v6, carry=None):
    async with http.client(transport(v4, v6)) as client:
        return await refresh(paths, PublicIpSettings(), client=client, carry=carry)


async def test_refresh_writes_file_and_link(paths):
    await run_refresh(paths, ok(V4), ok(V6))
    data = json.loads(paths.public_ip_link.read_text())
    assert data["ipv4"] == V4
    assert data["ipv6"] == V6
    assert data["age"].endswith("Z")
    assert paths.public_ip_link.readlink().as_posix() == "../cache/public-ip"


async def test_failure_leaves_old_file(paths):
    await run_refresh(paths, ok(V4), fail)
    before = paths.public_ip_file.read_bytes()
    with pytest.raises(ProviderError):
        await run_refresh(paths, fail, fail)
    assert paths.public_ip_file.read_bytes() == before


# carry-over (daemon only)


async def test_carry_keeps_address_for_two_failures(paths):
    carry = Carry()
    await run_refresh(paths, ok(V4), ok(V6), carry)
    for _ in range(2):
        result = await run_refresh(paths, fail, ok(V6), carry)
        assert result.ipv4 == IPv4Address(V4)
    result = await run_refresh(paths, fail, ok(V6), carry)
    assert result.ipv4 is None
    assert json.loads(paths.public_ip_file.read_text())["ipv4"] is None


async def test_carry_success_resets_count(paths):
    carry = Carry()
    await run_refresh(paths, ok(V4), ok(V6), carry)
    for _ in range(2):
        await run_refresh(paths, fail, ok(V6), carry)
    await run_refresh(paths, ok(V4), ok(V6), carry)
    for _ in range(2):
        result = await run_refresh(paths, fail, ok(V6), carry)
        assert result.ipv4 == IPv4Address(V4)


async def test_carry_per_family(paths):
    carry = Carry()
    await run_refresh(paths, ok(V4), ok(V6), carry)
    result = await run_refresh(paths, ok(V4), fail, carry)
    assert (result.ipv4, result.ipv6) == (IPv4Address(V4), IPv6Address(V6))


async def test_carry_without_previous_file(paths):
    result = await run_refresh(paths, fail, ok(V6), Carry())
    assert result.ipv4 is None


async def test_no_carry_without_carry(paths):
    await run_refresh(paths, ok(V4), ok(V6))
    result = await run_refresh(paths, fail, ok(V6))
    assert result.ipv4 is None


async def test_carry_both_failing_still_fails(paths):
    carry = Carry()
    await run_refresh(paths, ok(V4), ok(V6), carry)
    with pytest.raises(ProviderError):
        await run_refresh(paths, fail, fail, carry)


# cli


@pytest.fixture
def mock_http(monkeypatch):
    real = http.client

    def use(v4, v6):
        monkeypatch.setattr(http, "client", lambda: real(transport(v4, v6)))

    return use


def test_cli_success(tmp_path, mock_http):
    mock_http(ok(V4), ok(V6))
    result = CliRunner().invoke(app, ["--root", str(tmp_path), "refresh"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "std" / "public-ip").exists()


def test_cli_failure(tmp_path, mock_http):
    mock_http(fail, fail)
    result = CliRunner().invoke(app, ["--root", str(tmp_path), "refresh"])
    assert result.exit_code == 1
    assert "no public ip" in result.stderr
    assert not (tmp_path / "cache" / "public-ip").exists()


def test_cli_argument_is_usage_error(tmp_path):
    result = CliRunner().invoke(app, ["--root", str(tmp_path), "refresh", "1.2.3.4"])
    assert result.exit_code == 2


def test_cli_bad_config(tmp_path):
    config = tmp_path / "c.toml"
    config.write_text("[public-ip]\nbogus = 1\n")
    result = CliRunner().invoke(app, ["--config", str(config), "refresh"])
    assert result.exit_code == 1
    assert "bogus" in result.stderr


def test_cli_root_from_config(tmp_path, mock_http):
    mock_http(ok(V4), ok(V6))
    config = tmp_path / "c.toml"
    config.write_text(f'root = "{tmp_path / "cfgroot"}"\n')
    result = CliRunner().invoke(app, ["--config", str(config), "refresh"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "cfgroot" / "std" / "public-ip").exists()


def test_daemon_cadence_precedence(tmp_path):
    c = Context(Paths(tmp_path), Config(public_ip=PublicIpSettings(refresh_cadence=5)))
    assert setup(c, None).cadence == 5
    assert setup(c, 1).cadence == 1
    assert setup(Context(Paths(tmp_path), Config()), None).cadence == 10


def test_daemon_negative_cadence_is_usage_error(tmp_path):
    result = CliRunner().invoke(app, ["--root", str(tmp_path), "daemon", "--refresh-cadence", "-1"])
    assert result.exit_code == 2


@pytest.mark.live
async def test_live():
    async with http.client() as client:
        result = await provider.fetch(client)
    assert result.ipv4 or result.ipv6
