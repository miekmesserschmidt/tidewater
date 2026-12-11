"""Settings from config.toml (design 1.1).

Each plugin has its own table, named after it, which it receives as `ctx.config`.
`enabled = false` in a plugin's table stops it being loaded.
"""

import tomllib
from pathlib import Path
from typing import Any

type Config = dict[str, dict[str, Any]]


class ConfigError(Exception):
    pass


def load(path: Path) -> Config:
    """Read the config file. A missing file means every default."""
    try:
        config = tomllib.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from e
    for name, table in config.items():
        if not isinstance(table, dict):
            raise ConfigError(f"{path}: {name} must be a table, written [{name}]")
        if not isinstance(table.get("enabled", True), bool):
            raise ConfigError(f"{path}: {name}.enabled must be true or false")
    return config


def section(config: Config, name: str) -> dict[str, Any]:
    return config.get(name, {})


def enabled(config: Config, name: str) -> bool:
    return section(config, name).get("enabled", True)
