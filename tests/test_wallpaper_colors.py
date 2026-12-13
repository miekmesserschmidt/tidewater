import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError
from support import png

from tidewater.core.config import ColorProfileSettings
from tidewater.wallpaper_colors import computer
from tidewater.wallpaper_colors.computer import ComputerError, argv
from tidewater.wallpaper_colors.schema import ComputerOutput, MaterialColors, image_hash

FIXTURES = Path(__file__).parent / "fixtures"
COMPUTER = FIXTURES / "computers" / "computer.py"
BLUE, RED = (30, 60, 200), (200, 30, 30)


def settings(behaviour, name=None, **kwargs):
    return ColorProfileSettings(
        name=name or behaviour,
        command=(sys.executable, str(COMPUTER), behaviour, "{image}"),
        **kwargs,
    )


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


# schema


def matugen(mode):
    """The recorded matugen 4.2.0 output, mapped as the example's jq filter does."""
    data = json.loads((FIXTURES / "matugen-4.2.0.json").read_text())
    return {
        "mode": mode,
        "colors": {k: v[mode]["color"] for k, v in data["colors"].items()},
        "palettes": {
            f"{palette}-{tone}": v["color"]
            for palette, tones in data["palettes"].items()
            for tone, v in tones.items()
        },
    }


@pytest.mark.parametrize("mode", ["dark", "light"])
def test_matugen_output_validates(mode):
    output = ComputerOutput.model_validate(matugen(mode))
    assert output.mode == mode
    assert output.colors.primary.startswith("#")
    assert output.colors.model_extra["source_color"] == "#1e5cc8"


def test_matugen_palettes():
    output = ComputerOutput.model_validate(matugen("dark"))
    data = json.loads((FIXTURES / "matugen-4.2.0.json").read_text())["palettes"]
    assert output.palettes.error_0 == data["error"]["0"]["color"]
    assert output.palettes.neutral_variant_90 == data["neutral_variant"]["90"]["color"]
    assert output.palettes.model_extra["primary-35"] == data["primary"]["35"]["color"]
    dumped = json.loads(output.model_dump_json())["palettes"]
    assert len(dumped) == 6 * 18
    assert "error-0" in dumped and "error_0" not in dumped


def palettes(**changes):
    data = matugen("dark")["palettes"]
    data.update(changes)
    return {k: v for k, v in data.items() if v is not None}


def test_palette_tone_missing():
    with pytest.raises(ValidationError, match="error-10"):
        ComputerOutput.model_validate(
            {"mode": "dark", "colors": colors(), "palettes": palettes(**{"error-10": None})}
        )


def test_palette_bad_color():
    with pytest.raises(ValidationError):
        ComputerOutput.model_validate(
            {"mode": "dark", "colors": colors(), "palettes": palettes(**{"primary-40": "blue"})}
        )
    with pytest.raises(ValidationError, match="primary-35"):
        ComputerOutput.model_validate(
            {"mode": "dark", "colors": colors(), "palettes": palettes(**{"primary-35": "blue"})}
        )


def test_palettes_required():
    with pytest.raises(ValidationError, match="palettes"):
        ComputerOutput.model_validate({"mode": "dark", "colors": colors()})


def colors(**changes):
    data = matugen("dark")["colors"]
    data.update(changes)
    return {k: v for k, v in data.items() if v is not None}


def test_upper_case_is_stored_lower_case():
    assert MaterialColors.model_validate(colors(primary="#ABCDEF")).primary == "#abcdef"
    extra = MaterialColors.model_validate(colors(source_color="#ABCDEF")).model_extra
    assert extra["source_color"] == "#abcdef"


@pytest.mark.parametrize("value", ["#abc", "abcdef", "rgb(1,2,3)", "blue", "#abcdeg", 123])
def test_bad_colors(value):
    with pytest.raises(ValidationError):
        MaterialColors.model_validate(colors(primary=value))


def test_missing_role():
    with pytest.raises(ValidationError, match="surface_tint"):
        MaterialColors.model_validate(colors(surface_tint=None))


def test_extra_non_color():
    with pytest.raises(ValidationError, match="shininess"):
        MaterialColors.model_validate(colors(shininess="high"))


def test_mode():
    with pytest.raises(ValidationError):
        ComputerOutput.model_validate({"mode": "dim", "colors": colors()})


