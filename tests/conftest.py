import pytest


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    """No test sees the real root or config of the machine it runs on."""
    monkeypatch.delenv("TIDEWATER_ROOT", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_CONFIG_DIRS", str(tmp_path / "etc-xdg"))
