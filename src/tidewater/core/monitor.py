"""watch(path) and tidewater-monitor (§2.1).

An endpoint is a path that may be a file, a directory or a chain of symlinks
ending in either; it need not exist. The parent directory of every link in the
chain and of the final target is watched, because atomic writes replace
inodes; a directory endpoint is also watched recursively.
"""

import asyncio
import os
import stat
import sys
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import typer
from watchfiles import awatch

from tidewater.core.files import is_temp_name

MERGE = 0.2  # seconds; events within this window are one change
MAX_LINKS = 40


@dataclass(frozen=True)
class Chain:
    links: tuple[Path, ...]  # every symlink followed, in order
    target: Path  # the final path; may not exist
    exists: bool


def resolve(path: Path | str) -> Chain:
    """Follow `path` one component and one link at a time, recording every link.

    Stops at the first component that does not exist, and at a link loop.
    """
    pending = list(Path(os.path.abspath(path)).parts[1:])
    current = Path("/")
    links: list[Path] = []
    while pending:
        part = pending.pop(0)
        if part in ("", "."):
            continue
        if part == "..":
            current = current.parent
            continue
        candidate = current / part
        try:
            mode = os.lstat(candidate).st_mode
        except OSError:
            return Chain(tuple(links), candidate.joinpath(*pending), exists=False)
        if not stat.S_ISLNK(mode):
            current = candidate
            continue
        if len(links) >= MAX_LINKS:
            return Chain(tuple(links), candidate.joinpath(*pending), exists=False)
        links.append(candidate)
        dest = Path(os.readlink(candidate))
        if dest.is_absolute():
            current = Path("/")
            pending = list(dest.parts[1:]) + pending
        else:
            pending = list(dest.parts) + pending
    return Chain(tuple(links), current, exists=True)


def _existing(path: Path) -> Path:
    while not path.is_dir() and path != path.parent:
        path = path.parent
    return path


def watch_set(chain: Chain) -> tuple[frozenset[Path], Path | None]:
    """The directories to watch non-recursively, and the one to watch recursively."""
    parents = {_existing(link.parent) for link in chain.links}
    parents.add(_existing(chain.target.parent))
    tree = chain.target if chain.exists and chain.target.is_dir() else None
    return frozenset(parents), tree


def signature(chain: Chain) -> tuple:
    """Changes when a link is repointed or the final target is replaced or changed."""
    targets = []
    for link in chain.links:
        try:
            targets.append(os.readlink(link))
        except OSError:
            targets.append(None)
    try:
        st = os.stat(chain.target)
        final = (st.st_ino, st.st_mtime_ns, st.st_size)
    except OSError:
        final = None
    return chain.links, tuple(targets), chain.target, final


def _below(path: Path, directory: Path) -> bool:
    return path != directory and path.is_relative_to(directory)


class _Watchers:
    """One or two `awatch` streams feeding a single queue of changed paths."""

    def __init__(self, parents: Iterable[Path], tree: Path | None) -> None:
        self.queue: asyncio.Queue[set[Path]] = asyncio.Queue()
        self.stop = asyncio.Event()
        self.tasks = [asyncio.create_task(self._read(sorted(parents), recursive=False))]
        if tree is not None:
            self.tasks.append(asyncio.create_task(self._read([tree], recursive=True)))

    async def _read(self, paths: list[Path], recursive: bool) -> None:
        async for changes in awatch(
            *paths,
            recursive=recursive,
            watch_filter=None,
            stop_event=self.stop,
            debounce=100,
            step=20,
        ):
            self.queue.put_nowait({Path(p) for _, p in changes})

    async def started(self) -> None:
        # `awatch` creates its inotify watches synchronously, before its first
        # await; a few turns of the loop let every reader get that far.
        for _ in range(3):
            await asyncio.sleep(0)

    async def close(self) -> None:
        self.stop.set()
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)


async def watch(path: Path | str) -> AsyncIterator[None]:
    """Yield once each time the endpoint `path` changes (§2.1)."""
    chain = resolve(path)
    current = signature(chain)
    watched = watch_set(chain)
    watchers = _Watchers(*watched)
    try:
        await watchers.started()
        while True:
            chain = resolve(path)
            # Directories on the way to the endpoint may have been created while
            # the watches were being moved, without an event left to report it:
            # move them until the watch set is stable before waiting.
            if watch_set(chain) != watched:
                watched = watch_set(chain)
                await watchers.close()
                watchers = _Watchers(*watched)
                await watchers.started()
                continue
            # Catch what happened before the watches were in place.
            if signature(chain) != current:
                current = signature(chain)
                yield
                continue
            paths = await watchers.queue.get()
            loop = asyncio.get_running_loop()
            deadline = loop.time() + MERGE
            while (left := deadline - loop.time()) > 0:
                try:
                    paths |= await asyncio.wait_for(watchers.queue.get(), left)
                except TimeoutError:
                    break
            paths = {p for p in paths if not is_temp_name(p.name)}
            chain = resolve(path)
            touched = any(
                p == chain.target or (chain.exists and _below(p, chain.target)) for p in paths
            )
            # A changed signature is reported at the top of the loop; content
            # changes below a directory endpoint leave it unchanged.
            if touched:
                current = signature(chain)
                yield
    finally:
        await watchers.close()


# tidewater-monitor

app = typer.Typer(
    name="tidewater-monitor",
    add_completion=False,
    pretty_exceptions_enable=False,
)


async def _print(path: str) -> None:
    async for _ in watch(path):
        print(path, flush=True)


@app.command()
def monitor(
    path: Annotated[str, typer.Argument(help="File, directory or symlink chain; may not exist.")],
) -> None:
    """Print PATH to stdout each time the endpoint changes."""
    from tidewater.core.daemon import until_signal

    try:
        asyncio.run(until_signal(_print(path)))
    except BrokenPipeError:
        # The reader went away (`while read` ended). Python would flush stdout
        # again at exit and fail; point it at /dev/null first.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


def main() -> None:
    app()
