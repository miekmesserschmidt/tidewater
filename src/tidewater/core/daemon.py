"""The daemon loop of §3.2.

A refresh function fetches first and writes last, with no `await` between its
first write and its last. Cancellation only happens at an `await`, so a
shutdown during the fetch stops the refresh, and a shutdown that arrives once
writing has started takes effect after the last write.
"""

import asyncio
import logging
import signal
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from tidewater.core.errors import InputMissingError, RefreshError
from tidewater.core.monitor import watch

RETRY = 60.0

log = logging.getLogger(__name__)

type Sleep = Callable[[float], Awaitable[object]]


@dataclass(frozen=True)
class Daemon:
    refresh: Callable[[], Awaitable[object]]
    cadence: int  # minutes; 0 = no timer
    watch: tuple[Path, ...] = ()  # endpoints; a change of any is checked with input_changed
    input_changed: Callable[[], bool] | None = None


type Outcome = Literal["done", "failed", "waiting"]


async def _attempt(refresh: Callable[[], Awaitable[object]]) -> Outcome:
    try:
        await refresh()
    except asyncio.CancelledError:
        raise
    except InputMissingError:
        raise
    except Exception as e:
        # A RefreshError has a reason meant for humans; anything else is a bug.
        if isinstance(e, RefreshError):
            log.error("refresh failed: %s; retrying in 1 minute", e)
        else:
            log.exception("refresh failed; retrying in 1 minute")
        return "failed"
    return "done"


class Loop:
    """Refresh on start, on the timer, and on `trigger()`; runs until cancelled.

    Every trigger only sets one flag. Triggers that arrive during a refresh
    set it again and cause exactly one follow-up run; refreshes never overlap.
    """

    def __init__(self, daemon: Daemon, *, sleep: Sleep = asyncio.sleep) -> None:
        self.daemon = daemon
        self.sleep = sleep
        self.wanted = asyncio.Event()
        self.waiting_for: str | None = None  # the missing input last logged

    def trigger(self) -> None:
        self.wanted.set()

    async def _after(self, delay: float) -> None:
        await self.sleep(delay)
        self.trigger()

    async def _watch(self, endpoint: Path) -> None:
        """Trigger a refresh when the watched endpoint changes and the input changed.

        A missing endpoint is not an error: `watch` waits for it to appear.
        """
        async for _ in watch(endpoint):
            try:
                changed = self.daemon.input_changed is None or self.daemon.input_changed()
            except Exception:
                log.exception("checking %s failed", endpoint)
                continue
            if changed:
                log.info("%s changed; refreshing", endpoint)
                self.trigger()

    async def run(self) -> None:
        self.trigger()
        timer: asyncio.Task[None] | None = None
        watchers = [asyncio.create_task(self._watch(endpoint)) for endpoint in self.daemon.watch]
        try:
            while True:
                await self.wanted.wait()
                self.wanted.clear()
                if timer is not None:
                    timer.cancel()
                    timer = None
                try:
                    outcome = await _attempt(self.daemon.refresh)
                    self.waiting_for = None
                except InputMissingError as e:
                    # Logged once; the watch refreshes when the input appears.
                    if str(e) != self.waiting_for:
                        log.info("waiting: %s", e)
                        self.waiting_for = str(e)
                    outcome = "waiting"
                if outcome == "failed":
                    delay = RETRY
                else:
                    delay = self.daemon.cadence * 60.0 if self.daemon.cadence else None
                if delay is not None:
                    timer = asyncio.create_task(self._after(delay))
        finally:
            if timer is not None:
                timer.cancel()
            for watcher in watchers:
                watcher.cancel()
            await asyncio.gather(*watchers, return_exceptions=True)


async def until_signal(work: Coroutine[Any, Any, object]) -> None:
    """Run `work` until it ends or SIGTERM/SIGINT arrives; a signal is a clean stop."""
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    assert task is not None
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, task.cancel)
    try:
        await work
    except asyncio.CancelledError:
        pass
    finally:
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.remove_signal_handler(sig)


async def serve(daemon: Daemon) -> None:
    """Run the loop until SIGTERM or SIGINT."""
    minutes = daemon.cadence
    log.info(
        "started; %s%s",
        f"refresh every {minutes} minute{'s' * (minutes != 1)}" if minutes else "timer off",
        f"; watching {', '.join(map(str, daemon.watch))}" if daemon.watch else "",
    )
    await until_signal(Loop(daemon).run())
    log.info("stopped")
