"""Running a profile computer (design-wallpaper §3, Profile computers)."""

import asyncio
import logging
import os
import signal
from pathlib import Path

from pydantic import ValidationError

from tidewater.core.config import ColorProfileSettings
from tidewater.core.errors import RefreshError
from tidewater.wallpaper_colors.schema import ComputerOutput

log = logging.getLogger(__name__)

STDERR_LINES = 5  # of a failing computer, in its error


class ComputerError(RefreshError):
    pass


def argv(command: tuple[str, ...], image: Path) -> list[str]:
    """Every `{image}` replaced by the path; appended when there is none."""
    path = str(image)
    if any("{image}" in arg for arg in command):
        return [arg.replace("{image}", path) for arg in command]
    return [*command, path]


def _kill(process: asyncio.subprocess.Process) -> None:
    """The computer and everything it started (a shell pipeline)."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def _tail(stderr: bytes) -> str:
    lines = stderr.decode(errors="replace").strip().splitlines()[-STDERR_LINES:]
    return "; ".join(lines)


async def run(profile: ColorProfileSettings, image: Path) -> ComputerOutput:
    """Run the computer of `profile` on `image` and validate what it prints."""
    name = profile.name
    try:
        process = await asyncio.create_subprocess_exec(
            *argv(profile.command, image),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env={**os.environ, "TIDEWATER_IMAGE": str(image)},
            start_new_session=True,  # its own process group, so it can be killed whole
        )
    except OSError as e:
        raise ComputerError(f"profile {name}: cannot run {profile.command[0]}: {e}") from None
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), profile.timeout)
    except TimeoutError:
        _kill(process)
        await process.wait()
        raise ComputerError(f"profile {name}: no result within {profile.timeout:g} s") from None
    except asyncio.CancelledError:
        _kill(process)
        await asyncio.shield(process.wait())
        raise
    for line in stderr.decode(errors="replace").splitlines():
        log.info("profile %s: %s", name, line)
    if process.returncode != 0:
        tail = _tail(stderr)
        raise ComputerError(
            f"profile {name}: exit status {process.returncode}" + (f": {tail}" if tail else "")
        )
    try:
        return ComputerOutput.model_validate_json(stdout)
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(str(part) for part in first["loc"]) or "output"
        raise ComputerError(
            f"profile {name}: invalid output ({e.error_count()} errors; {where}: {first['msg']})"
        ) from None
