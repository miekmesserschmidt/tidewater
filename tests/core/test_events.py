import asyncio
import json
from datetime import UTC, datetime

from domeoftherock.events import Bus, Event, EventType

T = datetime(2026, 12, 11, 9, 30, tzinfo=UTC)


def test_event_json_matches_the_design():
    event = Event("location", EventType.CHANGED, "data/location/ip", ts=T)
    assert event.to_json() == (
        '{"ts": "2026-12-11T09:30:00Z", "source": "location", '
        '"type": "changed", "path": "data/location/ip"}'
    )


def test_event_json_includes_target_and_message_only_when_set():
    fallback = Event("core", EventType.CHANGED, "std/location", target="data/x", ts=T)
    error = Event("weather", EventType.ERROR, "data/weather/x", message="timeout")
    assert json.loads(fallback.to_json())["target"] == "data/x"
    assert json.loads(error.to_json())["message"] == "timeout"
    assert "message" not in json.loads(fallback.to_json())
    assert "ts" not in json.loads(error.to_json())


async def test_emit_stamps_and_delivers_in_order():
    bus = Bus(lambda: T)
    first, second = asyncio.Queue(), asyncio.Queue()
    bus.subscribe(first)
    bus.subscribe(second)
    emitted = [bus.emit(Event("test", EventType.CHANGED, f"p{i}")) for i in range(3)]
    assert all(e.ts == T for e in emitted)
    for queue in (first, second):
        assert [queue.get_nowait() for _ in range(3)] == emitted


async def test_unsubscribed_queue_gets_nothing():
    bus = Bus(lambda: T)
    queue = asyncio.Queue()
    bus.subscribe(queue)
    bus.unsubscribe(queue)
    bus.unsubscribe(queue)  # twice is fine
    bus.emit(Event("test", EventType.CHANGED, "p"))
    assert queue.empty()


async def test_tap_events_are_queued_right_behind_the_one_tapped():
    bus = Bus(lambda: T)
    queue = asyncio.Queue()
    bus.subscribe(queue)

    def mirror(event):
        if event.source != "core":
            bus.emit(Event("core", EventType.CHANGED, "std/" + event.path))

    bus.tap(mirror)
    bus.emit(Event("test", EventType.CHANGED, "a"))
    bus.emit(Event("test", EventType.CHANGED, "b"))
    assert [queue.get_nowait().path for _ in range(4)] == ["a", "std/a", "b", "std/b"]


async def test_a_failing_tap_does_not_reach_the_emitter(caplog):
    bus = Bus(lambda: T)
    queue = asyncio.Queue()
    bus.subscribe(queue)
    later = []

    def broken(event):
        raise RuntimeError("bug")

    bus.tap(broken)
    bus.tap(later.append)
    event = bus.emit(Event("test", EventType.CHANGED, "p"))
    assert queue.get_nowait() == event
    assert later == [event]
    assert "bus tap failed" in caplog.text