def test_image_hash(tmp_path):
    blue = png(tmp_path / "blue.png", BLUE)
    copy = tmp_path / "copy.png"
    copy.write_bytes(blue.read_bytes())
    red = png(tmp_path / "red.png", RED)
    assert len(image_hash(blue)) == 16
    assert image_hash(blue) == image_hash(copy) != image_hash(red)


# computer


def test_argv(tmp_path):
    image = tmp_path / "a b.png"
    assert argv(("x", "--in={image}", "{image}"), image) == ["x", f"--in={image}", str(image)]
    assert argv(("x", "-v"), image) == ["x", "-v", str(image)]


@pytest.fixture
def image(tmp_path):
    return png(tmp_path / "blue.png", BLUE)


async def test_run(image):
    output = await computer.run(settings("dark"), image)
    assert output.mode == "dark"
    assert output.colors.primary == "#" + __import__("hashlib").sha256(
        image.read_bytes()).hexdigest()[:6]  # fmt: skip
    assert output.colors.model_extra["source_color"] == output.colors.primary


async def test_image_appended(image):
    profile = ColorProfileSettings(name="x", command=(sys.executable, str(COMPUTER), "light"))
    assert (await computer.run(profile, image)).mode == "light"


async def test_environment(image):
    assert (await computer.run(settings("env"), image)).colors.primary == "#00ff00"


async def test_stderr_is_logged(image, caplog):
    caplog.set_level("INFO")
    await computer.run(settings("dark"), image)
    assert "profile dark: computing dark" in caplog.text


async def test_failure_carries_stderr(image):
    with pytest.raises(
        ComputerError, match="profile fail: exit status 3: .*cannot read image; really not"
    ):
        await computer.run(settings("fail"), image)


async def test_timeout_kills(image, tmp_path, monkeypatch):
    monkeypatch.setenv("COMPUTER_PID_FILE", str(tmp_path / "pid"))
    with pytest.raises(ComputerError, match="no result within 0.5 s"):
        await computer.run(settings("hang", timeout=0.5), image)
    assert gone(int((tmp_path / "pid").read_text()))


@pytest.mark.parametrize(
    "behaviour, match", [("garbage", "invalid output"), ("partial", "invalid output")]
)
async def test_invalid_output(image, behaviour, match):
    with pytest.raises(ComputerError, match=match):
        await computer.run(settings(behaviour), image)


async def test_missing_executable(image):
    profile = ColorProfileSettings(name="nope", command=("/nonexistent/matugen",))
    with pytest.raises(ComputerError, match="cannot run /nonexistent/matugen"):
        await computer.run(profile, image)


async def test_cancel_kills_child(image, tmp_path, monkeypatch):
    pid_file = tmp_path / "pid"
    monkeypatch.setenv("COMPUTER_PID_FILE", str(pid_file))
    task = asyncio.create_task(computer.run(settings("hang"), image))
    for _ in range(100):
        if pid_file.exists() and pid_file.read_text():
            break
        await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert gone(int(pid_file.read_text()))


# refresh and profile commands

from typer.testing import CliRunner  # noqa: E402

from tidewater.core.config import Config, WallpaperColorsSettings  # noqa: E402
from tidewater.core.errors import RefreshError  # noqa: E402
from tidewater.core.files import point_link  # noqa: E402
from tidewater.core.paths import Paths  # noqa: E402
from tidewater.wallpaper.cli import set_wallpaper  # noqa: E402
from tidewater.wallpaper_colors.refresh import (  # noqa: E402
    input_changed,
    list_profiles,
    refresh,
    selected,
    set_profile,
)
from tidewater.wallpaper_colors.schema import ColorProfile  # noqa: E402

GREEN = (30, 200, 60)


@pytest.fixture
def paths(tmp_path):
    return Paths(tmp_path / "root")


@pytest.fixture
def runs(tmp_path, monkeypatch):
    """The behaviours the fixture computer ran, in order."""
    count = tmp_path / "runs"
    monkeypatch.setenv("COMPUTER_COUNT_FILE", str(count))
    return lambda: count.read_text().split() if count.exists() else []


def colors_settings(*profiles):
    return WallpaperColorsSettings(profile=profiles)


DARK_LIGHT = colors_settings(settings("dark"), settings("light", active=False))


def target(link):
    return Path(os.readlink(link))


def profile_at(link):
    return ColorProfile.model_validate_json(link.read_text())


