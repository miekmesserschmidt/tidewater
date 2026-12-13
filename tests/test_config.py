import pytest

from tidewater.core.config import Config, find, load
from tidewater.core.errors import ConfigError


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_no_file_gives_defaults():
    assert find() is None
    config = load()
    assert config == Config()
    assert config.public_ip.refresh_cadence == 10
    assert config.location.refresh_cadence == 0
    assert config.weather.refresh_cadence == 30
    assert config.weather.forecast_days == 7
    assert config.weather.history_days == 7
    assert config.root is None


def test_kebab_case_keys(tmp_path):
    path = write(
        tmp_path / "c.toml",
        'root = "/r"\n[public-ip]\nrefresh-cadence = 5\n[weather]\nforecast-days = 3\n',
    )
    config = load(path)
    assert config.root == "/r"
    assert config.public_ip.refresh_cadence == 5
    assert config.weather.forecast_days == 3
    assert config.weather.history_days == 7


@pytest.mark.parametrize(
    "text",
    [
        "[public-ip]\nrefresh_cadence = 5\n",  # snake case is an unknown key
        "[public-ip]\ncadence = 5\n",
        "[pressure]\nunit = 'hPa'\n",
        "colour = 'blue'\n",
        "[public-ip]\nrefresh-cadence = -1\n",
        "[weather]\nforecast-days = 0\n",
        "[weather]\nforecast-days = 16\n",
        "[weather]\nhistory-days = 93\n",
        "[weather\n",
    ],
)
def test_invalid(tmp_path, text):
    with pytest.raises(ConfigError):
        load(write(tmp_path / "c.toml", text))


def test_explicit_file_must_exist(tmp_path):
    with pytest.raises(ConfigError):
        load(tmp_path / "missing.toml")


def test_xdg_config_home_first(tmp_path):
    write(tmp_path / "etc-xdg/tidewater/config.toml", "[location]\nrefresh-cadence = 1\n")
    home = write(tmp_path / "config/tidewater/config.toml", "[location]\nrefresh-cadence = 2\n")
    assert find() == home
    assert load().location.refresh_cadence == 2


def test_xdg_config_dirs_in_order(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_DIRS", f"{tmp_path}/a:{tmp_path}/b")
    b = write(tmp_path / "b/tidewater/config.toml", "")
    assert find() == b
    a = write(tmp_path / "a/tidewater/config.toml", "")
    assert find() == a


def test_files_are_not_merged(tmp_path):
    write(tmp_path / "etc-xdg/tidewater/config.toml", "[weather]\nforecast-days = 3\n")
    write(tmp_path / "config/tidewater/config.toml", "[weather]\nhistory-days = 1\n")
    assert load().weather.forecast_days == 7


WALLPAPER = """
[wallpaper-colors]
refresh-cadence = 5

[[wallpaper-colors.profile]]
name = "dark"
command = ["sh", "-c", "echo", "{image}"]

[[wallpaper-colors.profile]]
name = "light-2"
command = ["computer"]
active = false
timeout = 5
"""


def test_wallpaper_colors(tmp_path):
    config = load(write(tmp_path / "c.toml", WALLPAPER))
    colors = config.wallpaper_colors
    assert colors.refresh_cadence == 5
    assert [p.name for p in colors.profile] == ["dark", "light-2"]
    assert colors.profile[0].command == ("sh", "-c", "echo", "{image}")
    assert (colors.profile[0].active, colors.profile[0].timeout) == (True, 60)
    assert (colors.profile[1].active, colors.profile[1].timeout) == (False, 5)
    assert colors.get("light-2") is colors.profile[1]
    assert colors.get("nope") is None


def test_wallpaper_colors_default():
    """Without [[wallpaper-colors.profile]], the two matugen profiles of config/config.toml."""
    from pathlib import Path

    assert load().wallpaper_colors.refresh_cadence == 0
    assert [p.name for p in load().wallpaper_colors.profile] == ["matugen-dark", "matugen-light"]
    shipped = load(Path(__file__).parent.parent / "config" / "config.toml")
    assert load().wallpaper_colors.profile == shipped.wallpaper_colors.profile


def test_wallpaper_colors_off(tmp_path):
    config = load(write(tmp_path / "c.toml", "[wallpaper-colors]\nprofile = []\n"))
    assert config.wallpaper_colors.profile == ()


def test_user_config_keeps_default_profiles(tmp_path):
    """A config of one's own that does not mention profiles keeps the defaults."""
    config = load(write(tmp_path / "c.toml", "[weather]\nforecast-days = 3\n"))
    assert [p.name for p in config.wallpaper_colors.profile] == ["matugen-dark", "matugen-light"]


@pytest.mark.parametrize(
    "profile",
    [
        'name = "Dark"\ncommand = ["x"]',
        'name = "a/b"\ncommand = ["x"]',
        'name = "dark"\ncommand = []',
        'name = "dark"',
        'name = "dark"\ncommand = ["x"]\ntimeout = 0',
        'name = "dark"\ncommand = ["x"]\ncolour = "blue"',
        'name = "dark"\ncommand = "x"',
    ],
)
def test_wallpaper_colors_invalid_profile(tmp_path, profile):
    with pytest.raises(ConfigError):
        load(write(tmp_path / "c.toml", f"[[wallpaper-colors.profile]]\n{profile}\n"))


def test_wallpaper_colors_duplicate_names(tmp_path):
    text = '[[wallpaper-colors.profile]]\nname = "a"\ncommand = ["x"]\n' * 2
    with pytest.raises(ConfigError, match="unique"):
        load(write(tmp_path / "c.toml", text))


def test_shipped_default_config():
    """config/config.toml, which the NixOS module installs to /etc."""
    from pathlib import Path

    config = load(Path(__file__).parent.parent / "config" / "config.toml")
    assert config.public_ip.refresh_cadence == 10
    assert config.location.refresh_cadence == 0
    assert (config.weather.refresh_cadence, config.weather.forecast_days) == (30, 7)
    assert config.weather.history_days == 7
    assert config.root is None
    profiles = config.wallpaper_colors.profile
    assert [(p.name, p.active) for p in profiles] == [
        ("matugen-dark", True),
        ("matugen-light", True),
    ]
    assert all("tidewater-matugen-to-color-schema" in p.command[2] for p in profiles)
