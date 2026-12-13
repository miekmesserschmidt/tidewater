from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from tidewater.calendar import provider
from tidewater.calendar.schema import CalendarData
from tidewater.core import http
from tidewater.core.errors import ProviderError

FIXTURES = Path(__file__).parent / "fixtures" / "calendars"
NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)  # a Monday
AMS = ZoneInfo("Europe/Amsterdam")


@pytest.fixture(autouse=True)
def amsterdam(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Amsterdam")


def events(name="mixed", past=7, future=60):
    start, end = provider.window(NOW, past, future, AMS)
    return provider.parse((FIXTURES / f"{name}.ics").read_bytes(), name, start, end, AMS)


def by_summary(found, summary):
    return [e for e in found if e.summary == summary]


# provider


def test_local_timezone_from_tz():
    assert provider.local_timezone() == AMS


def test_window():
    start, end = provider.window(NOW, 7, 60, AMS)
    assert start == datetime(2026, 12, 6, 23, 0, tzinfo=UTC)  # 7 Dec 00:00 in Amsterdam
    assert end == datetime(2027, 2, 12, 23, 0, tzinfo=UTC)  # 13 Feb 00:00 in Amsterdam


def test_window_only_includes_overlapping_events():
    summaries = {e.summary for e in events()}
    assert "Long ago" not in summaries
    assert "Far ahead" not in summaries


def test_timed_event_in_utc():
    (dentist,) = by_summary(events(), "Dentist")
    assert (dentist.start, dentist.end) == (
        datetime(2026, 12, 15, 10, tzinfo=UTC), datetime(2026, 12, 15, 11, tzinfo=UTC))  # fmt: skip
    assert (dentist.location, dentist.all_day, dentist.recurring) == ("Main Street 1", False, False)
    assert dentist.uid == "dentist@test"


def test_all_day_keeps_dates():
    (christmas,) = by_summary(events(), "Christmas")
    assert christmas.all_day
    assert (christmas.start, christmas.end) == (date(2026, 12, 25), date(2026, 12, 26))


def test_recurrence_with_exdate_and_moved_occurrence():
    found = events()
    standups = by_summary(found, "Standup")
    starts = [e.start for e in standups]
    # Mondays 09:30 Amsterdam (08:30 UTC) from 7 Dec; 21 Dec excluded, 28 Dec moved.
    assert datetime(2026, 12, 7, 8, 30, tzinfo=UTC) in starts
    assert datetime(2026, 12, 21, 8, 30, tzinfo=UTC) not in starts
    assert datetime(2026, 12, 28, 8, 30, tzinfo=UTC) not in starts
    assert len(standups) == 7
    assert all(e.recurring for e in standups)
    (moved,) = by_summary(found, "Standup (moved)")
    assert moved.start == datetime(2026, 12, 29, 13, 0, tzinfo=UTC)
    assert moved.recurring


def test_other_zone_and_duration():
    (call,) = by_summary(events(), "Call New York")
    assert call.start == datetime(2026, 12, 16, 14, 0, tzinfo=UTC)
    assert call.end == datetime(2026, 12, 16, 14, 30, tzinfo=UTC)


def test_floating_time_is_local():
    (gym,) = by_summary(events(), "Gym")
    assert gym.start == datetime(2026, 12, 17, 17, 0, tzinfo=UTC)


def test_cancelled_status():
    (party,) = by_summary(events(), "Party")
    assert party.status == "cancelled"
    assert by_summary(events(), "Dentist")[0].status is None


def test_sorted_by_start():
    found = events()
    keys = [provider._sort_key(e, AMS) for e in found]
    assert keys == sorted(keys)


def test_all_day_event_before_the_window_east_of_utc():
    """5 Dec ends at the window's start (6 Dec 00:00 in Johannesburg, 5 Dec 22:00 UTC)."""
    zone = ZoneInfo("Africa/Johannesburg")
    ics = (
        b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\nBEGIN:VEVENT\r\nUID:a\r\n"
        b"DTSTAMP:20261201T000000Z\r\nDTSTART;VALUE=DATE:20261205\r\n"
        b"DTEND;VALUE=DATE:20261206\r\nSUMMARY:Dec 5\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    start, end = provider.window(datetime(2026, 12, 13, 12, tzinfo=UTC), 7, 60, zone)
    assert provider.parse(ics, "x", start, end, zone) == []
    start, end = provider.window(datetime(2026, 12, 12, 12, tzinfo=UTC), 7, 60, zone)
    assert [e.summary for e in provider.parse(ics, "x", start, end, zone)] == ["Dec 5"]


def test_garbage_is_provider_error():
    start, end = provider.window(NOW, 7, 60, AMS)
    with pytest.raises(ProviderError, match="calendar junk: not valid iCalendar"):
        provider.parse(b"<html>nope</html>", "junk", start, end, AMS)


def data(**source):
    return CalendarData(name="work", origin="command", age=NOW, **source)


SECRET = "https://calendar.example.com/private-abc123secret/basic.ics"


async def test_url_source():
    body = (FIXTURES / "mixed.ics").read_bytes()
    transport = httpx.MockTransport(lambda r: httpx.Response(200, content=body))
    async with http.client(transport) as c:
        assert await provider.source_bytes(data(url=SECRET), c) == body


async def test_url_error_does_not_leak_the_url():
    transport = httpx.MockTransport(lambda r: httpx.Response(404))
    async with http.client(transport) as c:
        with pytest.raises(ProviderError) as e:
            await provider.source_bytes(data(url=SECRET), c)
    assert str(e.value) == "calendar work: HTTP 404"


async def test_url_file_source(tmp_path):
    secret = tmp_path / "url"
    secret.write_text(SECRET + "\n")
    seen = []

    def handle(request):
        seen.append(str(request.url))
        return httpx.Response(200, content=b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n")

    async with http.client(httpx.MockTransport(handle)) as c:
        await provider.source_bytes(data(url_file=str(secret)), c)
    assert seen == [SECRET]


async def test_path_source_and_missing_file(tmp_path):
    async with http.client() as c:
        assert await provider.source_bytes(data(path=str(FIXTURES / "mixed.ics")), c)
        with pytest.raises(ProviderError, match="cannot read"):
            await provider.source_bytes(data(path=str(tmp_path / "missing.ics")), c)


# commands

import asyncio  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402

from typer.testing import CliRunner  # noqa: E402

from tidewater.calendar import refresh as cal  # noqa: E402
from tidewater.calendar.cli import app  # noqa: E402
from tidewater.calendar.schema import Events, definition_hash  # noqa: E402
from tidewater.core.config import CalendarSettings, CalendarSourceSettings, Config  # noqa: E402
from tidewater.core.errors import RefreshError  # noqa: E402
from tidewater.core.files import read_json  # noqa: E402
from tidewater.core.paths import Paths  # noqa: E402

HOLIDAYS_URL = "https://example.org/private-token-123/holidays.ics"


@pytest.fixture
def paths(tmp_path):
    return Paths(tmp_path / "root")


class Server:
    """Serves the fixtures by file name; counts requests."""

    def __init__(self):
        self.requests = []
        self.status = 200

    def handle(self, request):
        self.requests.append(str(request.url))
        if self.status != 200:
            return httpx.Response(self.status)
        name = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, content=(FIXTURES / name).read_bytes())

    def client(self):
        return http.client(httpx.MockTransport(self.handle))


@pytest.fixture
def server(monkeypatch):
    server = Server()
    real = http.client
    monkeypatch.setattr(http, "client", lambda: real(httpx.MockTransport(server.handle)))
    return server


NONE = CalendarSettings()


def events_of(paths, name):
    return read_json(paths.calendar_dir(name) / "events", Events)


async def test_set_and_refresh(paths, server):
    cal.set_calendar(paths, NONE, "work", str(FIXTURES / "mixed.ics"), "#4285f4")
    cal.set_calendar(paths, NONE, "holidays", HOLIDAYS_URL)
    assert os.readlink(paths.calendars_link) == "../cache/calendars"
    assert await cal.refresh(paths, NONE, at=NOW) == ["holidays", "work"]
    work = events_of(paths, "work")
    assert work.color == "#4285f4"
    assert {e.summary for e in work.events} >= {"Dentist", "Standup", "Christmas"}
    assert work.definition == definition_hash(cal._read_data(paths, "work"))
    assert [e.summary for e in events_of(paths, "holidays").events] == ["New Year"]
    raw = (paths.calendars_link / "work" / "ics").read_bytes()
    assert raw == (FIXTURES / "mixed.ics").read_bytes()


def test_set_without_source_keeps_it(paths):
    cal.set_calendar(paths, NONE, "work", HOLIDAYS_URL)
    cal.set_calendar(paths, NONE, "work", color="#ABCDEF")
    data = cal._read_data(paths, "work")
    assert (data.url, data.color) == (HOLIDAYS_URL, "#abcdef")
    with pytest.raises(RefreshError, match="does not exist yet"):
        cal.set_calendar(paths, NONE, "new")


def test_set_paths_and_urls(paths, tmp_path, monkeypatch):
    monkeypatch.chdir(FIXTURES)
    assert cal.set_calendar(paths, NONE, "a", "mixed.ics").path == str(FIXTURES / "mixed.ics")
    assert cal.set_calendar(paths, NONE, "b", "webcal://x.org/c.ics").url == "https://x.org/c.ics"
    with pytest.raises(RefreshError, match="not a readable file"):
        cal.set_calendar(paths, NONE, "c", str(tmp_path / "missing.ics"))
    with pytest.raises(RefreshError, match="not a calendar name"):
        cal.set_calendar(paths, NONE, "Work", HOLIDAYS_URL)


def test_rm(paths):
    cal.set_calendar(paths, NONE, "work", HOLIDAYS_URL)
    cal.remove(paths, NONE, "work")
    assert os.listdir(paths.calendars_dir) == []
    with pytest.raises(RefreshError, match="no calendar named work"):
        cal.remove(paths, NONE, "work")


def test_shorten():
    assert cal.shorten(HOLIDAYS_URL) == "https://example.org/…/holidays.ics"
    assert cal.shorten("https://example.org/") == "https://example.org/…"


async def test_one_failing_calendar(paths, server):
    cal.set_calendar(paths, NONE, "work", str(FIXTURES / "mixed.ics"))
    cal.set_calendar(paths, NONE, "holidays", HOLIDAYS_URL)
    await cal.refresh(paths, NONE, at=NOW)
    before = (paths.calendar_dir("holidays") / "events").read_bytes()
    server.status = 503
    with pytest.raises(RefreshError, match="calendar holidays: HTTP 503") as e:
        await cal.refresh(paths, NONE, at=datetime(2026, 12, 14, 10, tzinfo=UTC))
    assert "private-token" not in str(e.value)
    assert (paths.calendar_dir("holidays") / "events").read_bytes() == before
    assert events_of(paths, "work").age == datetime(2026, 12, 14, 10, tzinfo=UTC)


async def test_refresh_one(paths, server):
    cal.set_calendar(paths, NONE, "work", str(FIXTURES / "mixed.ics"))
    cal.set_calendar(paths, NONE, "holidays", HOLIDAYS_URL)
    assert await cal.refresh(paths, NONE, "work", at=NOW) == ["work"]
    assert server.requests == []
    assert not (paths.calendar_dir("holidays") / "events").exists()
    with pytest.raises(RefreshError, match="no calendar named nope"):
        await cal.refresh(paths, NONE, "nope", at=NOW)


async def test_no_calendars(paths):
    assert await cal.refresh(paths, NONE, at=NOW) == []


# config calendars


def config_calendars(tmp_path, *sources):
    return CalendarSettings(source=sources)


async def test_config_calendar_and_url_file(paths, server, tmp_path, caplog):
    secret = tmp_path / "url"
    secret.write_text(HOLIDAYS_URL)
    settings = CalendarSettings(source=(
        CalendarSourceSettings(name="holidays", url_file=str(secret), color="#e8710a"),
    ))  # fmt: skip
    await cal.refresh(paths, settings, at=NOW)
    assert server.requests == [HOLIDAYS_URL]
    data_text = (paths.calendar_dir("holidays") / "data").read_text()
    assert "private-token" not in data_text
    assert json.loads(data_text)["origin"] == "config"
    assert [d.name for d in cal.list_calendars(paths, settings)] == ["holidays"]
    assert cal.describe(cal.list_calendars(paths, settings)[0]) == f"url-file {secret}"
    assert "private-token" not in caplog.text
    # set and rm refuse it.
    with pytest.raises(RefreshError, match="defined in config.toml"):
        cal.set_calendar(paths, settings, "holidays", HOLIDAYS_URL)
    with pytest.raises(RefreshError, match="defined in config.toml"):
        cal.remove(paths, settings, "holidays")
    # Removed from the config: gone at the next refresh.
    await cal.refresh(paths, NONE, at=NOW)
    assert not paths.calendar_dir("holidays").exists()


async def test_config_change_is_written(paths, server):
    one = CalendarSettings(source=(CalendarSourceSettings(name="h", url=HOLIDAYS_URL),))
    two = CalendarSettings(source=(
        CalendarSourceSettings(name="h", url=HOLIDAYS_URL, color="#123456"),))  # fmt: skip
    await cal.refresh(paths, one, at=NOW)
    assert not cal.input_changed(paths, one)
    assert cal.input_changed(paths, two)
    await cal.refresh(paths, two, at=NOW)
    assert events_of(paths, "h").color == "#123456"
    assert not cal.input_changed(paths, two)


def test_input_changed(paths):
    assert not cal.input_changed(paths, NONE)
    cal.set_calendar(paths, NONE, "work", str(FIXTURES / "mixed.ics"))
    assert cal.input_changed(paths, NONE)  # no events yet
    asyncio.run(cal.refresh(paths, NONE, at=NOW))
    assert not cal.input_changed(paths, NONE)
    cal.set_calendar(paths, NONE, "work", color="#111111")
    assert cal.input_changed(paths, NONE)


# cli


def invoke(paths, *args):
    return CliRunner().invoke(app, ["--root", str(paths.root), *args])


def test_cli(paths, server):
    assert invoke(paths, "set", "work").exit_code == 2  # new, no source
    assert invoke(paths, "set", "Work", HOLIDAYS_URL).exit_code == 2
    assert invoke(paths, "set", "work", HOLIDAYS_URL, "--color", "blue").exit_code == 2
    assert invoke(paths, "set", "work", HOLIDAYS_URL, "--color", "#4285f4").exit_code == 0
    result = invoke(paths, "ls")
    assert result.stdout == "work\tcommand\t#4285f4\thttps://example.org/…/holidays.ics\n"
    assert invoke(paths, "refresh", "nope").exit_code == 2
    assert invoke(paths, "refresh").exit_code == 0
    assert invoke(paths, "rm", "work").exit_code == 0
    assert invoke(paths, "rm", "work").exit_code == 1


# daemon, with real watches


async def wait_for(condition, timeout=5.0):
    for _ in range(int(timeout / 0.05)):
        if condition():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("condition not met")


async def test_daemon(paths, server, caplog):
    from tidewater.calendar.cli import setup
    from tidewater.core.cli import Context
    from tidewater.core.daemon import Loop

    caplog.set_level("INFO")
    refreshes = []
    real = cal.refresh

    async def counting(*args, **kwargs):
        refreshes.append(1)
        return await real(*args, **kwargs)

    daemon = setup(Context(paths, Config()), None)
    daemon = type(daemon)(refresh=lambda: counting(paths, NONE), cadence=0,
                          watch=daemon.watch, input_changed=daemon.input_changed)  # fmt: skip
    task = asyncio.create_task(Loop(daemon).run())
    try:
        await asyncio.sleep(0.5)
        assert len(refreshes) == 1  # the start refresh, with no calendars
        assert "refresh failed" not in caplog.text

        cal.set_calendar(paths, NONE, "holidays", HOLIDAYS_URL)
        await wait_for(lambda: (paths.calendar_dir("holidays") / "events").exists())
        await asyncio.sleep(0.8)  # its own writes of ics and events: no refresh
        assert len(refreshes) == 2
        assert len(server.requests) == 1

        cal.set_calendar(paths, NONE, "holidays", color="#123456")
        await wait_for(lambda: events_of(paths, "holidays").color == "#123456")
        await asyncio.sleep(0.8)
        assert len(refreshes) == 3

        cal.remove(paths, NONE, "holidays")
        await asyncio.sleep(0.8)
        assert len(refreshes) == 3  # nothing left to fetch
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
