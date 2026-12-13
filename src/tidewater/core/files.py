"""Atomic writes, atomic symlinks, read + validate (§1.2 rules 2–4)."""

import os
import secrets
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ValidationError

from tidewater.core.errors import InvalidFileError, MissingFileError


def now() -> datetime:
    """The `age` of a refresh: UTC, whole seconds."""
    return datetime.now(UTC).replace(microsecond=0)


def temp_name(path: Path) -> Path:
    """`.{name}.{random}.tmp` next to `path`; the monitor ignores these."""
    return path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")


def is_temp_name(name: str) -> bool:
    return name.startswith(".") and name.endswith(".tmp")


def write_json(path: Path, model: BaseModel) -> None:
    """Validate `model`, then write it to `path` atomically."""
    model = type(model).model_validate(model.model_dump(warnings=False))
    data = (model.model_dump_json() + "\n").encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = temp_name(path)
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def point_link(link: Path, target: Path) -> None:
    """Make `link` a relative symlink to `target`, atomically; no-op if it already is."""
    _point(link, os.path.relpath(target, link.parent))


def point_link_absolute(link: Path, target: Path) -> None:
    """Like `point_link`, with an absolute target (for files outside the root)."""
    _point(link, os.path.abspath(target))


def _point(link: Path, destination: str) -> None:
    try:
        if os.readlink(link) == destination:
            return
    except OSError:
        pass
    link.parent.mkdir(parents=True, exist_ok=True)
    tmp = temp_name(link)
    try:
        os.symlink(destination, tmp)
        os.replace(tmp, link)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def read_json[M: BaseModel](path: Path, model: type[M]) -> M:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise MissingFileError(f"{path} does not exist") from None
    try:
        return model.model_validate_json(data)
    except ValidationError as e:
        raise InvalidFileError(f"{path} is not a valid {model.__name__}: {e}") from None
