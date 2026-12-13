# The NixOS module in VMs, against the fake providers of the end-to-end test.
{ self, pkgs }:

let
  port = 8099;
  base = "http://127.0.0.1:${toString port}";
  tests = "${self}/tests";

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

    # A key the daemons do not know.
    bad = {
      imports = [ common ];
      services.tidewater.settings.weather.colour = "blue";
    };
  };

  testScript = ''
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
        }, config(machine)

    with subtest("the chain runs for a user"):
        machine.wait_for_unit("fake-providers.service")
        for unit in ["tidewater-public-ip", "tidewater-location", "tidewater-weather"]:
            machine.wait_for_unit(f"{unit}.service", "alice")
        machine.wait_until_succeeds(f"test -f {state}/std/weather/meta", timeout=120)
        machine.succeed(f"readlink {state}/std/weather | grep -- -26.20/28.04")
        machine.succeed("su - alice -c 'tidewater-location --help'")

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
