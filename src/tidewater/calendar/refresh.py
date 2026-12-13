import asyncio
import logging
import os
import re
import secrets
import shutil
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from pydantic import ValidationError

from tidewater.calendar import provider
from tidewater.calendar.schema import CalendarData, Events, definition_hash
from tidewater.core import http
from tidewater.core.config import CalendarSettings, CalendarSourceSettings
from tidewater.core.errors import RefreshError
from tidewater.core.files import is_temp_name, now, point_link, read_json, temp_name, write_json
from tidewater.core.paths import Paths

log = logging.getLogger(__name__)

NAME = re.compile(r"^[a-z0-9-]+$")


def _data_file(paths: Paths, name: str) -> Path:
    return paths.calendar_dir(name) / "data"


def _read_data(paths: Paths, name: str) -> CalendarData | None:
    try:
        return read_json(_data_file(paths, name), CalendarData)
    except RefreshError:
        return None


def calendars(paths: Paths) -> list[CalendarData]:
    """The calendars on disk, by name."""
    try:
        names = sorted(
            entry.name
            for entry in paths.calendars_dir.iterdir()
            if entry.is_dir() and not is_temp_name(entry.name)
        )
    except FileNotFoundError:
        return []
    return [d for d in (_read_data(paths, n) for n in names) if d is not None]


def _from_config(source: CalendarSourceSettings, age: datetime) -> CalendarData:
    return CalendarData(
        name=source.name,
        url=source.url,
        url_file=source.url_file,
        path=source.path,
        color=source.color,
        origin="config",
        age=age,
    )


def _remove_dir(directory: Path) -> None:
    """Rename out of sight first (atomic), then delete: readers never see half of it."""
    hidden = directory.with_name(f".{directory.name}.{secrets.token_hex(4)}.tmp")
    os.rename(directory, hidden)
    shutil.rmtree(hidden)


def _ensure_link(paths: Paths) -> None:
    paths.calendars_dir.mkdir(parents=True, exist_ok=True)
    point_link(paths.calendars_link, paths.calendars_dir)


def sync_config(paths: Paths, settings: CalendarSettings, at: datetime) -> None:
    """Write `data` of configured calendars that changed; remove ones no longer configured."""
    for source in settings.source:
        wanted = _from_config(source, at)
        current = _read_data(paths, source.name)
        if current is None or definition_hash(current) != definition_hash(wanted):
            write_json(_data_file(paths, source.name), wanted)
    configured = {s.name for s in settings.source}
    for data in calendars(paths):
        if data.origin == "config" and data.name not in configured:
            _remove_dir(paths.calendar_dir(data.name))


def _refuse_config(settings: CalendarSettings, name: str) -> None:
    if settings.get(name) is not None:
        raise RefreshError(f"calendar {name} is defined in config.toml; change it there")


def set_calendar(
    paths: Paths,
    settings: CalendarSettings,
    name: str,
    source: str | None = None,
    color: str | None = None,
) -> CalendarData:
    """Define or change a calendar; fetches nothing."""
    if not NAME.match(name):
        raise RefreshError(f"{name!r} is not a calendar name (lower case, digits and '-')")
    _refuse_config(settings, name)
    existing = _read_data(paths, name)
    fields: dict[str, str | None]
    if source is None:
        if existing is None:
            raise RefreshError(f"calendar {name} does not exist yet: give its URL or file")
        fields = {"url": existing.url, "url_file": existing.url_file, "path": existing.path}
    elif re.match(r"^(https?|webcal)://", source):
        fields = {"url": re.sub(r"^webcal://", "https://", source)}
    else:
        path = Path(source).expanduser().resolve()
        if not path.is_file() or not os.access(path, os.R_OK):
            raise RefreshError(f"{source} is not a readable file")
        fields = {"path": str(path)}
    try:
        data = CalendarData(
            name=name,
            color=color if color is not None else (existing.color if existing else None),
            origin="command",
            age=now(),
            **fields,
        )
    except ValidationError as e:
        raise RefreshError(f"calendar {name}: {e.errors()[0]['msg']}") from None
    write_json(_data_file(paths, name), data)
    _ensure_link(paths)
    return data


