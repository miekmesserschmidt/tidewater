import subprocess
import sys
from pathlib import Path

import pytest

BIN = Path(sys.executable).parent
STUBS = ["tidewater-weather"]
EXECUTABLES = ["tidewater-monitor", "tidewater-public-ip", "tidewater-location", *STUBS]


@pytest.mark.parametrize("name", EXECUTABLES)
def test_help(name):
    result = subprocess.run([BIN / name, "--help"], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "Usage" in result.stdout


@pytest.mark.parametrize("name", STUBS)
def test_stubs_exit_1(name):
    result = subprocess.run([BIN / name], capture_output=True, text=True)
    assert result.returncode == 1
    assert "not implemented" in result.stderr
