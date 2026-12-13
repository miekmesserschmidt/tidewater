import hashlib
import json
from datetime import date, datetime
from typing import Literal, Self

from pydantic import BaseModel, model_validator

from tidewater.core.color import Color


class CalendarData(BaseModel):
    """data: the calendar's definition. Exactly one of url, url_file and path."""

    name: str
    url: str | None = None
    url_file: str | None = None  # a file whose content is the URL; the URL is not stored
    path: str | None = None  # absolute path of a local .ics file
    color: Color | None = None
    origin: Literal["command", "config"]
    age: datetime  # when the definition was written

    @model_validator(mode="after")
    def one_source(self) -> Self:
        if sum(x is not None for x in (self.url, self.url_file, self.path)) != 1:
            raise ValueError("exactly one of url, url_file and path")
        return self


def definition_hash(data: CalendarData) -> str:
    """What the events were made from: the definition without its age."""
    fields = data.model_dump(mode="json", exclude={"age"})
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()[:16]


class Event(BaseModel):
    uid: str
    summary: str | None
    location: str | None
    description: str | None
    all_day: bool
    start: datetime | date  # UTC datetime; a local date when all_day
    end: datetime | date  # exclusive, as in iCalendar
    recurring: bool  # an occurrence of a recurring event
    status: Literal["confirmed", "tentative", "cancelled"] | None


class Events(BaseModel):
    """events: the events overlapping the window, sorted by start."""

    name: str
    color: Color | None
    window_start: datetime  # UTC
    window_end: datetime
    events: list[Event]
    definition: str  # definition_hash of the data the events were made from
    age: datetime
