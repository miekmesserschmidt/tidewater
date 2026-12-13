"""The three daemons as real processes on one root, against a fake of the providers."""

import json
import os
import signal
import subprocess
import time

import pytest
from fake_providers import IP_B, IP_C, Fake
from support import executable

from tidewater.core.files import is_temp_name


@pytest.fixture
def fake(monkeypatch):
    fake = Fake()
    for name, value in fake.env().items():
        monkeypatch.setenv(name, value)
    yield fake
    fake.server.shutdown()


@pytest.fixture
def tidewater(tmp_path):
    root = tmp_path / "root"
    config = tmp_path / "config.toml"
    config.write_text("[weather]\nforecast-days = 2\nhistory-days = 2\n")
    procs = {}
    logs = tmp_path / "logs"
    logs.mkdir()

    def run(name, *args):
        result = subprocess.run(
            [executable(f"tidewater-{name}"), "--root", root, "--config", config, *args],
            capture_output=True, text=True, timeout=30,
        )  # fmt: skip
        assert result.returncode == 0, result.stderr
        return result.stdout

    def start(name):
        log = open(logs / name, "a")
        procs[name] = subprocess.Popen(
            [executable(f"tidewater-{name}"), "--root", root, "--config", config, "daemon"],
            stdout=log, stderr=log,
        )  # fmt: skip
        return procs[name]

    run.start = start
    run.root = root
    yield run
    for proc in procs.values():
        if proc.poll() is None:
            proc.terminate()
            proc.wait(5)
    for log in logs.iterdir():
        print(f"== {log.name}\n{log.read_text()}")


def wait_for(condition, timeout=15.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if condition():
                return
        except OSError:
            pass
        time.sleep(0.05)
    raise AssertionError("condition not met in time")


def weather_dir(root):
    return os.readlink(root / "std" / "weather")


def check_integrity(root):
    """No temporary file anywhere; every file is whole JSON; each weather
    directory holds one complete refresh (one `age`)."""
    for path in root.rglob("*"):
        assert not is_temp_name(path.name), path
        if path.is_file() and not path.is_symlink():
            json.loads(path.read_text())
    for meta in (root / "cache" / "weather").rglob("meta"):
        ages = {json.loads(p.read_text())["age"] for p in meta.parent.rglob("*") if p.is_file()}
        assert len(ages) == 1, (meta.parent, ages)


def test_chain(fake, tidewater):
    root = tidewater.root
    # Started in reverse order: each waits for its upstream.
    tidewater.start("weather")
    tidewater.start("location")
    time.sleep(0.5)
    tidewater.start("public-ip")
    wait_for(lambda: (root / "std" / "weather" / "meta").exists())
    for name in ("public-ip", "location-ip", "location", "weather"):
        assert (root / "std" / name).exists()
    assert weather_dir(root) == "../cache/weather/-26.20/28.04"

    # A new public ip moves std/weather.
    fake.ip = IP_B
    tidewater("public-ip", "refresh")
    wait_for(lambda: weather_dir(root) == "../cache/weather/37.34/-121.89")

    # A manual location moves it.
    assert tidewater("location", "grab", "amsterdam") == "nl/amsterdam\n"
    tidewater("location", "set", "nl/amsterdam")
    wait_for(lambda: weather_dir(root) == "../cache/weather/52.37/4.89")
    meta = json.loads((root / "std" / "weather" / "meta").read_text())
    assert meta["location"]["city"] == "Amsterdam"

    # A new public ip now leaves it alone.
    forecasts = fake.forecasts
    fake.ip = IP_C
    tidewater("public-ip", "refresh")
    wait_for(lambda: os.readlink(root / "std" / "location-ip").endswith(IP_C))
    time.sleep(1)
    assert weather_dir(root) == "../cache/weather/52.37/4.89"
    assert fake.forecasts == forecasts
    check_integrity(root)


@pytest.mark.parametrize("delay", [0.0, 0.1, 0.18, 0.2, 0.21, 0.22, 0.25, 0.4])
def test_sigterm_mid_refresh_leaves_whole_files(fake, tidewater, delay):
    """Stop the weather daemon at points around the end of its fetch, where
    the writes happen; the directory holds either the old or the new refresh."""
    root = tidewater.root
    tidewater("public-ip", "refresh")
    tidewater("location", "refresh")
    tidewater("weather", "refresh")
    time.sleep(1.1)  # the next refresh gets a different `age`
    fake.forecast_started.clear()
    proc = tidewater.start("weather")
    assert fake.forecast_started.wait(10)
    time.sleep(delay)
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(5) == 0
    check_integrity(root)
