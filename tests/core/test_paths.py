import stat
from pathlib import Path

from domeoftherock.paths import ensure, resolve

HOME = {"HOME": "/home/u"}


def test_default_root_and_run_follow_xdg():
    paths = resolve(
        env=HOME | {"XDG_STATE_HOME": "/state", "XDG_RUNTIME_DIR": "/run/user/1000"}
    )
    assert paths.root == Path("/state/domeoftherock")
    assert paths.run == Path("/run/user/1000/domeoftherock")


def test_unset_xdg_falls_back_to_home():
    paths = resolve(env=HOME)
    assert paths.root == Path("/home/u/.local/state/domeoftherock")
    assert paths.config == Path("/home/u/.config/domeoftherock/config.toml")


def test_without_runtime_dir_run_is_under_root():
    paths = resolve(env=HOME | {"XDG_STATE_HOME": "/state"})
    assert paths.run == Path("/state/domeoftherock/run")


def test_relative_and_empty_xdg_values_are_ignored():
    paths = resolve(
        env=HOME
        | {"XDG_STATE_HOME": "state", "XDG_RUNTIME_DIR": "", "XDG_CONFIG_HOME": ""}
    )
    assert paths.root == Path("/home/u/.local/state/domeoftherock")
    assert paths.run == Path("/home/u/.local/state/domeoftherock/run")
    assert paths.config == Path("/home/u/.config/domeoftherock/config.toml")


def test_env_root_is_explicit_and_keeps_its_own_run():
    env = HOME | {"DOMEOFTHEROCK_ROOT": "/elsewhere", "XDG_RUNTIME_DIR": "/run/user/1"}
    paths = resolve(env=env)
    assert paths.root == Path("/elsewhere")
    assert paths.run == Path("/elsewhere/run")


def test_flag_beats_env_root():
    env = HOME | {"DOMEOFTHEROCK_ROOT": "/elsewhere", "XDG_RUNTIME_DIR": "/run/user/1"}
    paths = resolve(Path("/flag"), env=env)
    assert paths.root == Path("/flag")
    assert paths.run == Path("/flag/run")


def test_relative_flag_is_made_absolute():
    assert resolve(Path("tree"), env=HOME).root == Path.cwd() / "tree"


def test_config_follows_xdg_config_home():
    paths = resolve(Path("/flag"), env=HOME | {"XDG_CONFIG_HOME": "/cfg"})
    assert paths.config == Path("/cfg/domeoftherock/config.toml")


def test_ensure_creates_private_directories(tmp_path):
    env = {"HOME": str(tmp_path), "XDG_RUNTIME_DIR": str(tmp_path / "runtime")}
    (tmp_path / "runtime").mkdir()
    paths = resolve(env=env)
    ensure(paths)
    for directory in (paths.root, paths.run):
        assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    ensure(paths)  # idempotent
