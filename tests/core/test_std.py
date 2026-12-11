import asyncio
import os
import time
from datetime import UTC, datetime

import pytest

from domeoftherock.events import Bus
from domeoftherock.plugin import Context
from domeoftherock.std import Std, StdError
from domeoftherock.tree import Tree

T = datetime(2026, 12, 11, 9, 30, tzinfo=UTC)
FALLBACKS = [
    ("core", "std.fallback", "std/location", "data/location/ip"),
    ("core", "changed", "std/location", "data/location/ip"),
    ("core", "std.fallback", "std/timezone", "data/timezone/std/utc"),
    ("core", "changed", "std/timezone", "data/timezone/std/utc"),
    ("core", "std.fallback", "std/weather", "data/weather/by_name/std"),
    ("core", "changed", "std/weather", "data/weather/by_name/std"),
    ("core", "std.fallback", "std/sun", "data/sun/std"),
    ("core", "changed", "std/sun", "data/sun/std"),
]


class World:
    """A tree, a bus and a Std, with plugins simulated by real Contexts."""

    def __init__(self, root):
        self.root = root
        self.tree = Tree(root)
        self.bus = Bus(lambda: T)
        self._seen = asyncio.Queue()
        self.bus.subscribe(self._seen)
        self.std = Std(self.tree, self.bus, debounce_ms=50)

    def seed(self, path, data=None):
        """Write a file without any event, as if it was there before the daemon."""
        self.tree.publish(path, data or {"v": 0})

    def plugin(self, name):
        return Context(
            name,
            queue=asyncio.Queue(),
            tree=self.tree,
            bus=self.bus,
            clock=None,
            http=None,
            config={},
        )

    def events(self):
        """Events since the last call, as (source, type, path, target)."""
        seen = []
        while not self._seen.empty():
            e = self._seen.get_nowait()
            seen.append((e.source, e.type, e.path, e.target))
        return seen

    def link_by_hand(self, name, target):
        (self.root / "std").mkdir(exist_ok=True)
        os.symlink(target, self.root / "std" / name)


