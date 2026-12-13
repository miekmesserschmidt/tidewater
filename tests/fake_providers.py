"""A fake of the providers, serving the recorded answers in tests/fixtures.

Used by the end-to-end test, and run on its own by the NixOS VM test:

    python3 fake_providers.py PORT
"""

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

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


def calendar(name: str) -> bytes:
    """An ics around today: a meeting tomorrow at 10:00 UTC and a weekly standup."""
    today = time.gmtime()
    stamp = time.strftime("%Y%m%d", today)
    tomorrow = time.strftime("%Y%m%d", time.gmtime(time.time() + 86400))
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//tidewater fake//EN",
        "BEGIN:VEVENT", f"UID:meeting-{name}@fake", f"DTSTAMP:{stamp}T000000Z",
        f"DTSTART:{tomorrow}T100000Z", f"DTEND:{tomorrow}T110000Z",
        f"SUMMARY:{name} meeting", "END:VEVENT",
        "BEGIN:VEVENT", f"UID:standup-{name}@fake", f"DTSTAMP:{stamp}T000000Z",
        f"DTSTART:{stamp}T083000Z", f"DTEND:{stamp}T084500Z", "RRULE:FREQ=WEEKLY;COUNT=12",
        f"SUMMARY:{name} standup", "END:VEVENT",
        "END:VCALENDAR",
    ]  # fmt: skip
    return ("\r\n".join(lines) + "\r\n").encode()


class Fake:
    def __init__(self, port=0):
        self.ip = IP_A
        self.forecasts = 0
        self.calendars = 0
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
                if url.path.startswith("/calendars/") and url.path.endswith(".ics"):
                    fake.calendars += 1
                    time.sleep(0.2)  # a fetch long enough to be interrupted
                    body = calendar(url.path.removeprefix("/calendars/").removesuffix(".ics"))
                    self.send_response(200)
                    self.send_header("Content-Type", "text/calendar")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return None
                if url.path == "/forecast":
                    fake.forecasts += 1
                    fake.forecast_started.set()
                    time.sleep(0.2)  # a fetch long enough to be interrupted
                    return self.send(200, shifted_forecast())
                self.send(404, {"error": True, "reason": f"unexpected {self.path}"})

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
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


if __name__ == "__main__":
    fake = Fake(int(sys.argv[1]))
    print(f"serving on {fake.base}", flush=True)
    threading.Event().wait()
