from typing import Annotated

import typer

from tidewater.core.cli import Context, add_daemon, fail, make_app, run_async
from tidewater.core.daemon import Daemon
from tidewater.core.errors import RefreshError
from tidewater.location import refresh as refresh_
from tidewater.location.schema import ip_name, parse_key

app = make_app("tidewater-location", "Keep std/location fresh.")


@app.command()
def refresh(
    ctx: typer.Context,
    ip: Annotated[
        str | None,
        typer.Argument(help="Fill the cache for this address only; std/ is left alone."),
    ] = None,
) -> None:
    """Look up the location of the current public ip (or IP) and write it."""
    if ip is not None:
        try:
            ip = ip_name(ip)
        except ValueError:
            raise typer.BadParameter(f"{ip!r} is not an ip address", param_hint="IP") from None
    c: Context = ctx.obj
    run_async(refresh_.refresh(c.paths, ip))


@app.command()
def grab(
    ctx: typer.Context,
    query: Annotated[
        list[str] | None, typer.Argument(help='Place name, e.g. "springfield illinois".')
    ] = None,
    lat: Annotated[float | None, typer.Option(help="Latitude, with --lon and --as.")] = None,
    lon: Annotated[float | None, typer.Option(help="Longitude, with --lat and --as.")] = None,
    as_: Annotated[
        str | None, typer.Option("--as", help="Key for the coordinates: {country}/{city}.")
    ] = None,
) -> None:
    """Fetch a manual location into the cache and print its key."""
    coords = (lat, lon, as_)
    if query and any(v is not None for v in coords):
        raise typer.BadParameter("give a place name or --lat/--lon/--as, not both")
    c: Context = ctx.obj
    if query:
        key = run_async(refresh_.grab(c.paths, " ".join(query)))
    elif all(v is not None for v in coords):
        try:
            key = parse_key(as_)
        except ValueError as e:
            raise typer.BadParameter(str(e), param_hint="--as") from None
        key = run_async(refresh_.grab(c.paths, lat=lat, lon=lon, key=key))
    else:
        raise typer.BadParameter("give a place name, or all of --lat, --lon and --as")
    typer.echo(key)


@app.command("set")
def set_(
    ctx: typer.Context,
    target: Annotated[str, typer.Argument(help="'ip', or a grabbed {country}/{city}.")],
) -> None:
    """Point std/location at the public-ip location or at a manual one."""
    if target != "ip":
        try:
            parse_key(target)
        except ValueError as e:
            raise typer.BadParameter(str(e), param_hint="TARGET") from None
    c: Context = ctx.obj
    try:
        refresh_.set_(c.paths, target)
    except RefreshError as e:
        raise fail(str(e)) from None


def setup(c: Context, cadence: int | None) -> Daemon:
    return Daemon(
        refresh=lambda: refresh_.refresh(c.paths),
        cadence=c.config.location.refresh_cadence if cadence is None else cadence,
        watch=(c.paths.public_ip_link,),
        input_changed=lambda: refresh_.input_changed(c.paths),
    )


add_daemon(app, setup)


def main() -> None:
    app()