@pytest.fixture
def w(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    return World(root)


# startup


def test_start_creates_missing_links_at_their_defaults(w):
    w.std.start()
    assert w.events() == FALLBACKS
    assert os.readlink(w.root / "std/location") == "../data/location/ip"
    assert os.readlink(w.root / "std/timezone") == "../data/timezone/std/utc"
    assert os.readlink(w.root / "std/weather") == "../data/weather/by_name/std"
    assert os.readlink(w.root / "std/sun") == "../data/sun/std"


def test_a_valid_user_link_survives_a_restart(w):
    w.seed("data/location/home")
    w.link_by_hand("location", "../data/location/home")
    w.std.start()
    assert w.events() == FALLBACKS[2:]  # the other three are created
    Std(w.tree, w.bus).start()
    assert w.events() == []
    assert os.readlink(w.root / "std/location") == "../data/location/home"


def test_a_dangling_user_link_is_reset_on_start(w):
    w.link_by_hand("location", "../data/location/gone")
    w.std.start()
    assert w.events()[:2] == FALLBACKS[:2]
    assert os.readlink(w.root / "std/location") == "../data/location/ip"


def test_a_plain_file_in_place_of_a_link_is_left_alone(w):
    (w.root / "std").mkdir()
    (w.root / "std/location").write_text('{"lat": 1, "lon": 2}\n')
    w.std.start()
    assert w.events() == FALLBACKS[2:]
    assert (w.root / "std/location").read_text() == '{"lat": 1, "lon": 2}\n'


def test_a_link_out_of_the_root_that_resolves_is_left_alone(w, tmp_path):
    (tmp_path / "mine.json").write_text("{}")
    w.link_by_hand("location", tmp_path / "mine.json")
    w.std.start()
    assert w.events() == FALLBACKS[2:]
    w.plugin("location").publish("data/location/ip", {"lat": 1, "lon": 2})
    assert w.events() == [("location", "changed", "data/location/ip", None)]


# mirroring


@pytest.mark.parametrize(
    "source, path, mirrored",
    [
        ("location", "data/location/ip", "std/location"),
        ("timezone", "data/timezone/std/utc", "std/timezone"),
        ("sun", "data/sun/std/sunrise", "std/sun/sunrise"),
        (
            "weather",
            "data/weather/by_lat_lon/-26.20/28.05/current/temp",
            "std/weather/current/temp",
        ),
    ],
)
def test_mirroring_table(w, source, path, mirrored):
    w.seed(path)
    w.tree.link("data/weather/by_name/std", "data/weather/by_lat_lon/-26.20/28.05")
    w.std.start()
    w.events()
    w.plugin(source).publish(path, {"v": 1})
    assert w.events() == [
        (source, "changed", path, None),
        ("core", "changed", mirrored, path),
    ]


def test_paths_not_behind_a_std_link_are_not_mirrored(w):
    w.seed("data/location/ip")
    w.std.start()
    w.events()
    w.plugin("location").publish("data/location/system", {"v": 1})
    assert w.events() == [("location", "changed", "data/location/system", None)]


def test_a_link_through_an_absolute_path_is_mirrored(w):
    w.seed("data/location/home")
    w.link_by_hand("location", w.root / "data/location/home")
    w.std.start()
    w.events()
    w.plugin("location").publish("data/location/home", {"v": 1})
    assert w.events()[-1] == (
        "core",
        "changed",
        "std/location",
        "data/location/home",
    )


def test_a_default_that_starts_to_resolve_is_announced_once(w):
    w.std.start()
    w.events()
    w.plugin("location").publish("data/location/ip", {"lat": 1, "lon": 2})
    assert w.events() == [
        ("location", "changed", "data/location/ip", None),
        ("core", "changed", "std/location", "data/location/ip"),
    ]


def test_moving_the_inner_weather_link_emits_one_changed_for_std_weather(w):
    old = "data/weather/by_lat_lon/1.00/2.00"
    new = "data/weather/by_lat_lon/3.00/4.00"
    w.seed(f"{old}/current/temp")
    w.tree.link("data/weather/by_name/std", old)
    w.std.start()
    w.events()

    weather = w.plugin("weather")
    for quantity in ("temp", "cloud", "rain"):
        weather.publish(f"{new}/current/{quantity}", {"v": 1})
    weather.link("data/weather/by_name/std", new)
    assert w.events() == [
        ("weather", "changed", f"{new}/current/temp", None),
        ("weather", "changed", f"{new}/current/cloud", None),
        ("weather", "changed", f"{new}/current/rain", None),
        ("weather", "changed", "data/weather/by_name/std", None),
        ("core", "changed", "std/weather", new),
    ]

    weather.publish(f"{new}/current/temp", {"v": 2})
    assert w.events()[-1] == (
        "core",
        "changed",
        "std/weather/current/temp",
        f"{new}/current/temp",
    )


# fallback


@pytest.mark.parametrize(
    "link, name, source, removed, default",
    [
        ("location", "home", "location", "data/location/home", "data/location/ip"),
        ("sun", "home", "sun", "data/sun/home", "data/sun/std"),
    ],
)
def test_removing_the_target_falls_back_to_the_default(
    w, link, name, source, removed, default
):
    w.seed("data/location/home")
    w.seed("data/sun/home/sunrise")
    w.std.start()
    w.std.set(link, name)
    w.events()
    w.plugin(source).remove(removed)
    assert w.events() == [
        (source, "removed", removed, None),
        ("core", "std.fallback", f"std/{link}", default),
        ("core", "changed", f"std/{link}", default),
    ]
    assert os.readlink(w.root / "std" / link) == os.path.relpath(default, "std")


def test_a_dangling_default_is_left_alone(w):
    w.std.start()
    w.events()
    w.plugin("location").publish("data/location/system", {"v": 1})
    assert w.events() == [("location", "changed", "data/location/system", None)]


# std set


def test_set_points_a_link_at_a_name(w):
    w.seed("data/location/home")
    w.std.start()
    w.events()
    assert w.std.set("location", "home")
    assert os.readlink(w.root / "std/location") == "../data/location/home"
    assert w.events() == [("core", "changed", "std/location", "data/location/home")]
    assert not w.std.set("location", "home")
    assert w.events() == []


def test_set_names_follow_each_links_layout(w):
    w.seed("data/timezone/home/utc")
    w.std.start()
    w.std.set("timezone", "home")
    assert os.readlink(w.root / "std/timezone") == "../data/timezone/home/utc"


def test_set_accepts_a_path_under_data(w):
    w.seed("data/location/home")
    w.std.start()
    assert w.std.set("location", "data/location/home")


@pytest.mark.parametrize(
    "name, target, message",
    [
        ("nope", "home", "no std link 'nope'"),
        ("location", "missing", "data/location/missing does not exist"),
        ("location", "../../etc", "not a path inside the root"),
        ("location", "std/timezone", "std links point under data/"),
    ],
)
def test_set_refuses_bad_targets(w, name, target, message):
    w.std.start()
    with pytest.raises(StdError, match=message):
        w.std.set(name, target)
    assert os.readlink(w.root / "std/location") == "../data/location/ip"


# hand edits


async def wait_for_events(w, count, timeout=5.0):
    seen, deadline = [], time.monotonic() + timeout
    while len(seen) < count and time.monotonic() < deadline:
        await asyncio.sleep(0.02)
        seen += w.events()
    return seen


@pytest.fixture
async def watching(w):
    w.seed("data/location/home")
    w.std.start()
    w.events()
    task = asyncio.create_task(w.std.watch())
    await asyncio.sleep(0.3)  # let the watch start
    yield w
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_relinking_by_hand_is_announced(watching):
    w = watching
    ln = await asyncio.create_subprocess_exec(
        "ln", "-sfn", "../data/location/home", w.root / "std/location"
    )
    assert await ln.wait() == 0
    assert await wait_for_events(w, 1) == [
        ("core", "changed", "std/location", "data/location/home")
    ]


async def test_deleting_a_link_by_hand_restores_the_default(watching):
    w = watching
    w.std.set("location", "home")
    w.events()
    await asyncio.sleep(0.3)  # let the watch see the set, which announces nothing
    os.unlink(w.root / "std/location")
    assert await wait_for_events(w, 2) == FALLBACKS[:2]
    assert os.readlink(w.root / "std/location") == "../data/location/ip"


async def test_a_plain_file_edited_by_hand_is_announced(watching):
    w = watching
    os.unlink(w.root / "std/location")
    (w.root / "std/location").write_text('{"lat": 1, "lon": 2}\n')
    assert await wait_for_events(w, 1) == [("core", "changed", "std/location", None)]
    (w.root / "std/location").write_text('{"lat": 3, "lon": 4}\n')
    assert await wait_for_events(w, 1) == [("core", "changed", "std/location", None)]


async def test_own_writes_in_std_are_not_announced_twice(watching):
    w = watching
    w.std.set("location", "home")
    assert await wait_for_events(w, 2, timeout=0.6) == [
        ("core", "changed", "std/location", "data/location/home")
    ]
