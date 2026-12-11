"""Command line interface (design 1.6).

Commands not implemented yet name the milestone that adds them and exit with status 1.
"""

import logging
from pathlib import Path
from typing import Annotated

import typer

from domeoftherock import paths

app = typer.Typer(no_args_is_help=True)
std_app = typer.Typer(no_args_is_help=True, help="Manage the std links.")
app.add_typer(std_app, name="std")


def _not_implemented(milestone: str) -> None:
    typer.echo(f"not implemented yet ({milestone})", err=True)
    raise typer.Exit(1)


@app.callback()
def main(
    ctx: typer.Context,
    root: Annotated[
        Path | None,
        typer.Option(
            help="Root of the tree. Defaults to $DOMEOFTHEROCK_ROOT, "
            "then $XDG_STATE_HOME/domeoftherock."
        ),
    ] = None,
) -> None:
    """Control a desktop environment through a tree of files."""
    ctx.obj = paths.resolve(root)


@app.command()
def daemon(ctx: typer.Context) -> None:
    """Run the daemon in the foreground."""
    # Imported here so the client commands don't pay for loading httpx.
    from domeoftherock import daemon
    from domeoftherock.config import ConfigError

    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )
    try:
        daemon.run(ctx.obj)
    except ConfigError as e:
        typer.echo(e, err=True)
        raise typer.Exit(1) from e


@app.command()
def events() -> None:
    """Print bus events as they happen, one JSON object per line."""
    _not_implemented("M4")


@app.command()
def refresh(
    plugin: Annotated[
        str | None, typer.Argument(help="Plugin to refresh. All if omitted.")
    ] = None,
) -> None:
    """Run a plugin's update now."""
    _not_implemented("M4")


@std_app.command("set")
def std_set(
    link: Annotated[str, typer.Argument(help="Std link, for example location.")],
    target: Annotated[
        str, typer.Argument(help="Name to point it at, for example system.")
    ],
) -> None:
    """Re-point a std link."""
    _not_implemented("M4")
