import asyncio
import os
import signal

import pytest

from tidewater.core.daemon import Daemon, Loop, serve
from tidewater.core.errors import RefreshError


async def settle():
    for _ in range(20):
        await asyncio.sleep(0)


class Clock:
    """Fake time: `sleep` waits until `advance` moves past its deadline."""

    def __init__(self):
        self.now = 0.0
        self.sleepers = []

    async def sleep(self, delay):
        entry = (self.now + delay, asyncio.get_running_loop().create_future())
        self.sleepers.append(entry)
        try:
            await entry[1]
        finally:
            self.sleepers.remove(entry)

    async def advance(self, seconds):
        target = self.now + seconds
        while True:
            await settle()
            due = [s for s in self.sleepers if s[0] <= target and not s[1].done()]
            if not due:
                break
            deadline, future = min(due, key=lambda s: s[0])
            self.now = deadline
            future.set_result(None)
        self.now = target
        await settle()


class Refresh:
    """Records the time of each call; fails while `failures` > 0."""

    def __init__(self, clock, failures=0):
        self.clock = clock
        self.failures = failures
        self.calls = []

    async def __call__(self):
        self.calls.append(self.clock.now)
        if self.failures:
            self.failures -= 1
            raise RefreshError("provider down")


@pytest.fixture
async def start():
    tasks = []

    async def start(refresh, cadence, clock):
        loop = Loop(Daemon(refresh=refresh, cadence=cadence), sleep=clock.sleep)
        tasks.append(asyncio.create_task(loop.run()))
        await settle()
        return loop

    yield start
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def test_refresh_on_start_and_at_cadence(start):
    clock = Clock()
    refresh = Refresh(clock)
    await start(refresh, 10, clock)
    assert refresh.calls == [0]
    await clock.advance(25 * 60)
    assert refresh.calls == [0, 600, 1200]


async def test_cadence_0_never_fires(start):
    clock = Clock()
    refresh = Refresh(clock)
    await start(refresh, 0, clock)
    await clock.advance(24 * 3600)
    assert refresh.calls == [0]


async def test_retry_every_minute_then_back_to_cadence(start):
    clock = Clock()
    refresh = Refresh(clock, failures=3)
    await start(refresh, 10, clock)
    await clock.advance(20 * 60)
    assert refresh.calls == [0, 60, 120, 180, 780]


async def test_retry_with_cadence_0(start):
    clock = Clock()
    refresh = Refresh(clock, failures=1)
    await start(refresh, 0, clock)
    await clock.advance(3600)
    assert refresh.calls == [0, 60]


async def test_unexpected_error_is_retried(start):
    clock = Clock()
    calls = []

    async def refresh():
        calls.append(clock.now)
        if len(calls) == 1:
            raise KeyError("bug")

    await start(refresh, 0, clock)
    await clock.advance(120)
    assert calls == [0, 60]


async def test_triggers_during_refresh_merge(start):
    clock = Clock()
    release = asyncio.Event()
    calls = []

    async def refresh():
        calls.append(clock.now)
        await release.wait()

    loop = await start(refresh, 0, clock)
    for _ in range(3):
        loop.trigger()
    await settle()
    assert len(calls) == 1
    release.set()
    await settle()
    assert len(calls) == 2
    await settle()
    assert len(calls) == 2


async def test_trigger_restarts_timer(start):
    clock = Clock()
    refresh = Refresh(clock)
    loop = await start(refresh, 10, clock)
    await clock.advance(300)
    loop.trigger()
    await clock.advance(900)
    assert refresh.calls == [0, 300, 900]


# shutdown, with real signals


async def test_sigterm_during_fetch(tmp_path):
    fetching = asyncio.Event()

    async def refresh():
        fetching.set()
        await asyncio.Event().wait()  # a fetch that never ends
        (tmp_path / "written").touch()

    task = asyncio.create_task(serve(Daemon(refresh=refresh, cadence=0)))
    await fetching.wait()
    os.kill(os.getpid(), signal.SIGTERM)
    await asyncio.wait_for(task, 1)
    assert not (tmp_path / "written").exists()


async def test_sigterm_during_write_completes_the_write(tmp_path):
    async def refresh():
        await asyncio.sleep(0)  # the fetch
        (tmp_path / "first").touch()
        os.kill(os.getpid(), signal.SIGTERM)
        (tmp_path / "last").touch()

    await asyncio.wait_for(serve(Daemon(refresh=refresh, cadence=1)), 1)
    assert (tmp_path / "first").exists()
    assert (tmp_path / "last").exists()


async def test_sigint_stops_cleanly():
    started = asyncio.Event()

    async def refresh():
        started.set()

    task = asyncio.create_task(serve(Daemon(refresh=refresh, cadence=10)))
    await started.wait()
    os.kill(os.getpid(), signal.SIGINT)
    await asyncio.wait_for(task, 1)
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler


async def test_missing_input_waits_without_retrying(start, caplog):
    """A missing input is logged once and waited for: the watch triggers, not a timer."""
    from tidewater.core.errors import InputMissingError

    caplog.set_level("INFO")
    clock = Clock()
    calls = []
    missing = True

    async def refresh():
        calls.append(clock.now)
        if missing:
            raise InputMissingError("no wallpaper")

    loop = await start(refresh, 0, clock)
    await clock.advance(3600)
    assert calls == [0]  # no retry every minute
    loop.trigger()  # the watch saw a change, but the input is still missing
    await settle()
    assert calls == [0, 3600]
    assert caplog.text.count("waiting: no wallpaper") == 1
    assert "refresh failed" not in caplog.text
    missing = False
    loop.trigger()
    await settle()
    assert len(calls) == 3


async def test_missing_input_keeps_the_cadence(start):
    from tidewater.core.errors import InputMissingError

    clock = Clock()
    calls = []

    async def refresh():
        calls.append(clock.now)
        raise InputMissingError("no std/location")

    await start(refresh, 30, clock)
    await clock.advance(65 * 60)
    assert calls == [0, 1800, 3600]
