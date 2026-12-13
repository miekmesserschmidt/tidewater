"""The three daemons as real processes on one root, against a fake of the providers."""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fake_providers import IP_B, IP_C, Fake, calendar
from support import executable, png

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
    run.config = config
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
        if path.is_file() and not path.is_symlink() and path.name != "ics":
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


# wallpaper and colors

COMPUTER = Path(__file__).parent / "fixtures" / "computers" / "computer.py"


def add_profile(config, name, behaviour, active=True):
    command = json.dumps([sys.executable, str(COMPUTER), behaviour, "{image}"])
    with open(config, "a") as f:
        f.write(f'\n[[wallpaper-colors.profile]]\nname = "{name}"\ncommand = {command}\n'
                f"active = {str(active).lower()}\n")  # fmt: skip


def color_profile(root):
    try:
        return json.loads((root / "std" / "color-profile").read_text())
    except OSError:
        return None


def test_wallpaper_colors(tidewater, tmp_path):
    root = tidewater.root
    add_profile(tidewater.config, "dark", "dark")
    add_profile(tidewater.config, "light", "light", active=False)
    blue = png(tmp_path / "blue.png", (30, 60, 200))
    red = png(tmp_path / "red.png", (200, 30, 30))

    tidewater.start("wallpaper-colors")
    tidewater("wallpaper", "set", str(blue))
    wait_for(lambda: (color_profile(root) or {}).get("wallpaper") == str(blue))
    assert color_profile(root)["name"] == "dark"

    tidewater("wallpaper", "set", str(red))
    wait_for(lambda: (color_profile(root) or {}).get("wallpaper") == str(red))

    tidewater("wallpaper-colors", "profile", "set", "light")
    wait_for(lambda: (color_profile(root) or {}).get("name") == "light")
    assert color_profile(root)["mode"] == "light"
    assert "* light inactive" in tidewater("wallpaper-colors", "profile", "list")
    check_integrity(root)


def test_wallpaper_colors_sigterm_kills_computer(tidewater, tmp_path, monkeypatch):
    root = tidewater.root
    pid_file = tmp_path / "computer.pid"
    monkeypatch.setenv("COMPUTER_PID_FILE", str(pid_file))
    add_profile(tidewater.config, "slow", "hang")
    tidewater("wallpaper", "set", str(png(tmp_path / "blue.png", (30, 60, 200))))
    proc = tidewater.start("wallpaper-colors")
    wait_for(lambda: pid_file.exists() and pid_file.read_text())
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(5) == 0
    pid = int(pid_file.read_text())
    wait_for(lambda: not Path(f"/proc/{pid}").exists(), timeout=5)
    assert not (root / "cache" / "color-profile-of-wallpaper").exists()
    check_integrity(root)


# calendars


def calendar_events(root, name):
    try:
        return json.loads((root / "std" / "calendars" / name / "events").read_text())
    except OSError:
        return None


def test_calendars(fake, tidewater, tmp_path):
    root = tidewater.root
    local = tmp_path / "local.ics"
    local.write_bytes(calendar("local"))
    tidewater.start("calendar")
    tidewater("calendar", "set", "work", f"{fake.base}/calendars/work.ics", "--color", "#4285f4")
    tidewater("calendar", "set", "home", str(local))
    wait_for(lambda: calendar_events(root, "work") and calendar_events(root, "home"))
    work = calendar_events(root, "work")
    assert work["color"] == "#4285f4"
    assert {"work meeting", "work standup"} <= {e["summary"] for e in work["events"]}
    assert "local meeting" in {e["summary"] for e in calendar_events(root, "home")["events"]}
    assert "work\tcommand\t#4285f4\thttp://" in tidewater("calendar", "ls")

    tidewater("calendar", "rm", "home")
    wait_for(lambda: not (root / "cache" / "calendars" / "home").exists())
    check_integrity(root)


def test_calendar_sigterm_mid_refresh(fake, tidewater):
    root = tidewater.root
    tidewater("calendar", "set", "work", f"{fake.base}/calendars/work.ics")
    proc = tidewater.start("calendar")
    wait_for(lambda: fake.calendars >= 1)  # the fetch is under way (it takes 0.2 s)
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(5) == 0
    check_integrity(root)
