"""The command line every executable shares (§3.1)."""

import asyncio
import logging
import sys
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

import typer

from tidewater.core import config as config_
from tidewater.core import daemon as daemon_
from tidewater.core.config import Config
from tidewater.core.daemon import Daemon
from tidewater.core.errors import RefreshError
from tidewater.core.paths import Paths, resolve_root


@dataclass(frozen=True)
class Context:
    paths: Paths
    config: Config


def fail(message: str) -> typer.Exit:
    typer.echo(message, err=True)
    return typer.Exit(1)


def make_app(name: str, help: str) -> typer.Typer:
    app = typer.Typer(
        name=name,
        help=help,
        no_args_is_help=True,
        add_completion=False,
        pretty_exceptions_enable=False,
    )

    @app.callback()
    def common(
        ctx: typer.Context,
        root: Annotated[
            Path | None, typer.Option(help="State directory; overrides config and environment.")
        ] = None,
        config: Annotated[
            Path | None, typer.Option(help="Config file instead of the XDG lookup.")
        ] = None,
    ) -> None:
        logging.basicConfig(
            level=logging.INFO, stream=sys.stderr, format=f"{name}: %(message)s", force=True
        )
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("watchfiles").setLevel(logging.WARNING)
        try:
            loaded = config_.load(config)
        except RefreshError as e:
            raise fail(str(e)) from None
        ctx.obj = Context(paths=Paths(resolve_root(root, loaded.root)), config=loaded)

    return app


def run_async(coro: Coroutine[Any, Any, Any]) -> Any:
    """Run the work of a command; a RefreshError is "reason on stderr, exit 1"."""
    try:
        return asyncio.run(coro)
    except RefreshError as e:
        raise fail(str(e)) from None


def add_daemon(app: typer.Typer, setup: Callable[[Context, int | None], Daemon]) -> None:
    """Add `daemon [--refresh-cadence MINUTES]`; `setup` builds the daemon from the
    context and the cadence given on the command line (None: use the config)."""

    @app.command()
    def daemon(
        ctx: typer.Context,
        refresh_cadence: Annotated[
            int | None,
            typer.Option(min=0, help="Minutes between timed refreshes; 0 disables the timer."),
        ] = None,
    ) -> None:
        """Run forever: refresh on start, on the timer, and when the input changes."""
        asyncio.run(daemon_.serve(setup(ctx.obj, refresh_cadence)))


def not_implemented(name: str) -> typer.Typer:
    """Placeholder app for executables of later phases."""
    app = typer.Typer(name=name, add_completion=False, pretty_exceptions_enable=False)

    @app.command()
    def main() -> None:
        """Not implemented yet."""
        raise fail(f"{name}: not implemented")

    return app
