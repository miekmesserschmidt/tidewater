"""Command line interface (design 1.6).

Only the command surface exists so far. Each command is implemented in the milestone
named in its message; until then it exits with status 1.
"""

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
def daemon() -> None:
    """Run the daemon in the foreground."""
    _not_implemented("M2")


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
