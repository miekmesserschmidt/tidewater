"""tidewater-matugen-to-color-schema: matugen's JSON on stdin, a profile on stdout.

For use in a profile command instead of jq:

    matugen image "$1" --dry-run --json hex --source-color-index 0 \\
        | tidewater-matugen-to-color-schema
"""

import json
import sys
from typing import Annotated, Any, Literal

import typer
from pydantic import ValidationError

from tidewater.wallpaper_colors.schema import ComputerOutput

app = typer.Typer(
    name="tidewater-matugen-to-color-schema",
    add_completion=False,
    pretty_exceptions_enable=False,
)


class ConversionError(Exception):
    pass


def convert(data: Any, mode: str | None = None) -> ComputerOutput:
    """matugen 4's `--json hex` output → the color schema of a profile computer.

    matugen gives every role and palette tone a color per mode:
    `{"colors": {"primary": {"dark": {"color": "#b0c6ff"}, "light": {...}}},
      "palettes": {"error": {"10": {"color": "#410002"}}}, "mode": "dark"}`.
    """
    if not isinstance(data, dict) or not isinstance(data.get("colors"), dict):
        raise ConversionError("not matugen JSON output (no 'colors' object)")
    mode = mode or data.get("mode")
    if mode not in ("dark", "light"):
        raise ConversionError(f"no mode: give --mode dark or --mode light (matugen says {mode!r})")
    try:
        colors = {role: value[mode]["color"] for role, value in data["colors"].items()}
        palettes = {
            f"{palette}-{tone}": value["color"]
            for palette, tones in (data.get("palettes") or {}).items()
            for tone, value in tones.items()
        }
    except (KeyError, TypeError, AttributeError) as e:
        raise ConversionError(f"unexpected matugen JSON: missing {e}") from None
    try:
        return ComputerOutput.model_validate({"mode": mode, "colors": colors, "palettes": palettes})
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        raise ConversionError(f"{e.error_count()} errors; {where}: {first['msg']}") from None


@app.command()
def main_(
    mode: Annotated[
        Literal["dark", "light"] | None,
        typer.Option(help="The mode to take; default: the one matugen ran with."),
    ] = None,
) -> None:
    """Read matugen's `--json hex` output on stdin, print a color profile on stdout."""
    try:
        data = json.load(sys.stdin)
    except ValueError as e:
        typer.echo(f"tidewater-matugen-to-color-schema: stdin is not JSON: {e}", err=True)
        raise typer.Exit(1) from None
    try:
        output = convert(data, mode)
    except ConversionError as e:
        typer.echo(f"tidewater-matugen-to-color-schema: {e}", err=True)
        raise typer.Exit(1) from None
    typer.echo(output.model_dump_json())


def main() -> None:
    app()
