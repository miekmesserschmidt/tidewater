"""The std links: defaults, fallback and mirroring (design 1.3, 1.4).

The core keeps, for each std link, where it currently leads. It re-reads that after
every plugin event, synchronously as the event is emitted (see Bus.tap), so it sees
the tree exactly as that event left it. Then:

- if where the link leads changed, it emits one `changed` for the link;
- if the link no longer resolves, it points it back at its default;
- otherwise, if the event's path is at or under where the link leads, it emits a
  mirror `changed` for the same path seen through std/.

Hand edits in std/ are picked up by watching the directory.
"""

import logging
import os
from dataclasses import dataclass
from pathlib import PurePosixPath

from watchfiles import awatch

from domeoftherock.events import Bus, Event, EventType
from domeoftherock.tree import Tree, normalize

log = logging.getLogger(__name__)

# std/{name} -> where `std set {name} {target}` points it, and the default target.
LINKS = {
    "location": ("data/location/{}", "ip"),
    "timezone": ("data/timezone/{}/utc", "std"),
    "weather": ("data/weather/by_name/{}", "std"),
    "sun": ("data/sun/{}", "std"),
}
MAX_LINKS = 40  # as the kernel's limit on symlinks followed in one lookup


class StdError(Exception):
    pass


@dataclass(frozen=True)
class Chain:
    """Where a std link leads."""

    target: str | None  # root-relative, after every link; None if outside the root
    resolves: bool


def default(name: str) -> str:
    template, target = LINKS[name]
    return template.format(target)


class Std:
    def __init__(self, tree: Tree, bus: Bus, *, debounce_ms: int = 200) -> None:
        self._tree = tree
        self._bus = bus
        self._debounce_ms = debounce_ms
        self._chains: dict[str, Chain] = {}

    def start(self) -> None:
        """Reset every missing or dangling link, then follow the bus."""
        for name in LINKS:
            self._chains[name] = self._chain(name)
            if not self._chains[name].resolves:
                self._fallback(name)
        self._bus.tap(self._on_event)

    async def watch(self) -> None:
        """Pick up hand edits in std/ until cancelled."""
        std = self._tree.root / "std"
        async for changes in awatch(
            std, watch_filter=None, recursive=False, debounce=self._debounce_ms
        ):
            # Other names are temporary files from `ln -sf` and from Tree.link.
            for name in sorted(
                {PurePosixPath(p).name for _, p in changes} & LINKS.keys()
            ):
                self._update(name, hand_edit=True)

    def set(self, name: str, target: str) -> bool:
        """Point std/{name} at `target`, a name such as `home` or a path under data/.

        Returns False if it already pointed there.
        """
        if name not in LINKS:
            raise StdError(f"no std link {name!r}; there are {', '.join(LINKS)}")
        path = target if "/" in target else LINKS[name][0].format(target)
        try:
            path = normalize(path)
        except ValueError as e:
            raise StdError(str(e)) from e
        if not path.startswith("data/"):
            raise StdError(f"std links point under data/, not at {path}")
        if not os.path.exists(self._tree.root / path):
            raise StdError(f"{path} does not exist")
        changed = self._tree.link(f"std/{name}", path)
        if changed:
            self._update(name)
        return changed

    def _on_event(self, event: Event) -> None:
        if event.source == "core" or event.type not in (
            EventType.CHANGED,
            EventType.REMOVED,
        ):
            return
        for name in LINKS:
            before = self._chains[name]
            self._update(name)
            after = self._chains[name]
            if (
                after == before
                and event.type == EventType.CHANGED
                and after.resolves
                and after.target is not None
                and _under(event.path, after.target)
            ):
                rest = event.path[len(after.target) :]
                self._emit(EventType.CHANGED, f"std/{name}{rest}", event.path)

    def _update(self, name: str, hand_edit: bool = False) -> None:
        """Re-read where std/{name} leads; announce or reset it if that changed."""
        before = self._chains[name]
        after = self._chains[name] = self._chain(name)
        path = f"std/{name}"
        if not after.resolves:
            self._fallback(name)
        elif after != before or (
            hand_edit and not os.path.islink(self._tree.root / path)
        ):
            # A plain file put in place of the link can change without moving.
            self._emit(EventType.CHANGED, path, _data(after.target))

    def _fallback(self, name: str) -> None:
        """Point std/{name} back at its default, unless it already is."""
        path = f"std/{name}"
        if not self._tree.link(path, default(name)):
            return
        log.info("%s did not resolve; reset to %s", path, default(name))
        self._chains[name] = chain = self._chain(name)
        self._emit(EventType.STD_FALLBACK, path, default(name))
        self._emit(EventType.CHANGED, path, _data(chain.target))

    def _chain(self, name: str) -> Chain:
        path = f"std/{name}"
        return Chain(
            target=follow(self._tree, path),
            resolves=os.path.exists(self._tree.root / path),
        )

    def _emit(self, type: EventType, path: str, target: str | None) -> None:
        self._bus.emit(Event("core", type, path, target=target))


def follow(tree: Tree, path: str) -> str | None:
    """Where the root-relative `path` leads once every symlink in it is followed.

    Works like realpath, but stays relative to the root, and returns None if the
    path leads out of the root or through too many links. The result need not exist.
    """
    root = str(tree.root)
    real_root = os.path.realpath(root)
    pending = list(reversed(PurePosixPath(path).parts))
    resolved: list[str] = []
    links = 0
    while pending:
        part = pending.pop()
        if part == "..":
            if not resolved:
                return None
            resolved.pop()
            continue
        resolved.append(part)
        full = os.path.join(root, *resolved)
        if not os.path.islink(full):
            continue
        links += 1
        if links > MAX_LINKS:
            return None
        target = os.readlink(full)
        resolved.pop()
        if os.path.isabs(target):
            inside = _inside(target, root) or _inside(target, real_root)
            if inside is None:
                return None
            resolved, target = [], inside
        pending.extend(reversed(PurePosixPath(target).parts))
    return "/".join(resolved)


def _inside(path: str, root: str) -> str | None:
    """`path` relative to `root`, or None if it is not inside it."""
    pure = PurePosixPath(path)
    return str(pure.relative_to(root)) if pure.is_relative_to(root) else None


def _under(path: str, base: str) -> bool:
    return path == base or path.startswith(base + "/")


def _data(target: str | None) -> str | None:
    """The `target` key of a core event: only for links that lead under data/."""
    return target if target is not None and _under(target, "data") else None
