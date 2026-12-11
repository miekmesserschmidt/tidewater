import pytest

from domeoftherock.config import ConfigError, enabled, load, section
from domeoftherock.host import discover


def test_missing_file_means_defaults(tmp_path):
    config = load(tmp_path / "config.toml")
    assert config == {}
    assert enabled(config, "weather")
    assert section(config, "weather") == {}


def test_plugin_tables(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[weather]\nenabled = false\n\n[location]\nurl = "https://x"\n')
    config = load(path)
    assert not enabled(config, "weather")
    assert enabled(config, "location")
    assert section(config, "location") == {"url": "https://x"}


@pytest.mark.parametrize(
    "text, message",
    [
        ("[weather\n", "config.toml"),
        ("weather = 1\n", "weather must be a table"),
        ('[weather]\nenabled = "no"\n', "weather.enabled must be true or false"),
    ],
)
def test_bad_config_is_reported(tmp_path, text, message):
    path = tmp_path / "config.toml"
    path.write_text(text)
    with pytest.raises(ConfigError, match=message):
        load(path)


def test_discover_skips_disabled_plugins():
    plugins = discover({"weather": {"enabled": False}})
    assert [p.name for p in plugins] == ["location", "sun", "timezone"]