def remove(paths: Paths, settings: CalendarSettings, name: str) -> None:
    _refuse_config(settings, name)
    if _read_data(paths, name) is None:
        raise RefreshError(f"no calendar named {name}")
    _remove_dir(paths.calendar_dir(name))


def shorten(url: str) -> str:
    """Scheme, host and last path segment: private URLs carry a secret in the middle."""
    parts = urlsplit(url)
    last = parts.path.rstrip("/").rsplit("/", 1)[-1]
    return (
        f"{parts.scheme}://{parts.netloc}/…/{last}"
        if last
        else f"{parts.scheme}://{parts.netloc}/…"
    )


def describe(data: CalendarData) -> str:
    if data.url is not None:
        return shorten(data.url)
    if data.url_file is not None:
        return f"url-file {data.url_file}"
    return str(data.path)


def list_calendars(paths: Paths, settings: CalendarSettings) -> list[CalendarData]:
    """On disk, with the config's definitions taking precedence (also before a refresh)."""
    found = {d.name: d for d in calendars(paths) if d.origin == "command"}
    at = now()
    for source in settings.source:
        found[source.name] = _from_config(source, at)
    return [found[name] for name in sorted(found)]


async def refresh(
    paths: Paths,
    settings: CalendarSettings,
    name: str | None = None,
    *,
    client: httpx.AsyncClient | None = None,
    at: datetime | None = None,
) -> list[str]:
    """Fetch and expand every calendar (or `name`); returns the names refreshed."""
    at = at or now()
    sync_config(paths, settings, at)
    _ensure_link(paths)
    chosen = calendars(paths)
    if name is not None:
        chosen = [d for d in chosen if d.name == name]
        if not chosen:
            raise RefreshError(f"no calendar named {name}")
    if not chosen:
        return []

    async with http.session(client) as c:
        fetched = await asyncio.gather(
            *(provider.source_bytes(d, c) for d in chosen), return_exceptions=True
        )
    zone = provider.local_timezone()
    start, end = provider.window(at, settings.past_days, settings.future_days, zone)
    errors: list[str] = []
    done: list[tuple[CalendarData, bytes, Events]] = []
    for data, result in zip(chosen, fetched, strict=True):
        if isinstance(result, asyncio.CancelledError):
            raise result
        if isinstance(result, BaseException):
            errors.append(str(result) if isinstance(result, RefreshError) else repr(result))
            continue
        try:
            events = provider.parse(result, data.name, start, end, zone)
        except RefreshError as e:
            errors.append(str(e))
            continue
        done.append((data, result, Events(
            name=data.name, color=data.color, window_start=start, window_end=end,
            events=events, definition=definition_hash(data), age=at,
        )))  # fmt: skip

    # From here on there is no await (core/daemon.py): the writes are not split by a shutdown.
    for data, raw, events in done:
        directory = paths.calendar_dir(data.name)
        _write_bytes(directory / "ics", raw)
        write_json(directory / "events", events)
    if errors:
        raise RefreshError("; ".join(errors))
    return [data.name for data, _, _ in done]


def _write_bytes(path: Path, content: bytes) -> None:
    """Atomic like write_json, for the raw ics."""
    tmp = temp_name(path)
    try:
        with open(tmp, "wb") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def input_changed(paths: Paths, settings: CalendarSettings) -> bool:
    """A definition changed since its events were made, or the config and disk differ."""
    on_disk = {d.name: d for d in calendars(paths)}
    for source in settings.source:
        current = on_disk.get(source.name)
        if current is None or definition_hash(current) != definition_hash(
            _from_config(source, now())
        ):
            return True
    configured = {s.name for s in settings.source}
    if any(d.origin == "config" and d.name not in configured for d in on_disk.values()):
        return True
    for data in on_disk.values():
        try:
            events = read_json(paths.calendar_dir(data.name) / "events", Events)
        except RefreshError:
            return True
        if events.definition != definition_hash(data):
            return True
    return False
