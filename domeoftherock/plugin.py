"""What a plugin is and what the daemon gives it (design 1.5)."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Any, Protocol

import httpx

from domeoftherock.events import Bus, Event, EventType
from domeoftherock.tree import RelPath, Tree, normalize


class Plugin(Protocol):
    name: str

    async def run(self, ctx: "Context") -> None:
        """Handle `ctx.inbox()` until cancelled. Raising restarts the plugin."""


class Clock(Protocol):
    def now(self) -> datetime: ...

    async def sleep_until(self, when: datetime) -> None: ...


class SystemClock:
    """Wall-clock time in UTC."""

    # asyncio sleeps on the monotonic clock, which stops while the machine is
    # suspended. Sleeping in steps and re-reading the wall clock keeps timers such
    # as local midnight on time after a resume.
    STEP = 60.0

    def now(self) -> datetime:
        return datetime.now(UTC)

    async def sleep_until(self, when: datetime) -> None:
        while (remaining := (when - self.now()).total_seconds()) > 0:
            await asyncio.sleep(min(remaining, self.STEP))


@dataclass(eq=False)
class Command:
    """A request from the CLI to one plugin (design 1.7)."""

    name: str
    args: dict[str, Any] = field(default_factory=dict)
    result: asyncio.Future[dict[str, Any]] = field(
        default_factory=lambda: asyncio.get_running_loop().create_future(), repr=False
    )

    @property
    def replied(self) -> bool:
        return self.result.done()

    def reply(self, ok: bool = True, **fields: Any) -> None:
        """Answer the command. Must be called exactly once."""
        if self.replied:
            raise RuntimeError(f"command {self.name!r} was already replied to")
        self.result.set_result({"ok": ok, **fields})


class Context:
    """What the daemon gives a plugin. A new one is made each time it starts.

    The tree calls take root-relative paths, may only change files under the
    plugin's own data/{name}/, and emit an event only when something changed.
    """

    def __init__(
        self,
        name: str,
        *,
        queue: asyncio.Queue[Any],
        tree: Tree,
        bus: Bus,
        clock: Clock,
        http: httpx.AsyncClient,
        config: dict[str, Any],
    ) -> None:
        self.name = name
        self.root = tree.root
        self.clock = clock
        self.http = http
        self.config = config
        self._queue = queue
        self._tree = tree
        self._bus = bus
        self._held: list[Command] = []

    async def inbox(self) -> AsyncIterator[Any]:
        """Bus events, commands for this plugin and posted messages, in arrival order."""
        while True:
            message = await self._queue.get()
            if isinstance(message, Command):
                self._held = [c for c in self._held if not c.replied]
                self._held.append(message)
            yield message

    def post(self, message: Any) -> None:
        """Add a message of the plugin's own, such as a timer firing, to its inbox."""
        self._queue.put_nowait(message)

    def publish(self, path: RelPath, data: dict[str, Any] | list[Any]) -> bool:
        key = self._own(path)
        return self._announce(self._tree.publish(key, data), EventType.CHANGED, key)

    def link(self, path: RelPath, target: RelPath) -> bool:
        key = self._own(path)
        return self._announce(self._tree.link(key, target), EventType.CHANGED, key)

    def remove(self, path: RelPath) -> bool:
        key = self._own(path)
        return self._announce(self._tree.remove(key), EventType.REMOVED, key)

    def adopt(self, path: RelPath) -> bool:
        """Announce a file another process wrote, if its content is new."""
        key = self._own(path)
        return self._announce(self._tree.adopt(key), EventType.CHANGED, key)

    def error(self, path: RelPath, message: str) -> None:
        """Report that updating `path` failed. Its previous content stays."""
        key = self._own(path)
        self._bus.emit(Event(self.name, EventType.ERROR, key, message=message))

    def fail_commands(self, message: str) -> None:
        """Answer every command not yet replied to with an error. Used by the host."""
        while not self._queue.empty():
            if isinstance(queued := self._queue.get_nowait(), Command):
                self._held.append(queued)
        for command in self._held:
            if not command.replied:
                command.reply(ok=False, errors=[message])
        self._held = []

    def _own(self, path: RelPath) -> str:
        key = normalize(path)
        parts = PurePosixPath(key).parts
        if len(parts) < 3 or parts[:2] != ("data", self.name):
            raise PermissionError(
                f"{self.name} may only change files under data/{self.name}/: {key}"
            )
        return key

    def _announce(self, changed: bool, type: EventType, key: str) -> bool:
        if changed:
            self._bus.emit(Event(self.name, type, key))
        return changed
