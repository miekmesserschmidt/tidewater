# The NixOS module in VMs, against the fake providers of the end-to-end test.
{ self, pkgs }:

let
  port = 8099;
  base = "http://127.0.0.1:${toString port}";
  tests = "${self}/tests";

  # A small PNG, written with the stdlib helper of the test suite.
  makePng = pkgs.writeScript "make-png" ''
    #!${pkgs.python3}/bin/python3
    import sys
    from pathlib import Path
    sys.path.insert(0, "${tests}")
    from support import png
    png(Path(sys.argv[1]), (30, 60, 200))
  '';

  # Every machine: the module, one lingering user (so the user services start
  # without a login), and the fake providers.
  common = {
    imports = [ self.nixosModules.default ];
    services.tidewater.enable = true;
    users.users.alice = {
      isNormalUser = true;
      linger = true;
    };
    systemd.services.fake-providers = {
      wantedBy = [ "multi-user.target" ];
      serviceConfig.ExecStart = "${pkgs.python3}/bin/python3 ${tests}/fake_providers.py ${toString port}";
    };
    systemd.user.services = pkgs.lib.genAttrs
      [ "tidewater-public-ip" "tidewater-location" "tidewater-weather" ]
      (_: {
        environment = {
          TIDEWATER_IPV4_URL = "${base}/ipv4";
          TIDEWATER_IPV6_URL = "${base}/ipv6";
          TIDEWATER_IPWHOIS_URL = "${base}/ipwhois/";
          TIDEWATER_GEOCODE_URL = "${base}/geocode";
          TIDEWATER_FORECAST_URL = "${base}/forecast";
        };
      });
  };
