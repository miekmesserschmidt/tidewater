import typer

from tidewater.core.cli import Context, make_app, run_async
from tidewater.public_ip import refresh as refresh_

app = make_app("tidewater-public-ip", "Keep std/public-ip fresh.")


@app.command()
def refresh(ctx: typer.Context) -> None:
    """Fetch the public addresses, write cache/public-ip, ensure std/public-ip."""
    c: Context = ctx.obj
    run_async(refresh_.refresh(c.paths, c.config.public_ip))


def main() -> None:
    app()
