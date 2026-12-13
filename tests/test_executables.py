import subprocess

import pytest
from support import executable

EXECUTABLES = [
    "tidewater-monitor",
    "tidewater-public-ip",
    "tidewater-location",
    "tidewater-weather",
    "tidewater-wallpaper",
    "tidewater-wallpaper-colors",
    "tidewater-matugen-to-color-schema",
    "tidewater-calendar",
]


@pytest.mark.parametrize("name", EXECUTABLES)
def test_help(name):
    result = subprocess.run([executable(name), "--help"], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "Usage" in result.stdout
