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
