from typing import Annotated

import typer

from tidewater.core.cli import Context, add_daemon, make_app, run_async
from tidewater.core.daemon import Daemon
from tidewater.location.schema import ip_name, parse_key
from tidewater.weather import refresh as refresh_

app = make_app("tidewater-weather", "Keep std/weather fresh.")


def _coords(values: list[str]) -> tuple[float, float]:
    try:
        lat, lon = (float(v) for v in values)
    except ValueError:
        raise typer.BadParameter(f"expected LAT LON, got {' '.join(values)!r}") from None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise typer.BadParameter(f"{lat} {lon} is not a place on earth")
    return lat, lon


# Negative coordinates (`refresh -33.87 151.21`) look like options to Click.
@app.command(context_settings={"ignore_unknown_options": True})
def refresh(
    ctx: typer.Context,
    coords: Annotated[
        list[str] | None, typer.Argument(metavar="[LAT LON]", help="Fill this place only.")
    ] = None,
    ip: Annotated[
        str | None, typer.Option("--ip", help="Fill the place of a cached public-ip location.")
    ] = None,
    named: Annotated[
        str | None, typer.Option("--named", help="Fill the place of a grabbed {country}/{city}.")
    ] = None,
) -> None:
    """Fetch the weather and write cache/weather/{lat}/{lon}."""
    coords = coords or None
    given = [x for x in (coords, ip, named) if x is not None]
    if len(given) > 1:
        raise typer.BadParameter("give coordinates, --ip or --named, not more than one")
    if coords is not None and len(coords) != 2:
        raise typer.BadParameter(f"expected LAT LON, got {' '.join(coords)!r}")
    try:
        place = dict(
            coords=_coords(coords) if coords else None,
            ip=ip_name(ip) if ip is not None else None,
            named=parse_key(named) if named is not None else None,
        )
    except ValueError as e:
        raise typer.BadParameter(str(e)) from None
    c: Context = ctx.obj
    run_async(refresh_.refresh(c.paths, c.config.weather, **place))


def setup(c: Context, cadence: int | None) -> Daemon:
    return Daemon(
        refresh=lambda: refresh_.refresh(c.paths, c.config.weather),
        cadence=c.config.weather.refresh_cadence if cadence is None else cadence,
        watch=(c.paths.location_link,),
        input_changed=lambda: refresh_.input_changed(c.paths),
    )


add_daemon(app, setup)


def main() -> None:
    app()
