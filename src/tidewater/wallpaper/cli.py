"""tidewater-wallpaper: which image is the wallpaper (design-wallpaper §2)."""

import os
from pathlib import Path
from typing import Annotated

import typer

from tidewater.core.cli import Context, fail, make_app
from tidewater.core.errors import InputMissingError, RefreshError
from tidewater.core.files import point_link_absolute
from tidewater.core.paths import Paths

app = make_app("tidewater-wallpaper", "Record which image is the wallpaper.")


def set_wallpaper(paths: Paths, image: Path) -> Path:
    """Point std/wallpaper at `image`, absolutely; returns the path linked to."""
    target = image.expanduser().resolve()
    if not target.is_file():
        raise RefreshError(f"{image} is not a file")
    if not os.access(target, os.R_OK):
        raise RefreshError(f"{image} is not readable")
    point_link_absolute(paths.wallpaper_link, target)
    return target


def current_wallpaper(paths: Paths) -> Path:
    """The image std/wallpaper points at; a missing or dangling link is no wallpaper."""
    try:
        target = Path(os.readlink(paths.wallpaper_link))
    except OSError:
        raise InputMissingError("no wallpaper; run tidewater-wallpaper set IMAGE") from None
    if not target.is_file():
        raise InputMissingError(f"the wallpaper {target} does not exist anymore")
    return target


@app.command("set")
def set_(
    ctx: typer.Context,
    image: Annotated[Path, typer.Argument(readable=False, help="The image file.")],
) -> None:
    """Make IMAGE the wallpaper: point std/wallpaper at it."""
    c: Context = ctx.obj
    try:
        set_wallpaper(c.paths, image)
    except RefreshError as e:
        raise fail(str(e)) from None


@app.command()
def show(ctx: typer.Context) -> None:
    """Print the path of the wallpaper."""
    c: Context = ctx.obj
    try:
        typer.echo(current_wallpaper(c.paths))
    except RefreshError as e:
        raise fail(str(e)) from None


def main() -> None:
    app()