async def test_default_refresh(paths, image, runs):
    set_wallpaper(paths, image)
    assert await refresh(paths, DARK_LIGHT) == ["dark"]
    assert runs() == ["dark"]  # light is inactive
    digest = image_hash(image)
    assert target(paths.color_profile_link) == Path("color-profile-of-wallpaper")
    assert target(paths.color_profile_of_wallpaper_link) == Path(
        f"../cache/color-profile-of-wallpaper/{digest}/dark"
    )
    assert target(paths.color_profile_name_link) == Path("../cache/color-profile-name")
    profile = profile_at(paths.color_profile_link)
    assert (profile.name, profile.mode, profile.image) == ("dark", "dark", digest)
    assert profile.wallpaper == str(image)
    assert profile.command == list(settings("dark").command)
    stored = json.loads(paths.color_profile_link.read_text())
    assert stored["palettes"]["primary-40"] == profile.colors.primary
    assert stored["palettes"]["primary-35"] == profile.colors.primary
    assert selected(paths, DARK_LIGHT) == "dark"


async def test_selected_inactive_profile_is_computed(paths, image, runs):
    set_wallpaper(paths, image)
    set_profile(paths, DARK_LIGHT, "light")
    await refresh(paths, DARK_LIGHT)
    assert sorted(runs()) == ["dark", "light"]
    assert profile_at(paths.color_profile_link).name == "light"


async def test_cache(paths, image, tmp_path, runs):
    set_wallpaper(paths, image)
    await refresh(paths, DARK_LIGHT)
    assert await refresh(paths, DARK_LIGHT) == []
    assert runs() == ["dark"]
    # A renamed copy shares the cache.
    copy = tmp_path / "copy.png"
    copy.write_bytes(image.read_bytes())
    set_wallpaper(paths, copy)
    assert await refresh(paths, DARK_LIGHT) == []
    # --force, or a changed command, runs it again.
    assert await refresh(paths, DARK_LIGHT, force=True) == ["dark"]
    changed = colors_settings(settings("dark", timeout=30).model_copy(
        update={"command": (*settings("dark").command, "--extra")}))  # fmt: skip
    assert await refresh(paths, changed) == ["dark"]
    assert runs() == ["dark", "dark", "dark"]


async def test_edited_image_is_new(paths, image, runs):
    set_wallpaper(paths, image)
    await refresh(paths, DARK_LIGHT)
    first = target(paths.color_profile_of_wallpaper_link)
    png(image, GREEN)  # edited in place
    assert input_changed(paths, DARK_LIGHT)
    await refresh(paths, DARK_LIGHT)
    assert target(paths.color_profile_of_wallpaper_link) != first


async def test_explicit_profile_or_image_fills_cache_only(paths, image, tmp_path, runs):
    set_wallpaper(paths, image)
    await refresh(paths, DARK_LIGHT)
    before = target(paths.color_profile_of_wallpaper_link)
    other = png(tmp_path / "red.png", RED)
    await refresh(paths, DARK_LIGHT, image=other)
    await refresh(paths, DARK_LIGHT, profile="light")
    await refresh(paths, DARK_LIGHT, profile="light", image=other)
    assert paths.color_profile_file(image_hash(other), "dark").exists()
    assert paths.color_profile_file(image_hash(other), "light").exists()
    assert paths.color_profile_file(image_hash(image), "light").exists()
    assert target(paths.color_profile_of_wallpaper_link) == before
    assert runs() == ["dark", "dark", "light", "light"]


async def test_other_profile_fails(paths, image):
    set_wallpaper(paths, image)
    config = colors_settings(settings("dark"), settings("fail"))
    with pytest.raises(RefreshError, match="profile fail: exit status 3"):
        await refresh(paths, config)
    assert profile_at(paths.color_profile_link).name == "dark"
    assert not paths.color_profile_file(image_hash(image), "fail").exists()


async def test_selected_profile_fails(paths, image, tmp_path):
    set_wallpaper(paths, image)
    config = colors_settings(settings("dark"), settings("fail", active=False))
    await refresh(paths, config)
    before = target(paths.color_profile_of_wallpaper_link)
    set_profile(paths, config, "fail")
    set_wallpaper(paths, png(tmp_path / "red.png", RED))
    with pytest.raises(RefreshError, match="profile fail"):
        await refresh(paths, config)
    assert target(paths.color_profile_of_wallpaper_link) == before


async def test_no_wallpaper_or_profiles(paths, image):
    with pytest.raises(RefreshError, match="no color profiles configured"):
        await refresh(paths, colors_settings())
    with pytest.raises(RefreshError, match="tidewater-wallpaper set"):
        await refresh(paths, DARK_LIGHT)
    set_wallpaper(paths, image)
    image.unlink()
    with pytest.raises(RefreshError, match="does not exist anymore"):
        await refresh(paths, DARK_LIGHT)


