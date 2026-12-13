"""tidewater-wallpaper-colors (design-wallpaper §3)."""

from pathlib import Path
from typing import Annotated

import typer

from tidewater.core.cli import Context, add_daemon, fail, make_app, run_async
from tidewater.core.daemon import Daemon
from tidewater.core.errors import RefreshError
from tidewater.wallpaper_colors import refresh as refresh_

app = make_app("tidewater-wallpaper-colors", "Keep std/color-profile in step with the wallpaper.")
profile_app = typer.Typer(
    help="List and select color profiles.", no_args_is_help=True, add_completion=False
)
app.add_typer(profile_app, name="profile")


@app.command()
def refresh(
    ctx: typer.Context,
    profile: Annotated[
        str | None, typer.Option(help="Compute only this profile; std/ is left alone.")
    ] = None,
    image: Annotated[
        Path | None,
        typer.Option(readable=False, help="Compute for this image; std/ is left alone."),
    ] = None,
    force: Annotated[bool, typer.Option(help="Compute even when cached.")] = False,
) -> None:
    """Compute color profiles of the wallpaper (or IMAGE) into the cache."""
    c: Context = ctx.obj
    settings = c.config.wallpaper_colors
    if profile is not None and settings.get(profile) is None:
        raise typer.BadParameter(f"no profile named {profile}", param_hint="--profile")
    if image is not None and not image.expanduser().is_file():
        raise typer.BadParameter(f"{image} is not a file", param_hint="--image")
    run_async(refresh_.refresh(c.paths, settings, profile=profile, image=image, force=force))


@profile_app.command("list")
def list_(ctx: typer.Context) -> None:
    """One line per configured profile; * marks the selected one."""
    c: Context = ctx.obj
    for p in refresh_.list_profiles(c.paths, c.config.wallpaper_colors):
        typer.echo(f"{'*' if p.selected else ' '} {p.name} {'active' if p.active else 'inactive'}")


@profile_app.command("set")
def set_(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="A configured profile.")],
) -> None:
    """Select a profile; the daemon (or refresh) computes it."""
    c: Context = ctx.obj
    try:
        refresh_.set_profile(c.paths, c.config.wallpaper_colors, name)
    except RefreshError as e:
        raise fail(str(e)) from None


def setup(c: Context, cadence: int | None) -> Daemon:
    settings = c.config.wallpaper_colors
    return Daemon(
        refresh=lambda: refresh_.refresh(c.paths, settings),
        cadence=settings.refresh_cadence if cadence is None else cadence,
        watch=(c.paths.wallpaper_link, c.paths.color_profile_name_link),
        input_changed=lambda: refresh_.input_changed(c.paths, settings),
    )


add_daemon(app, setup)


def main() -> None:
    app()