in
pkgs.testers.runNixOSTest {
  name = "tidewater";

  nodes = {
    # The defaults, with one key overridden.
    machine = {
      imports = [ common ];
      services.tidewater.settings.weather.refresh-cadence = 5;
      services.tidewater.daemons = [
        "public-ip"
        "location"
        "weather"
        "wallpaper-colors"
        "calendar"
      ];
      services.tidewater.settings.calendar.source = [
        {
          name = "work";
          # A private URL, kept out of the config: only the file's path is there.
          url-file = "${pkgs.writeText "work-calendar-url" "${base}/calendars/vm-secret-token.ics"}";
          color = "#4285f4";
        }
      ];
      services.tidewater.settings.wallpaper-colors.profile = [
        {
          name = "dark";
          # The recorded matugen output, through the converter: checks that
          # tidewater's own commands are on the daemon's PATH.
          command = [
            "sh"
            "-c"
            "test -f \"$1\" && cat ${tests}/fixtures/matugen-4.2.0.json | tidewater-matugen-to-color-schema --mode dark"
            "sh"
            "{image}"
          ];
        }
      ];
      specialisation.changed.configuration = {
        services.tidewater.settings.weather.refresh-cadence = pkgs.lib.mkForce 6;
      };
    };

    # A config file of your own.
    custom = {
      imports = [ common ];
      services.tidewater.configFile = pkgs.writeText "tidewater.toml" ''
        [weather]
        forecast-days = 3
      '';
    };

    # The default install: `services.tidewater.enable = true` and nothing else.
    plain = {
      imports = [ common ];
    };

    # A key the daemons do not know.
    bad = {
      imports = [ common ];
      services.tidewater.settings.weather.colour = "blue";
    };
  };

  testScript = ''
    import json
    import tomllib

    def config(node):
        return tomllib.loads(node.succeed("cat /etc/xdg/tidewater/config.toml"))

    state = "/home/alice/.local/state/tidewater"
    start_all()

    with subtest("settings are merged over the defaults"):
        machine.wait_for_unit("multi-user.target")
        assert config(machine) == {
            "public-ip": {"refresh-cadence": 10},
            "location": {"refresh-cadence": 0},
            "weather": {"refresh-cadence": 5, "forecast-days": 7, "history-days": 7},
            "wallpaper-colors": config(machine)["wallpaper-colors"],
            "calendar": config(machine)["calendar"],
        }, config(machine)
        calendar = config(machine)["calendar"]
        assert (calendar["refresh-cadence"], calendar["past-days"], calendar["future-days"]) == (5, 7, 60)
        assert [s["name"] for s in calendar["source"]] == ["work"]
        assert [p["name"] for p in config(machine)["wallpaper-colors"]["profile"]] == ["dark"]

    with subtest("the chain runs for a user"):
        machine.wait_for_unit("fake-providers.service")
        for unit in ["tidewater-public-ip", "tidewater-location", "tidewater-weather"]:
            machine.wait_for_unit(f"{unit}.service", "alice")
        machine.wait_until_succeeds(f"test -f {state}/std/weather/meta", timeout=120)
        machine.succeed(f"readlink {state}/std/weather | grep -- -26.20/28.04")
        machine.succeed("su - alice -c 'tidewater-location --help'")

    with subtest("a config calendar with a url-file"):
        machine.wait_for_unit("tidewater-calendar.service", "alice")
        machine.wait_until_succeeds(f"test -f {state}/std/calendars/work/events", timeout=60)
        events = json.loads(machine.succeed(f"cat {state}/std/calendars/work/events"))
        assert events["color"] == "#4285f4", events["color"]
        assert "vm-secret-token meeting" in {e["summary"] for e in events["events"]}, events
        machine.fail("grep -r vm-secret-token /etc/xdg/tidewater")
        machine.fail(f"grep -r vm-secret-token {state}/cache/calendars/work/data")
        machine.fail("journalctl -o cat | grep vm-secret-token")
        listed = machine.succeed("su - alice -c 'tidewater-calendar ls'")
        assert "url-file" in listed and "vm-secret-token" not in listed, listed

    with subtest("a wallpaper gets a color profile"):
        machine.wait_for_unit("tidewater-wallpaper-colors.service", "alice")
        machine.succeed("test -f /run/current-system/sw/share/tidewater/wallpaper.png")
        machine.succeed("test -f /run/current-system/sw/share/tidewater/config.toml")
        machine.succeed("su - alice -c '${makePng} /home/alice/blue.png'")
        machine.succeed("su - alice -c 'tidewater-wallpaper set /home/alice/blue.png'")
        machine.wait_until_succeeds(f"test -f {state}/std/color-profile", timeout=60)
        profile = json.loads(machine.succeed(f"cat {state}/std/color-profile"))
        assert profile["name"] == "dark" and profile["mode"] == "dark", profile
        assert "error-0" in profile["palettes"], profile["palettes"]
        assert profile["wallpaper"] == "/home/alice/blue.png", profile

    with subtest("the shipped matugen profiles run with the packaged command"):
        shipped = "${self.packages.${pkgs.stdenv.hostPlatform.system}.default}/share/tidewater/config.toml"
        for mode in ["dark", "light"]:
            machine.succeed(
                f"su - alice -c 'tidewater-wallpaper-colors --config {shipped} refresh "
                f"--image /home/alice/blue.png --profile matugen-{mode}'"
            )
            stored = machine.succeed(
                f"find {state}/cache/color-profile-of-wallpaper -path '*/matugen-{mode}' -type f"
            ).strip()
            profile = json.loads(machine.succeed(f"cat {stored}"))
            assert profile["mode"] == mode and len(profile["palettes"]) >= 78, profile["mode"]

    with subtest("a rebuild with new settings restarts the daemons"):
        def pid():
            return machine.succeed(
                "su - alice -c 'XDG_RUNTIME_DIR=/run/user/$(id -u) "
                "systemctl --user show -p MainPID --value tidewater-weather'"
            ).strip()
        before = pid()
        machine.succeed("/run/current-system/specialisation/changed/bin/switch-to-configuration test")
        machine.wait_until_succeeds(f"test $(su - alice -c 'XDG_RUNTIME_DIR=/run/user/$(id -u) systemctl --user show -p MainPID --value tidewater-weather') != {before}", timeout=30)
        assert config(machine)["weather"]["refresh-cadence"] == 6

    with subtest("the default install: shipped config, matugen profiles, quiet until a wallpaper"):
        plain.wait_for_unit("multi-user.target")
        plain.succeed("cmp /etc/xdg/tidewater/config.toml ${../config/config.toml}")
        plain.wait_for_unit("tidewater-wallpaper-colors.service", "alice")
        plain.wait_until_succeeds(
            "journalctl _UID=$(id -u alice) _SYSTEMD_USER_UNIT=tidewater-wallpaper-colors.service -o cat "
            "| grep 'waiting: no wallpaper'",
            timeout=60,
        )
        plain.succeed("su - alice -c 'tidewater-wallpaper set /run/current-system/sw/share/tidewater/wallpaper.png'")
        plain.wait_until_succeeds(f"test -f {state}/std/color-profile", timeout=120)
        profile = json.loads(plain.succeed(f"cat {state}/std/color-profile"))
        assert profile["name"] == "matugen-dark" and profile["mode"] == "dark", profile["name"]
        plain.succeed(f"test $(find {state}/cache/color-profile-of-wallpaper -type f | wc -l) = 2")
        journal = plain.succeed(
            "journalctl _UID=$(id -u alice) _SYSTEMD_USER_UNIT=tidewater-wallpaper-colors.service -o cat"
        )
        assert "refresh failed" not in journal, journal
        assert journal.count("waiting: no wallpaper") == 1, journal

    with subtest("configFile replaces the settings"):
        custom.wait_for_unit("multi-user.target")
        assert config(custom) == {"weather": {"forecast-days": 3}}, config(custom)
        custom.wait_for_unit("tidewater-weather.service", "alice")

    with subtest("an unknown key fails the unit, with the reason in the journal"):
        bad.wait_for_unit("multi-user.target")
        bad.wait_until_succeeds(
            "journalctl _UID=$(id -u alice) _SYSTEMD_USER_UNIT=tidewater-weather.service -o cat "
            "| grep 'weather.colour'",
            timeout=60,
        )
  '';
}
