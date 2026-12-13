"""The three daemons as real processes on one root, against a fake of the providers."""

import json
import os
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from tidewater.core.files import is_temp_name

BIN = Path(sys.executable).parent
FIXTURES = Path(__file__).parent / "fixtures"
FIXTURE_NOW = 1797163200  # current.time of forecast-amsterdam.json: 2026-12-13T12:00Z

IP_A, IP_B, IP_C = "203.0.113.1", "203.0.113.2", "203.0.113.3"
PLACES = {
    IP_A: (-26.2023, 28.0436, "Johannesburg", "ZA", "Africa/Johannesburg"),
    IP_B: (37.3394, -121.8950, "San Jose", "US", "America/Los_Angeles"),
    IP_C: (10.0, 10.0, "Elsewhere", "NG", "Africa/Lagos"),
}


def shifted_forecast() -> dict:
    """The recorded forecast moved by whole days so that now falls inside it."""
    data = json.loads((FIXTURES / "forecast-amsterdam.json").read_text())
    shift = (int(time.time()) - FIXTURE_NOW) // 86400 * 86400
    data["current"]["time"] += shift
    data["hourly"]["time"] = [t + shift for t in data["hourly"]["time"]]
    for key in ("time", "sunrise", "sunset"):
        data["daily"][key] = [t + shift for t in data["daily"][key]]
    return data


class Fake:
    def __init__(self):
        self.ip = IP_A
        self.forecasts = 0
        self.forecast_started = threading.Event()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def send(self, status, body):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                url = urlparse(self.path)
                query = parse_qs(url.query)
                if url.path == "/ipv4":
                    return self.send(200, {"ip": fake.ip})
                if url.path == "/ipv6":
                    return self.send(503, {"message": "no ipv6 here"})
                if url.path.startswith("/ipwhois/"):
                    ip = url.path.removeprefix("/ipwhois/")
                    lat, lon, city, cc, tz = PLACES[ip]
                    return self.send(200, {
                        "ip": ip, "success": True, "latitude": lat, "longitude": lon,
                        "city": city, "region": None, "country": None, "country_code": cc,
                        "timezone": {"id": tz},
                    })  # fmt: skip
                if url.path == "/geocode" and query["name"] == ["amsterdam"]:
                    return self.send(
                        200, json.loads((FIXTURES / "geocode-amsterdam.json").read_text())
                    )
                if url.path == "/forecast":
                    fake.forecasts += 1
                    fake.forecast_started.set()
                    time.sleep(0.2)  # a fetch long enough to be interrupted
                    return self.send(200, shifted_forecast())
                self.send(404, {"error": True, "reason": f"unexpected {self.path}"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def env(self):
        return {
            "TIDEWATER_IPV4_URL": f"{self.base}/ipv4",
            "TIDEWATER_IPV6_URL": f"{self.base}/ipv6",
            "TIDEWATER_IPWHOIS_URL": f"{self.base}/ipwhois/",
            "TIDEWATER_GEOCODE_URL": f"{self.base}/geocode",
            "TIDEWATER_FORECAST_URL": f"{self.base}/forecast",
        }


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
            [BIN / f"tidewater-{name}", "--root", root, "--config", config, *args],
            capture_output=True, text=True, timeout=30,
        )  # fmt: skip
        assert result.returncode == 0, result.stderr
        return result.stdout

    def start(name):
        log = open(logs / name, "a")
        procs[name] = subprocess.Popen(
            [BIN / f"tidewater-{name}", "--root", root, "--config", config, "daemon"],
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