async def test_no_active_profile(paths, image):
    set_wallpaper(paths, image)
    with pytest.raises(RefreshError, match="no active color profile"):
        await refresh(paths, colors_settings(settings("dark", active=False)))


async def test_color_profile_link_created_once(paths, image):
    set_wallpaper(paths, image)
    point_link(paths.color_profile_link, paths.cache / "fixed-theme")
    await refresh(paths, DARK_LIGHT)
    assert target(paths.color_profile_link) == Path("../cache/fixed-theme")


def test_set_and_list(paths):
    with pytest.raises(RefreshError, match="no profile named nope .configured: dark, light."):
        set_profile(paths, DARK_LIGHT, "nope")
    assert [(p.name, p.active, p.selected) for p in list_profiles(paths, DARK_LIGHT)] == [
        ("dark", True, True), ("light", False, False)]  # fmt: skip
    set_profile(paths, DARK_LIGHT, "light")
    assert [p.selected for p in list_profiles(paths, DARK_LIGHT)] == [False, True]
    assert not (paths.cache / "color-profile-of-wallpaper").exists()  # computes nothing


def test_selected_profile_no_longer_configured(paths):
    set_profile(paths, DARK_LIGHT, "light")
    with pytest.raises(RefreshError, match="light is not configured"):
        selected(paths, colors_settings(settings("dark")))


def test_input_changed(paths, image, tmp_path):
    assert not input_changed(paths, DARK_LIGHT)  # no wallpaper
    set_wallpaper(paths, image)
    assert input_changed(paths, DARK_LIGHT)  # nothing computed
    asyncio.run(refresh(paths, DARK_LIGHT))
    assert not input_changed(paths, DARK_LIGHT)
    set_profile(paths, DARK_LIGHT, "light")
    assert input_changed(paths, DARK_LIGHT)
    set_profile(paths, DARK_LIGHT, "dark")
    assert not input_changed(paths, DARK_LIGHT)
    set_wallpaper(paths, png(tmp_path / "red.png", RED))
    assert input_changed(paths, DARK_LIGHT)


# cli

from tidewater.wallpaper_colors.cli import app  # noqa: E402


@pytest.fixture
def cli(paths, tmp_path):
    config = tmp_path / "config.toml"
    lines = []
    for name, behaviour, active in [("dark", "dark", True), ("light", "light", False)]:
        command = json.dumps([sys.executable, str(COMPUTER), behaviour, "{image}"])
        lines.append(f'[[wallpaper-colors.profile]]\nname = "{name}"\ncommand = {command}\n'
                     f"active = {str(active).lower()}\n")  # fmt: skip
    config.write_text("\n".join(lines))

    def invoke(*args):
        return CliRunner().invoke(app, ["--root", str(paths.root), "--config", str(config), *args])

    return invoke


def test_cli(cli, paths, image):
    assert cli("refresh").exit_code == 1  # no wallpaper
    set_wallpaper(paths, image)
    assert cli("refresh").exit_code == 0
    result = cli("profile", "list")
    assert result.stdout == "* dark active\n  light inactive\n"
    assert cli("profile", "set", "light").exit_code == 0
    assert cli("profile", "set", "nope").exit_code == 1
    assert cli("refresh").exit_code == 0
    assert profile_at(paths.color_profile_link).name == "light"


@pytest.mark.parametrize(
    "args", [["--profile", "nope"], ["--image", "/nonexistent.png"], ["extra"]]
)
def test_cli_usage_errors(cli, args):
    assert cli("refresh", *args).exit_code == 2


# daemon, with real watches


async def wait_for(condition, timeout=10.0):
    for _ in range(int(timeout / 0.05)):
        if condition():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("condition not met")


