"""Helpers shared by the tests. Importable because pytest puts tests/ on the path."""

import asyncio
from datetime import UTC, datetime, timedelta


async def settle(rounds: int = 50) -> None:
    """Let ready tasks run until the event loop has nothing left to do."""
    for _ in range(rounds):
        await asyncio.sleep(0)


class FakeClock:
    """A clock that only moves when a test advances it."""

    def __init__(self, start: datetime = datetime(2026, 12, 11, 9, 30, tzinfo=UTC)):
        self._now = start
        self._sleepers: list[tuple[datetime, asyncio.Future[None]]] = []

    def now(self) -> datetime:
        return self._now

    async def sleep_until(self, when: datetime) -> None:
        if when <= self._now:
            return
        sleeper = (when, asyncio.get_running_loop().create_future())
        self._sleepers.append(sleeper)
        try:
            await sleeper[1]
        finally:
            self._sleepers.remove(sleeper)

    async def advance(self, seconds: float) -> None:
        """Move time forward, wake every sleeper now due, and let them run."""
        self._now += timedelta(seconds=seconds)
        for when, future in self._sleepers:
            if when <= self._now and not future.done():
                future.set_result(None)
        await settle()
