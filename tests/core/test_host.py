import asyncio
import contextlib
from types import SimpleNamespace

import pytest
from helpers import FakeClock, settle

from domeoftherock.events import Bus, Event, EventType
from domeoftherock.host import Host
from domeoftherock.plugin import Command
from domeoftherock.tree import Tree

CHANGED, REMOVED, ERROR = EventType.CHANGED, EventType.REMOVED, EventType.ERROR


class Recorder:
    """A toy plugin that records its inbox and carries out test commands."""

    def __init__(self, name):
        self.name = name
        self.seen = []
        self.starts = 0

    async def run(self, ctx):
        self.starts += 1
        async for message in ctx.inbox():
            self.seen.append(message)
            if isinstance(message, Event) and message.path == f"crash/{self.name}":
                raise RuntimeError("boom")
            if isinstance(message, Command):
                self.handle(ctx, message)

    def handle(self, ctx, command):
        match command.name:
            case "call":
                method, args = command.args["method"], command.args["args"]
                try:
                    result = getattr(ctx, method)(*args)
                except PermissionError as e:
                    command.reply(ok=False, errors=[str(e)])
                else:
                    command.reply(result=result)
            case "crash":
                raise RuntimeError("boom while holding a command")
            case "hold":
                pass  # never replies
            case _:
                command.reply()


@pytest.fixture
async def s(tmp_path):
    clock = FakeClock()
    bus = Bus(clock.now)
    a, b = Recorder("a"), Recorder("b")
    host = Host([a, b], tree=Tree(tmp_path), bus=bus, clock=clock, http=None, config={})
    task = asyncio.create_task(host.run())
    await settle()
    yield SimpleNamespace(clock=clock, bus=bus, host=host, task=task, a=a, b=b)
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


def emit(s, path):
    return s.bus.emit(Event("test", CHANGED, path))


def events(plugin):
    return [m for m in plugin.seen if isinstance(m, Event)]


async def call(s, plugin, method, *args):
    command = Command("call", {"method": method, "args": args})
    s.host.send(plugin, command)
    return await command.result


# delivery


async def test_every_plugin_sees_every_event_in_the_same_order(s):
    emitted = [emit(s, f"data/x/{i}") for i in range(5)]
    await settle()
    assert events(s.a) == emitted
    assert events(s.b) == emitted


async def test_plugin_sees_its_own_events(s):
    assert await call(s, "a", "publish", "data/a/x", {"v": 1}) == {
        "ok": True,
        "result": True,
    }
    await settle()
    for plugin in (s.a, s.b):
        assert [(e.source, e.type, e.path) for e in events(plugin)] == [
            ("a", CHANGED, "data/a/x")
        ]


async def test_command_queued_behind_events_is_handled_after_them(s):
    first, second = emit(s, "data/x/1"), emit(s, "data/x/2")
    command = Command("ping")
    s.host.send("a", command)
    third = emit(s, "data/x/3")
    await settle()
    assert s.a.seen == [first, second, command, third]
    assert command.result.result() == {"ok": True}


async def test_posted_messages_join_the_inbox(s):
    await call(s, "a", "post", "tick")
    await settle()
    assert s.a.seen[-1] == "tick"


# context


async def test_tree_calls_emit_matching_events_only_on_change(s, tmp_path):
    for _ in range(2):
        await call(s, "a", "publish", "data/a/x", {"v": 1})
        await call(s, "a", "link", "data/a/l", "data/a/x")
    (tmp_path / "data/a/outside").write_text("{}")
    await call(s, "a", "adopt", "data/a/outside")
    await call(s, "a", "adopt", "data/a/outside")
    await call(s, "a", "error", "data/a/x", "lookup failed")
    await call(s, "a", "remove", "data/a/x")
    await call(s, "a", "remove", "data/a/x")
    await settle()
    assert [(e.type, e.path, e.message) for e in events(s.b)] == [
        (CHANGED, "data/a/x", None),
        (CHANGED, "data/a/l", None),
        (CHANGED, "data/a/outside", None),
        (ERROR, "data/a/x", "lookup failed"),
        (REMOVED, "data/a/x", None),
    ]


