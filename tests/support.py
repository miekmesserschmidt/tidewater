import shutil
import sys
from pathlib import Path


def executable(name: str) -> Path:
    """An installed tidewater executable: next to the interpreter (uv's venv), else on PATH
    (the Nix build, which puts the package's bin/ there before running the tests)."""
    beside = Path(sys.executable).parent / name
    if beside.exists():
        return beside
    found = shutil.which(name)
    assert found, f"{name} is not installed"
    return Path(found)