async def test_daemon(paths, tmp_path, runs):
    from tidewater.core.cli import Context
    from tidewater.core.daemon import Loop
    from tidewater.wallpaper_colors.cli import setup

    config = Config(wallpaper_colors=DARK_LIGHT)
    blue, red = image_path = png(tmp_path / "blue.png", BLUE), png(tmp_path / "red.png", RED)
    del image_path
    task = asyncio.create_task(Loop(setup(Context(paths, config), None)).run())

    def pointing_at(image, profile):
        try:
            return target(paths.color_profile_of_wallpaper_link).parts[-2:] == (
                image_hash(image), profile)  # fmt: skip
        except OSError:
            return False

    try:
        await asyncio.sleep(0.5)
        assert runs() == []  # started before std/wallpaper: waits
        set_wallpaper(paths, blue)
        await wait_for(lambda: pointing_at(blue, "dark"))

        set_wallpaper(paths, red)
        await wait_for(lambda: pointing_at(red, "dark"))
        set_wallpaper(paths, red)  # the same image: nothing to do
        await asyncio.sleep(0.8)
        assert runs() == ["dark", "dark"]

        set_profile(paths, DARK_LIGHT, "light")
        await wait_for(lambda: pointing_at(red, "light"))
        set_profile(paths, DARK_LIGHT, "light")
        await asyncio.sleep(0.8)
        assert runs() == ["dark", "dark", "light"]

        set_profile(paths, DARK_LIGHT, "dark")
        set_wallpaper(paths, blue)  # back to the first: from the cache
        await wait_for(lambda: pointing_at(blue, "dark"))
        await asyncio.sleep(0.5)
        assert runs() == ["dark", "dark", "light"]
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_sigterm_kills_running_computer(paths, image, tmp_path, monkeypatch):
    from tidewater.core.daemon import Daemon, serve

    pid_file = tmp_path / "pid"
    monkeypatch.setenv("COMPUTER_PID_FILE", str(pid_file))
    set_wallpaper(paths, image)
    config = colors_settings(settings("hang"))
    daemon = Daemon(refresh=lambda: refresh(paths, config), cadence=0)
    task = asyncio.create_task(serve(daemon))
    await wait_for(lambda: pid_file.exists() and pid_file.read_text())
    os.kill(os.getpid(), __import__("signal").SIGTERM)
    await asyncio.wait_for(task, 5)
    assert gone(int(pid_file.read_text()))
    assert not (paths.cache / "color-profile-of-wallpaper").exists()


# tidewater-matugen-to-color-schema

from tidewater.wallpaper_colors.matugen import ConversionError, convert  # noqa: E402


def recorded_matugen():
    return json.loads((FIXTURES / "matugen-4.2.0.json").read_text())


@pytest.mark.parametrize("mode", ["dark", "light"])
def test_convert_equals_jq_mapping(mode):
    """The same result as the jq filter of the design (see matugen() above)."""
    assert convert(recorded_matugen(), mode) == ComputerOutput.model_validate(matugen(mode))


def test_convert_mode_from_matugen():
    data = recorded_matugen()
    assert convert(data).mode == "dark"  # matugen ran in dark mode
    data["mode"] = "light"
    assert convert(data).colors == convert(recorded_matugen(), "light").colors


@pytest.mark.parametrize(
    "change, match",
    [
        (lambda d: d.pop("colors"), "not matugen JSON"),
        (lambda d: d.update(mode="dim"), "no mode"),
        (lambda d: d["colors"]["primary"].pop("dark"), "missing 'dark'"),
        (lambda d: d["palettes"]["error"].pop("10"), "error-10"),
        (lambda d: d["colors"].pop("scrim"), "scrim"),
    ],
)
def test_convert_errors(change, match):
    data = recorded_matugen()
    change(data)
    with pytest.raises(ConversionError, match=match):
        convert(data)


def test_converter_executable():
    from support import executable

    data = (FIXTURES / "matugen-4.2.0.json").read_bytes()
    result = subprocess.run(
        [executable("tidewater-matugen-to-color-schema"), "--mode", "light"],
        input=data, capture_output=True,
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    assert ComputerOutput.model_validate_json(result.stdout) == convert(recorded_matugen(), "light")
    bad = subprocess.run(
        [executable("tidewater-matugen-to-color-schema")], input=b"<html>", capture_output=True
    )
    assert bad.returncode == 1
    assert b"stdin is not JSON" in bad.stderr


async def test_converter_in_a_profile_command(image):
    """A command shaped like the documented one, with a fake matugen."""
    from support import executable

    fake_matugen = f"cat {FIXTURES / 'matugen-4.2.0.json'}"
    converter = executable("tidewater-matugen-to-color-schema")
    profile = ColorProfileSettings(
        name="matugen-light",
        command=(
            "sh",
            "-c",
            f'test -f "$1" && {fake_matugen} | {converter} --mode light',
            "sh",
            "{image}",
        ),
    )
    output = await computer.run(profile, image)
    assert output == convert(recorded_matugen(), "light")
