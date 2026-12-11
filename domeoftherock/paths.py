"""Where the tree, the sockets and the config live (design 1.1)."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

APP = "domeoftherock"


@dataclass(frozen=True)
class Paths:
    root: Path  # the tree: std/ and data/
    run: Path  # events.sock and ctl.sock
    config: Path  # config.toml


def resolve(root: Path | None = None, env: Mapping[str, str] = os.environ) -> Paths:
    """Resolve the paths from the --root flag and the environment.

    An explicit root, from the flag or $DOMEOFTHEROCK_ROOT, keeps its sockets in
    {root}/run, so two daemons on different roots never share them.
    """
    if root is None and env.get("DOMEOFTHEROCK_ROOT"):
        root = Path(env["DOMEOFTHEROCK_ROOT"])
    if root is not None:
        root = root.expanduser().absolute()
        run = root / "run"
    else:
        root = _xdg(env, "XDG_STATE_HOME", ".local/state") / APP
        runtime = env.get("XDG_RUNTIME_DIR", "")
        run = Path(runtime) / APP if os.path.isabs(runtime) else root / "run"
    config = _xdg(env, "XDG_CONFIG_HOME", ".config") / APP / "config.toml"
    return Paths(root, run, config)


def ensure(paths: Paths) -> None:
    """Create the root and run directories, accessible only to the user."""
    for directory in (paths.root, paths.run):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)


def _xdg(env: Mapping[str, str], name: str, default: str) -> Path:
    """An XDG base directory. Unset, empty and relative values mean the default."""
    value = env.get(name, "")
    if os.path.isabs(value):
        return Path(value)
    home = Path(env["HOME"]) if env.get("HOME") else Path.home()
    return home / default
