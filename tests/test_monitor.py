import asyncio
import os
import subprocess
import time

import pytest
from pydantic import BaseModel
from support import executable

from tidewater.core.daemon import Daemon, Loop
from tidewater.core.files import point_link, write_json
from tidewater.core.monitor import resolve, watch

ARMED = 0.3  # time for the watches to be in place
QUIET = 0.8  # time after an action in which all its changes must have arrived


class Item(BaseModel):
    n: int


def write(path, n=0):
    write_json(path, Item(n=n))


class Changes:
    def __init__(self, path):
        self.count = 0
        self.task = asyncio.create_task(self._run(path))

    async def _run(self, path):
        async for _ in watch(path):
            self.count += 1

    async def close(self):
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)


@pytest.fixture
async def changes():
    started = []

    async def start(path):
        c = Changes(path)
        started.append(c)
        await asyncio.sleep(ARMED)
        return c

    yield start
    for c in started:
        await c.close()


async def expect(c, n):
    await asyncio.sleep(QUIET)
    assert c.count == n


# resolve


def test_resolve_chain(tmp_path):
    write(tmp_path / "cache" / "x")
    point_link(tmp_path / "std" / "a", tmp_path / "cache" / "x")
    point_link(tmp_path / "std" / "b", tmp_path / "std" / "a")
    chain = resolve(tmp_path / "std" / "b")
    assert chain.links == (tmp_path / "std" / "b", tmp_path / "std" / "a")
    assert chain.target == tmp_path / "cache" / "x"
    assert chain.exists


def test_resolve_through_linked_directory(tmp_path):
    (tmp_path / "cache" / "w").mkdir(parents=True)
    write(tmp_path / "cache" / "w" / "meta")
    point_link(tmp_path / "std" / "w", tmp_path / "cache" / "w")
    chain = resolve(tmp_path / "std" / "w" / "meta")
    assert chain.target == tmp_path / "cache" / "w" / "meta"
    assert chain.links[-1] == tmp_path / "std" / "w"


def test_resolve_missing(tmp_path):
    point_link(tmp_path / "std" / "a", tmp_path / "cache" / "x")
    chain = resolve(tmp_path / "std" / "a")
    assert not chain.exists
    assert chain.target == tmp_path / "cache" / "x"


def test_resolve_loop(tmp_path):
    os.symlink("b", tmp_path / "a")
    os.symlink("a", tmp_path / "b")
    assert not resolve(tmp_path / "a").exists


# file endpoints


async def test_file_rewritten(tmp_path, changes):
    write(tmp_path / "f")
    c = await changes(tmp_path / "f")
    write(tmp_path / "f", 1)
    await expect(c, 1)


async def test_file_removed(tmp_path, changes):
    write(tmp_path / "f")
    c = await changes(tmp_path / "f")
    (tmp_path / "f").unlink()
    await expect(c, 1)


async def test_file_appears(tmp_path, changes):
    c = await changes(tmp_path / "f")
    write(tmp_path / "f")
    await expect(c, 1)


async def test_parent_does_not_exist_yet(tmp_path, changes):
    c = await changes(tmp_path / "a" / "b" / "f")
    (tmp_path / "a" / "b").mkdir(parents=True)
    await expect(c, 0)
    write(tmp_path / "a" / "b" / "f")
    await expect(c, 1)


async def test_unrelated_file(tmp_path, changes):
    write(tmp_path / "f")
    c = await changes(tmp_path / "f")
    write(tmp_path / "g")
    await expect(c, 0)


async def test_burst_is_one_change(tmp_path, changes):
    write(tmp_path / "f")
    c = await changes(tmp_path / "f")
    for i in range(10):
        write(tmp_path / "f", i)
        await asyncio.sleep(0.015)
    await expect(c, 1)


async def test_temporary_file_is_no_change(tmp_path, changes):
    write(tmp_path / "f")
    c = await changes(tmp_path / "f")
    (tmp_path / ".f.1234abcd.tmp").write_text("x")
    await expect(c, 0)


# links


@pytest.fixture
def chain(tmp_path):
    """std/location → location-ip → ../cache/a"""
    write(tmp_path / "cache" / "a")
    write(tmp_path / "cache" / "b")
    point_link(tmp_path / "std" / "location-ip", tmp_path / "cache" / "a")
    point_link(tmp_path / "std" / "location", tmp_path / "std" / "location-ip")
    return tmp_path


async def test_link_repointed(chain, changes):
    c = await changes(chain / "std" / "location-ip")
    point_link(chain / "std" / "location-ip", chain / "cache" / "b")
    await expect(c, 1)


async def test_middle_link_repointed(chain, changes):
    c = await changes(chain / "std" / "location")
    point_link(chain / "std" / "location-ip", chain / "cache" / "b")
    await expect(c, 1)
    write(chain / "cache" / "b", 1)  # the new target is watched
    await expect(c, 2)
    write(chain / "cache" / "a", 1)  # the old one no longer
    await expect(c, 2)


async def test_target_through_chain_rewritten(chain, changes):
    c = await changes(chain / "std" / "location")
    write(chain / "cache" / "a", 1)
    await expect(c, 1)


async def test_link_removed_and_created(chain, changes):
    c = await changes(chain / "std" / "location")
    (chain / "std" / "location").unlink()
    await expect(c, 1)
    point_link(chain / "std" / "location", chain / "cache" / "b")
    await expect(c, 2)


