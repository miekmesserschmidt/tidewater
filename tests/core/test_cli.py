from importlib.metadata import entry_points

from typer.testing import CliRunner

from domeoftherock.cli import app


def test_help_lists_commands():
    result = CliRunner().invoke(app, ["--help"])
    assert result.exit_code == 0
    for command in ("daemon", "events", "refresh", "std"):
        assert command in result.output


def test_unimplemented_command_fails():
    result = CliRunner().invoke(app, ["events"])
    assert result.exit_code == 1


def test_plugin_entry_points_load():
    plugins = {ep.name: ep.load() for ep in entry_points(group="domeoftherock.plugins")}
    assert set(plugins) == {"location", "timezone", "weather", "sun"}
    for name, plugin in plugins.items():
        assert plugin.name == name
