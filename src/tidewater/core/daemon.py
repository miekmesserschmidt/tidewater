"""The daemon loop of §3.2.

A refresh function fetches first and writes last, with no `await` between its
first write and its last. Cancellation only happens at an `await`, so a
shutdown during the fetch stops the refresh, and a shutdown that arrives once
writing has started takes effect after the last write.
"""

import asyncio
import logging
import signal
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from tidewater.core.errors import RefreshError

RETRY = 60.0

log = logging.getLogger(__name__)

type Sleep = Callable[[float], Awaitable[object]]


@dataclass(frozen=True)
class Daemon:
    refresh: Callable[[], Awaitable[object]]
    cadence: int  # minutes; 0 = no timer
    watch: Path | None = None
    input_changed: Callable[[], bool] | None = None


async def _attempt(refresh: Callable[[], Awaitable[object]]) -> bool:
    try:
        await refresh()
    except asyncio.CancelledError:
        raise
    except Exception as e:
        # A RefreshError has a reason meant for humans; anything else is a bug.
        if isinstance(e, RefreshError):
            log.error("refresh failed: %s; retrying in 1 minute", e)
        else:
            log.exception("refresh failed; retrying in 1 minute")
        return False
    return True


class Loop:
    """Refresh on start, on the timer, and on `trigger()`; runs until cancelled.

    Every trigger only sets one flag. Triggers that arrive during a refresh
    set it again and cause exactly one follow-up run; refreshes never overlap.
    """

    def __init__(self, daemon: Daemon, *, sleep: Sleep = asyncio.sleep) -> None:
        self.daemon = daemon
        self.sleep = sleep
        self.wanted = asyncio.Event()

    def trigger(self) -> None:
        self.wanted.set()

    async def _after(self, delay: float) -> None:
        await self.sleep(delay)
        self.trigger()

    async def run(self) -> None:
        self.trigger()
        timer: asyncio.Task[None] | None = None
        try:
            while True:
                await self.wanted.wait()
                self.wanted.clear()
                if timer is not None:
                    timer.cancel()
                    timer = None
                if await _attempt(self.daemon.refresh):
                    delay = self.daemon.cadence * 60.0 if self.daemon.cadence else None
                else:
                    delay = RETRY
                if delay is not None:
                    timer = asyncio.create_task(self._after(delay))
        finally:
            if timer is not None:
                timer.cancel()


async def serve(daemon: Daemon) -> None:
    """Run the loop until SIGTERM or SIGINT."""
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    assert task is not None
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, task.cancel)
    minutes = daemon.cadence
    log.info(
        "started; %s",
        f"refresh every {minutes} minute{'s' * (minutes != 1)}" if minutes else "timer off",
    )
    try:
        await Loop(daemon).run()
    except asyncio.CancelledError:
        log.info("stopped")
    finally:
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.remove_signal_handler(sig)