@pytest.mark.parametrize(
    "path", ["data/b/x", "data/ab/x", "data/a", "std/location", "x"]
)
async def test_writing_outside_own_directory_is_refused(s, tmp_path, path):
    for method, args in [
        ("publish", (path, {})),
        ("link", (path, "data/a/x")),
        ("remove", (path,)),
        ("adopt", (path,)),
        ("error", (path, "message")),
    ]:
        reply = await call(s, "a", method, *args)
        assert reply["ok"] is False
        assert "may only change files under data/a/" in reply["errors"][0]
    await settle()
    assert events(s.b) == []
    assert list(tmp_path.iterdir()) == []


# crashes


async def test_crash_emits_error_restarts_and_leaves_others_running(s):
    emit(s, "crash/a")
    await settle()
    errors = [e for e in events(s.b) if e.type == ERROR]
    assert [(e.source, e.path, e.message) for e in errors] == [
        ("core", "data/a", "RuntimeError: boom")
    ]

    missed = emit(s, "data/x/while-down")
    await settle()
    assert events(s.b)[-1] == missed

    await s.clock.advance(1)
    assert s.a.starts == 2
    assert missed not in s.a.seen  # no replay after a restart
    after = emit(s, "data/x/after")
    await settle()
    assert s.a.seen[-1] == after


async def test_backoff_doubles_and_resets_after_a_long_healthy_run(s):
    emit(s, "crash/a")
    await settle()
    await s.clock.advance(1)
    assert s.a.starts == 2

    emit(s, "crash/a")
    await settle()
    await s.clock.advance(1)
    assert s.a.starts == 2
    await s.clock.advance(1)
    assert s.a.starts == 3

    await s.clock.advance(300)
    emit(s, "crash/a")
    await settle()
    await s.clock.advance(1)
    assert s.a.starts == 4


async def test_backoff_is_capped_at_five_minutes(s):
    for _ in range(12):  # 1, 2, 4, ... 256, then 300 from the tenth crash on
        emit(s, "crash/a")
        await settle()
        await s.clock.advance(300)
    starts = s.a.starts
    emit(s, "crash/a")
    await settle()
    await s.clock.advance(299)
    assert s.a.starts == starts
    await s.clock.advance(1)
    assert s.a.starts == starts + 1


async def test_crash_fails_held_and_queued_commands(s):
    held, queued = Command("crash"), Command("ping")
    s.host.send("a", held)
    s.host.send("a", queued)
    await settle()
    for command in (held, queued):
        reply = command.result.result()
        assert reply["ok"] is False
        assert reply["errors"] == [
            "a crashed: RuntimeError: boom while holding a command"
        ]


async def test_command_while_restarting_fails_at_once(s):
    emit(s, "crash/a")
    await settle()
    command = Command("ping")
    s.host.send("a", command)
    assert command.result.result() == {
        "ok": False,
        "errors": ["a is restarting after a crash"],
    }


async def test_command_to_unknown_plugin_fails_at_once(s):
    command = Command("ping")
    s.host.send("nope", command)
    assert command.result.result()["ok"] is False


async def test_stopping_fails_held_commands(s):
    command = Command("hold")
    s.host.send("a", command)
    await settle()
    assert not command.replied
    s.task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await s.task
    assert command.result.result() == {
        "ok": False,
        "errors": ["a: the daemon is stopping"],
    }


async def test_plugin_returning_from_run_is_treated_as_a_crash(tmp_path):
    class Quits:
        name = "q"
        starts = 0

        async def run(self, ctx):
            self.starts += 1

    clock, quits = FakeClock(), Quits()
    bus = Bus(clock.now)
    seen = asyncio.Queue()
    bus.subscribe(seen)
    host = Host(
        [quits], tree=Tree(tmp_path), bus=bus, clock=clock, http=None, config={}
    )
    task = asyncio.create_task(host.run())
    try:
        await settle()
        assert seen.get_nowait().message == "run() returned"
        await clock.advance(1)
        assert quits.starts == 2
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
