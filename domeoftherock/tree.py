"""Atomic operations on the tree under {root} (design 1.2).

Every path is relative to the root, and a path that would leave it, by `..` or through
a symlink, raises ValueError. Nothing here emits events: each operation returns whether
it changed anything, and the caller turns that into a `changed` or `removed` event.

Temporary files and links are created next to their destination with names starting
with a dot, so watchers should ignore dotfiles.
"""

import contextlib
import hashlib
import json
import os
import secrets
import shutil
import stat
import tempfile
from pathlib import Path, PurePath, PurePosixPath
from typing import Any

type RelPath = str | PurePath


class Tree:
    def __init__(self, root: Path) -> None:
        self.root = root
        # Hash of the content last published or adopted at each path, for adopt().
        self._announced: dict[str, bytes] = {}

    def publish(self, path: RelPath, data: dict[str, Any] | list[Any]) -> bool:
        """Write `data` atomically: a dict as one JSON object, a list as JSON Lines.

        Returns False if the file already held exactly this content. Then only its
        mtime is updated, so readers can still tell the data is fresh.
        """
        key, full = self._resolve(path)
        content = _encode(data)
        changed = _read_regular_file(full) != content
        if not changed:
            os.utime(full)
        else:
            full.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(
                dir=full.parent, prefix=f".{full.name}.", suffix=".tmp"
            )
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(content)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, full)
            except BaseException:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(tmp)
                raise
        self._announced[key] = _digest(content)
        return changed

    def link(self, path: RelPath, target: RelPath) -> bool:
        """Point the symlink at `path` to `target`, both relative to the root.

        The link is stored as a relative path, so the root can be moved. An existing
        link is replaced atomically: readers see the old target or the new one, never
        a missing link. `target` does not have to exist yet.
        """
        key, full = self._resolve(path)
        target_key = normalize(target)
        full.parent.mkdir(parents=True, exist_ok=True)
        relative = os.path.relpath(
            Path(os.path.realpath(self.root)) / target_key,
            os.path.realpath(full.parent),
        )
        with contextlib.suppress(OSError):
            if os.readlink(full) == relative:
                return False
        tmp = full.parent / f".{full.name}.{secrets.token_hex(4)}.tmp"
        os.symlink(relative, tmp)
        try:
            os.replace(tmp, full)
        except BaseException:
            os.unlink(tmp)
            raise
        self._announced.pop(key, None)
        return True

    def remove(self, path: RelPath) -> bool:
        """Remove the file, link or directory at `path`. A link's target is kept."""
        key, full = self._resolve(path)
        try:
            mode = os.lstat(full).st_mode
        except FileNotFoundError:
            return False
        if stat.S_ISDIR(mode):
            shutil.rmtree(full)
        else:
            full.unlink()
        for announced in list(self._announced):
            if announced == key or announced.startswith(key + "/"):
                del self._announced[announced]
        return True

    def adopt(self, path: RelPath) -> bool:
        """Take note of a file another process wrote, without rewriting it.

        Returns True if its content differs from what was last published or adopted
        at `path`, including when nothing was, meaning the caller should announce it.
        """
        key, full = self._resolve(path)
        digest = _digest(full.read_bytes())
        if self._announced.get(key) == digest:
            return False
        self._announced[key] = digest
        return True

    def _resolve(self, path: RelPath) -> tuple[str, Path]:
        key = normalize(path)
        full = self.root / key
        real_parent = Path(os.path.realpath(full.parent))
        if not real_parent.is_relative_to(os.path.realpath(self.root)):
            raise ValueError(f"path leaves the root through a link: {path}")
        return key, full


def normalize(path: RelPath) -> str:
    """Normalise a root-relative path, rejecting any that could leave the root."""
    rel = PurePosixPath(path)
    if rel.is_absolute() or not rel.parts or ".." in rel.parts:
        raise ValueError(f"not a path inside the root: {str(path)!r}")
    return str(rel)


def _encode(data: dict[str, Any] | list[Any]) -> bytes:
    if isinstance(data, dict):
        records: list[Any] = [data]
    elif isinstance(data, list):
        records = data
    else:
        raise TypeError(f"expected a dict or a list, got {type(data).__name__}")
    return "".join(
        json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n"
        for record in records
    ).encode()


def _read_regular_file(path: Path) -> bytes | None:
    """The content of `path`, or None if it is missing or not a regular file."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
    except FileNotFoundError:
        return None
    return path.read_bytes()


def _digest(content: bytes) -> bytes:
    return hashlib.sha256(content).digest()
