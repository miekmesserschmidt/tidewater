import subprocess
import sys
from pathlib import Path

import pytest

BIN = Path(sys.executable).parent
EXECUTABLES = [
    "tidewater-monitor",
    "tidewater-public-ip",
    "tidewater-location",
    "tidewater-weather",
]


@pytest.mark.parametrize("name", EXECUTABLES)
def test_help(name):
    result = subprocess.run([BIN / name, "--help"], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "Usage" in result.stdout
