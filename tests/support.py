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


def png(path: Path, color: tuple[int, int, int], size: int = 8) -> Path:
    """Write a solid-color PNG with the stdlib only; tidewater never decodes images."""
    import struct
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    row = b"\x00" + bytes(color) * size
    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(row * size))
        + chunk(b"IEND", b"")
    )
    return path
