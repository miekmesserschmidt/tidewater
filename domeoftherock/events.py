"""Bus events (design 1.4)."""

import asyncio
import contextlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

log = logging.getLogger(__name__)


class EventType(StrEnum):
    CHANGED = "changed"
    REMOVED = "removed"
    STD_FALLBACK = "std.fallback"
    ERROR = "error"


@dataclass(frozen=True)
class Event:
    source: str
    type: EventType
    path: str
    target: str | None = None
    message: str | None = None
    ts: datetime | None = None  # set by Bus.emit

    def to_json(self) -> str:
        """The event as one line of JSON, without the newline."""
        fields: dict[str, Any] = {}
        if self.ts is not None:
            fields["ts"] = self.ts.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        fields |= {"source": self.source, "type": self.type, "path": self.path}
        if self.target is not None:
            fields["target"] = self.target
        if self.message is not None:
            fields["message"] = self.message
        return json.dumps(fields, ensure_ascii=False)


class Bus:
    """Delivers every event to every subscriber, all in the same order."""

    def __init__(self, now: Callable[[], datetime]) -> None:
        self._now = now
        self._subscribers: list[asyncio.Queue[Any]] = []
        self._taps: list[Callable[[Event], None]] = []

    def subscribe(self, queue: asyncio.Queue[Any]) -> None:
        self._subscribers.append(queue)

    def unsubscribe(self, queue: asyncio.Queue[Any]) -> None:
        with contextlib.suppress(ValueError):
            self._subscribers.remove(queue)

    def tap(self, handler: Callable[[Event], None]) -> None:
        """Call `handler` with each event at the moment it is emitted.

        For the core's std mirroring, which must see the tree exactly as the event
        left it. Events the handler emits are queued right behind the one it was
        given. An exception in the handler is logged, not raised to the emitter.
        """
        self._taps.append(handler)

    def emit(self, event: Event) -> Event:
        """Stamp `event` with the time and queue it for every subscriber.

        Queuing is synchronous, so events reach every subscriber in the order they
        were emitted.
        """
        event = replace(event, ts=self._now())
        log.debug("%s", event.to_json())
        for queue in self._subscribers:
            queue.put_nowait(event)
        for handler in self._taps:
            try:
                handler(event)
            except Exception:
                log.exception("bus tap failed on %s", event.to_json())
        return event
