import asyncio
import os

import pytest
from support import png
from typer.testing import CliRunner

from tidewater.core.errors import RefreshError
from tidewater.core.monitor import watch
from tidewater.core.paths import Paths
from tidewater.wallpaper.cli import app, current_wallpaper, set_wallpaper

BLUE = (30, 60, 200)
RED = (200, 30, 30)


@pytest.fixture
def paths(tmp_path):
    return Paths(tmp_path / "root")


def invoke(paths, *args):
    return CliRunner().invoke(app, ["--root", str(paths.root), *args])


def test_set_stores_absolute_path(paths, tmp_path, monkeypatch):
    image = png(tmp_path / "pics" / "blue.png", BLUE)
    monkeypatch.chdir(tmp_path)
    result = invoke(paths, "set", "pics/blue.png")
    assert result.exit_code == 0, result.output
    assert os.readlink(paths.wallpaper_link) == str(image)
    assert current_wallpaper(paths) == image


def test_set_resolves_symlinks(paths, tmp_path):
    image = png(tmp_path / "blue.png", BLUE)
    (tmp_path / "alias.png").symlink_to(image)
    set_wallpaper(paths, tmp_path / "alias.png")
    assert os.readlink(paths.wallpaper_link) == str(image)


def test_set_twice_repoints(paths, tmp_path):
    set_wallpaper(paths, png(tmp_path / "blue.png", BLUE))
    set_wallpaper(paths, png(tmp_path / "red.png", RED))
    assert current_wallpaper(paths) == tmp_path / "red.png"


def test_same_image_leaves_link_alone(paths, tmp_path):
    image = png(tmp_path / "blue.png", BLUE)
    set_wallpaper(paths, image)
    inode = os.lstat(paths.wallpaper_link).st_ino
    set_wallpaper(paths, image)
    assert os.lstat(paths.wallpaper_link).st_ino == inode


@pytest.mark.parametrize("make", ["missing", "directory", "unreadable"])
def test_set_rejects(paths, tmp_path, make):
    set_wallpaper(paths, png(tmp_path / "blue.png", BLUE))
    bad = tmp_path / "bad.png"
    if make == "directory":
        bad.mkdir()
    elif make == "unreadable":
        png(bad, RED).chmod(0)
        if os.access(bad, os.R_OK):
            pytest.skip("running as root")
    result = invoke(paths, "set", str(bad))
    assert result.exit_code == 1
    assert "bad.png" in result.stderr
    assert current_wallpaper(paths) == tmp_path / "blue.png"


def test_show(paths, tmp_path):
    result = invoke(paths, "show")
    assert result.exit_code == 1
    assert "tidewater-wallpaper set" in result.stderr
    image = png(tmp_path / "blue.png", BLUE)
    set_wallpaper(paths, image)
    result = invoke(paths, "show")
    assert (result.exit_code, result.stdout) == (0, f"{image}\n")


def test_dangling_is_no_wallpaper(paths, tmp_path):
    image = png(tmp_path / "blue.png", BLUE)
    set_wallpaper(paths, image)
    image.unlink()
    with pytest.raises(RefreshError, match="does not exist anymore"):
        current_wallpaper(paths)
    assert invoke(paths, "show").exit_code == 1


async def test_monitor_sees_each_set(paths, tmp_path):
    blue, red = png(tmp_path / "blue.png", BLUE), png(tmp_path / "red.png", RED)
    changes = []

    async def count():
        async for _ in watch(paths.wallpaper_link):
            changes.append(1)

    task = asyncio.create_task(count())
    try:
        await asyncio.sleep(0.3)
        for image in (blue, red, red):
            set_wallpaper(paths, image)
            await asyncio.sleep(0.6)
        assert len(changes) == 2  # the same image again is no change
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
