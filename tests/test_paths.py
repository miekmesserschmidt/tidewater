from pathlib import Path

from tidewater.core.paths import Paths, default_root, resolve_root


def test_xdg_state_home(tmp_path):
    assert default_root() == tmp_path / "state" / "tidewater"


def test_home_fallback(monkeypatch, tmp_path):
    monkeypatch.delenv("XDG_STATE_HOME")
    assert default_root() == tmp_path / "home" / ".local/state/tidewater"


def test_env_over_xdg(monkeypatch, tmp_path):
    monkeypatch.setenv("TIDEWATER_ROOT", str(tmp_path / "env"))
    assert resolve_root(None, None) == tmp_path / "env"


def test_config_over_env(monkeypatch, tmp_path):
    monkeypatch.setenv("TIDEWATER_ROOT", str(tmp_path / "env"))
    assert resolve_root(None, str(tmp_path / "cfg")) == tmp_path / "cfg"


def test_cli_over_config(tmp_path):
    assert resolve_root(tmp_path / "cli", str(tmp_path / "cfg")) == tmp_path / "cli"


def test_tilde_expanded(tmp_path):
    assert resolve_root(None, "~/x") == tmp_path / "home" / "x"


def test_layout():
    p = Paths(Path("/r"))
    assert p.public_ip_file == Path("/r/cache/public-ip")
    assert p.public_ip_link == Path("/r/std/public-ip")
    assert p.location_ip_file("203.0.113.7") == Path("/r/cache/location/public-ip/203.0.113.7")
    assert p.location_manual_file("nl", "amsterdam") == Path(
        "/r/cache/location/manual/nl/amsterdam"
    )
    assert p.location_ip_link == Path("/r/std/location-ip")
    assert p.location_link == Path("/r/std/location")
    assert p.weather_dir("52.37", "4.89") == Path("/r/cache/weather/52.37/4.89")
    assert p.weather_link == Path("/r/std/weather")
