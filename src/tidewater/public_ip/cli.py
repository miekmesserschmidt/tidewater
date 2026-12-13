import typer

from tidewater.core.cli import Context, add_daemon, make_app, run_async
from tidewater.core.daemon import Daemon
from tidewater.public_ip import refresh as refresh_

app = make_app("tidewater-public-ip", "Keep std/public-ip fresh.")


@app.command()
def refresh(ctx: typer.Context) -> None:
    """Fetch the public addresses, write cache/public-ip, ensure std/public-ip."""
    c: Context = ctx.obj
    run_async(refresh_.refresh(c.paths, c.config.public_ip))


def setup(c: Context, cadence: int | None) -> Daemon:
    settings = c.config.public_ip
    carry = refresh_.Carry()
    return Daemon(
        refresh=lambda: refresh_.refresh(c.paths, settings, carry=carry),
        cadence=settings.refresh_cadence if cadence is None else cadence,
    )


add_daemon(app, setup)


def main() -> None:
    app()
