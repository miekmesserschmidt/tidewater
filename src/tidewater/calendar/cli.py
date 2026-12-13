"""tidewater-calendar (design-calendar §2)."""

import re
from typing import Annotated

import typer

from tidewater.calendar import refresh as refresh_
from tidewater.core.cli import Context, add_daemon, fail, make_app, run_async
from tidewater.core.color import rrggbb
from tidewater.core.daemon import Daemon
from tidewater.core.errors import RefreshError

app = make_app("tidewater-calendar", "Keep std/calendars fresh.")


def _name(name: str) -> str:
    if not re.fullmatch(r"[a-z0-9-]+", name):
        raise typer.BadParameter(
            f"{name!r} is not a calendar name (lower case, digits and '-')", param_hint="NAME"
        )
    return name


@app.command("set")
def set_(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="The calendar, e.g. work.")],
    source: Annotated[
        str | None,
        typer.Argument(
            metavar="[URL-OR-PATH]", help="An ics URL (http, https, webcal) or a local .ics file."
        ),
    ] = None,
    color: Annotated[str | None, typer.Option(help="A color like '#4285f4'.")] = None,
) -> None:
    """Add a calendar, or change its source or color. The daemon fetches it."""
    c: Context = ctx.obj
    _name(name)
    if color is not None:
        try:
            color = rrggbb(color)
        except ValueError as e:
            raise typer.BadParameter(str(e), param_hint="--color") from None
    if source is None and not (c.paths.calendar_dir(name) / "data").exists():
        if c.config.calendar.get(name) is None:
            raise typer.BadParameter(
                f"calendar {name} does not exist yet: give its URL or file",
                param_hint="URL-OR-PATH",
            )
    try:
        refresh_.set_calendar(c.paths, c.config.calendar, name, source, color)
    except RefreshError as e:
        raise fail(str(e)) from None


@app.command()
def rm(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="The calendar.")],
) -> None:
    """Remove a calendar and its data."""
    c: Context = ctx.obj
    try:
        refresh_.remove(c.paths, c.config.calendar, _name(name))
    except RefreshError as e:
        raise fail(str(e)) from None


@app.command()
def ls(ctx: typer.Context) -> None:
    """One line per calendar: name, origin, color and source (URLs shortened)."""
    c: Context = ctx.obj
    for data in refresh_.list_calendars(c.paths, c.config.calendar):
        typer.echo(f"{data.name}\t{data.origin}\t{data.color or '-'}\t{refresh_.describe(data)}")


@app.command()
def refresh(
    ctx: typer.Context,
    name: Annotated[str | None, typer.Argument(help="Only this calendar.")] = None,
) -> None:
    """Fetch the calendars (or NAME) and write their ics and events."""
    c: Context = ctx.obj
    if name is not None:
        _name(name)
        known = {d.name for d in refresh_.list_calendars(c.paths, c.config.calendar)}
        if name not in known:
            raise typer.BadParameter(f"no calendar named {name}", param_hint="NAME")
    run_async(refresh_.refresh(c.paths, c.config.calendar, name))


def setup(c: Context, cadence: int | None) -> Daemon:
    settings = c.config.calendar
    return Daemon(
        refresh=lambda: refresh_.refresh(c.paths, settings),
        cadence=settings.refresh_cadence if cadence is None else cadence,
        watch=(c.paths.calendars_link,),
        input_changed=lambda: refresh_.input_changed(c.paths, settings),
    )


add_daemon(app, setup)


def main() -> None:
    app()
