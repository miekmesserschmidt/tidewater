"""iCalendar sources: fetch (URL, url-file) or read (path), then expand the window."""

import os
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
import icalendar
import recurring_ical_events

from tidewater.calendar.schema import CalendarData, Event
from tidewater.core.errors import ProviderError
from tidewater.core.http import get_bytes

STATUSES = {"CONFIRMED": "confirmed", "TENTATIVE": "tentative", "CANCELLED": "cancelled"}


def local_timezone() -> tzinfo:
    """The machine's zone, with its DST rules: $TZ, else /etc/localtime."""
    candidates = [os.environ.get("TZ", "").removeprefix(":")]
    try:
        target = os.readlink("/etc/localtime")
        candidates.append(target.split("zoneinfo/", 1)[1] if "zoneinfo/" in target else "")
    except OSError:
        pass
    for name in candidates:
        if name:
            try:
                return ZoneInfo(name)
            except ZoneInfoNotFoundError, ValueError:
                continue
    return datetime.now().astimezone().tzinfo or UTC


async def source_bytes(data: CalendarData, client: httpx.AsyncClient) -> bytes:
    """The raw iCalendar data. Errors name the calendar, never its URL."""
    label = f"calendar {data.name}"
    if data.path is not None:
        try:
            return Path(data.path).read_bytes()
        except OSError as e:
            raise ProviderError(f"{label}: cannot read {data.path}: {e.strerror}") from None
    url = data.url
    if data.url_file is not None:
        try:
            url = Path(data.url_file).read_text().strip()
        except OSError as e:
            raise ProviderError(
                f"{label}: cannot read url-file {data.url_file}: {e.strerror}"
            ) from None
    assert url is not None
    return await get_bytes(client, url, label)


def window(
    now: datetime, past_days: int, future_days: int, zone: tzinfo
) -> tuple[datetime, datetime]:
    """From the start of the day `past_days` before today to the end of the day
    `future_days` after it, local days; returned in UTC."""
    today = now.astimezone(zone).date()

    def midnight(day: date) -> datetime:
        return datetime.combine(day, time(0), zone).astimezone(UTC)

    return (
        midnight(today - timedelta(days=past_days)),
        midnight(today + timedelta(days=future_days + 1)),
    )


def _text(component: icalendar.cal.Component, key: str) -> str | None:
    value = component.get(key)
    return str(value) if value not in (None, "") else None


def _utc(value: datetime, zone: tzinfo) -> datetime:
    # A floating time (no zone) is the machine's local time.
    if value.tzinfo is None:
        value = value.replace(tzinfo=zone)
    return value.astimezone(UTC)


def _event(component: icalendar.cal.Component, zone: tzinfo, recurring: set[str]) -> Event:
    start = component.decoded("DTSTART")
    if "DTEND" in component:
        end = component.decoded("DTEND")
    elif "DURATION" in component:
        end = start + component.decoded("DURATION")
    else:
        end = start + timedelta(days=1) if not isinstance(start, datetime) else start
    all_day = not isinstance(start, datetime)
    if not all_day:
        start, end = _utc(start, zone), _utc(end, zone)  # type: ignore[arg-type]
    status = STATUSES.get(str(component.get("STATUS", "")).upper())
    return Event(
        uid=str(component.get("UID", "")),
        summary=_text(component, "SUMMARY"),
        location=_text(component, "LOCATION"),
        description=_text(component, "DESCRIPTION"),
        all_day=all_day,
        start=start,
        end=end,
        recurring=str(component.get("UID", "")) in recurring,
        status=status,  # type: ignore[arg-type]
    )


def _sort_key(event: Event, zone: tzinfo) -> datetime:
    start = event.start
    if isinstance(start, datetime):
        return start
    return datetime.combine(start, time(0), zone).astimezone(UTC)


def parse(ics: bytes, name: str, start: datetime, end: datetime, zone: tzinfo) -> list[Event]:
    """The events of `ics` overlapping [start, end), recurrences expanded, sorted by start."""
    try:
        calendar = icalendar.Calendar.from_ical(ics)
        # Occurrences all carry a RECURRENCE-ID and lose their RRULE, so which
        # events recur is read from the calendar itself.
        recurring = {
            str(c.get("UID", ""))
            for c in calendar.walk("VEVENT")
            if any(key in c for key in ("RRULE", "RDATE", "RECURRENCE-ID"))
        }
        # Bounds in local time: all-day events are local days, and UTC bounds
        # would let one end in the window east of UTC.
        occurrences = recurring_ical_events.of(calendar).between(
            start.astimezone(zone), end.astimezone(zone)
        )
        events = [_event(c, zone, recurring) for c in occurrences]
    except Exception as e:  # icalendar raises many kinds on bad input
        raise ProviderError(
            f"calendar {name}: not valid iCalendar data ({type(e).__name__})"
        ) from None
    return sorted(events, key=lambda e: _sort_key(e, zone))