async def test_unchanged_link_is_no_change(chain, changes):
    c = await changes(chain / "std" / "location")
    point_link(chain / "std" / "location", chain / "std" / "location-ip")
    await expect(c, 0)


# directory endpoints


@pytest.fixture
def tree(tmp_path):
    (tmp_path / "cache" / "w" / "current").mkdir(parents=True)
    write(tmp_path / "cache" / "w" / "current" / "temp")
    point_link(tmp_path / "std" / "weather", tmp_path / "cache" / "w")
    return tmp_path


async def test_directory_file_created(tree, changes):
    c = await changes(tree / "std" / "weather")
    write(tree / "cache" / "w" / "meta")
    await expect(c, 1)


async def test_directory_file_replaced_in_subdirectory(tree, changes):
    c = await changes(tree / "std" / "weather")
    write(tree / "cache" / "w" / "current" / "temp", 1)
    await expect(c, 1)


async def test_directory_file_removed(tree, changes):
    c = await changes(tree / "std" / "weather")
    (tree / "cache" / "w" / "current" / "temp").unlink()
    await expect(c, 1)


async def test_directory_new_subdirectory_is_watched(tree, changes):
    c = await changes(tree / "std" / "weather")
    write(tree / "cache" / "w" / "daily" / "temp_max")
    await expect(c, 1)
    write(tree / "cache" / "w" / "daily" / "temp_max", 1)
    await expect(c, 2)


async def test_file_below_linked_directory(tree, changes):
    write(tree / "cache" / "w" / "meta")
    c = await changes(tree / "std" / "weather" / "meta")
    write(tree / "cache" / "w" / "current" / "temp", 1)
    await expect(c, 0)
    write(tree / "cache" / "w" / "meta", 1)
    await expect(c, 1)


# daemon


async def test_daemon_refreshes_only_when_input_changed(tmp_path):
    refreshes = []
    changed = False

    async def refresh():
        refreshes.append(1)

    daemon = Daemon(
        refresh=refresh, cadence=0, watch=(tmp_path / "up",), input_changed=lambda: changed
    )
    task = asyncio.create_task(Loop(daemon).run())
    try:
        await asyncio.sleep(ARMED)
        assert len(refreshes) == 1  # the start refresh
        write(tmp_path / "up")
        await asyncio.sleep(QUIET)
        assert len(refreshes) == 1
        changed = True
        write(tmp_path / "up", 1)
        await asyncio.sleep(QUIET)
        assert len(refreshes) == 2
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_daemon_watches_several_endpoints(tmp_path):
    refreshes = []

    async def refresh():
        refreshes.append(1)
        await asyncio.sleep(0.05)

    daemon = Daemon(refresh=refresh, cadence=0, watch=(tmp_path / "a", tmp_path / "b"))
    task = asyncio.create_task(Loop(daemon).run())
    try:
        await asyncio.sleep(ARMED)
        assert len(refreshes) == 1  # the start refresh
        write(tmp_path / "a")
        await asyncio.sleep(QUIET)
        assert len(refreshes) == 2
        write(tmp_path / "b")
        await asyncio.sleep(QUIET)
        assert len(refreshes) == 3
        write(tmp_path / "a", 1)
        write(tmp_path / "b", 1)
        await asyncio.sleep(QUIET)
        assert len(refreshes) == 4  # both at once: one refresh
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


# tidewater-monitor

MONITOR = executable("tidewater-monitor")


def test_monitor_prints_path_per_change(tmp_path):
    path = tmp_path / "std" / "x"
    proc = subprocess.Popen([MONITOR, str(path)], stdout=subprocess.PIPE, text=True)
    try:
        time.sleep(1)
        point_link(path, tmp_path / "cache" / "x")
        write(tmp_path / "cache" / "x")
        time.sleep(QUIET)
        write(tmp_path / "cache" / "x", 1)
        time.sleep(QUIET)
    finally:
        proc.terminate()
        out, _ = proc.communicate(timeout=5)
    assert proc.returncode == 0
    assert out.splitlines() == [str(path), str(path)]


def test_monitor_exits_0_when_reader_goes_away(tmp_path):
    path = tmp_path / "f"
    proc = subprocess.Popen(
        [MONITOR, str(path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    time.sleep(1)
    proc.stdout.close()
    write(path)
    try:
        proc.wait(timeout=5)
    finally:
        proc.kill()
    assert proc.returncode == 0
    assert proc.stderr.read() == ""


async def test_directory_created_while_watches_move(tmp_path, monkeypatch):
    """A directory on the way to the endpoint appears while the watches are being
    moved, so no event reports it; the watch must still end up on it."""
    from tidewater.core import monitor

    root = tmp_path / "root"
    started = monitor._Watchers.started
    pending = []

    async def started_with_race(self):
        if pending:
            pending.pop()()  # before the new watches are armed
        await started(self)

    monkeypatch.setattr(monitor._Watchers, "started", started_with_race)
    count = 0

    async def run():
        nonlocal count
        async for _ in watch(root / "std" / "name"):
            count += 1

    task = asyncio.create_task(run())
    try:
        await asyncio.sleep(ARMED)
        pending.append(lambda: (root / "std").mkdir())
        root.mkdir()  # the watches move to root/, and std/ appears meanwhile
        await asyncio.sleep(QUIET)
        # The target is outside the root: nothing else happens in root/.
        write(tmp_path / "elsewhere" / "name")
        point_link(root / "std" / "name", tmp_path / "elsewhere" / "name")
        await asyncio.sleep(QUIET)
        assert count == 1
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
