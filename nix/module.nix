{ self }:
{
  config,
  lib,
  pkgs,
  ...
}:

let
  cfg = config.services.tidewater;
  toml = pkgs.formats.toml { };
  daemons = [
    "public-ip"
    "location"
    "weather"
    "wallpaper-colors"
    "calendar"
  ];
  colorsEnabled = lib.elem "wallpaper-colors" cfg.daemons;

  # The shipped defaults (config/config.toml), installed as they are when
  # nothing is set, and the base that `settings` is merged over otherwise.
  # No `root`: each user keeps ~/.local/state/tidewater.
  defaultConfig = ../config/config.toml;
  defaults = lib.importTOML defaultConfig;
  merged = lib.recursiveUpdate defaults cfg.settings;

  configFile =
    if cfg.configFile != null then
      cfg.configFile
    else if cfg.settings == { } then
      defaultConfig
    else
      toml.generate "tidewater-config.toml" merged;
in
{
  options.services.tidewater = {
    enable = lib.mkEnableOption "the tidewater daemons, as systemd user services for every user";

    package = lib.mkOption {
      type = lib.types.package;
      default = self.packages.${pkgs.stdenv.hostPlatform.system}.default;
      defaultText = lib.literalExpression "tidewater.packages.\${system}.default";
      description = "The tidewater package.";
    };

    settings = lib.mkOption {
      inherit (toml) type;
      default = { };
      example = lib.literalExpression ''
        {
          weather.forecast-days = 3;
          location.refresh-cadence = 60;
        }
      '';
      description = ''
        Settings written to `/etc/xdg/tidewater/config.toml`, merged key by key
        over the shipped defaults in `config/config.toml` of the tidewater
        repository: refresh every 10 (public ip) and 30 (weather) minutes,
        location only when the public ip changes, 7 days of forecast and
        history, and two matugen color profiles, `matugen-dark` and
        `matugen-light`. A list (such as `wallpaper-colors.profile`) replaces
        the default list as a whole. With nothing set, that file is installed
        as it is, comments included.

        The keys are checked when a daemon starts; an unknown key makes the
        unit fail with the reason in the journal.
      '';
    };

    configFile = lib.mkOption {
      type = lib.types.nullOr lib.types.path;
      default = null;
      example = lib.literalExpression ''./tidewater.toml'';
      description = ''
        A config.toml to use instead of {option}`services.tidewater.settings`.
        A path in your configuration is copied into the store; a string such
        as `"/home/me/tidewater.toml"` is linked as is, so it can be edited
        without a rebuild (restart the daemons afterwards).
      '';
    };

    daemons = lib.mkOption {
      type = lib.types.listOf (lib.types.enum daemons);
      default = daemons;
      example = [
        "public-ip"
        "location"
        "weather"
      ];
      description = ''
        The daemons to run; all five by default. `wallpaper-colors` waits
        quietly until a user runs `tidewater-wallpaper set`, then keeps their
        `std/color-profile` in step with the wallpaper. `calendar` does
        nothing until a calendar is added with `tidewater-calendar set` or
        `settings.calendar.source`.
      '';
    };

    wallpaperColors.path = lib.mkOption {
      type = lib.types.listOf lib.types.package;
      default = [ ];
      example = lib.literalExpression "[ pkgs.imagemagick ]";
      description = ''
        Packages on the `PATH` of the wallpaper-colors daemon, for the commands
        of the color profiles. tidewater, matugen, `sh` and coreutils are
        always there.
      '';
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = cfg.configFile == null || cfg.settings == { };
        message = "services.tidewater: set either `settings` or `configFile`, not both.";
      }
      {
        assertion =
          !colorsEnabled || cfg.configFile != null || (merged.wallpaper-colors.profile or [ ]) != [ ];
        message = "services.tidewater: the wallpaper-colors daemon needs at least one settings.wallpaper-colors.profile.";
      }
    ];

    environment.systemPackages = [ cfg.package ];
    # The shipped config, logo and wallpaper, under /run/current-system/sw/share/tidewater.
    environment.pathsToLink = [ "/share/tidewater" ];

    # Found through $XDG_CONFIG_DIRS by the daemons and by commands run by hand
    # alike; a user's own ~/.config/tidewater/config.toml still comes first.
    environment.etc."xdg/tidewater/config.toml".source = configFile;

    systemd.user.services = lib.genAttrs (map (name: "tidewater-${name}") cfg.daemons) (unit: {
      description =
        if unit == "tidewater-wallpaper-colors" then
          "tidewater: keep std/color-profile in step with the wallpaper"
        else if unit == "tidewater-calendar" then
          "tidewater: keep std/calendars fresh"
        else
          "tidewater: keep std/${lib.removePrefix "tidewater-" unit} fresh";
      path = lib.optionals (unit == "tidewater-wallpaper-colors") (
        [
          cfg.package # tidewater-matugen-to-color-schema
          pkgs.bash
          pkgs.coreutils
        ]
        ++ cfg.wallpaperColors.path
      );
      documentation = [ "https://github.com/miekmesserschmidt/tidewater" ];
      wantedBy = [ "default.target" ];
      restartTriggers = [ configFile ];
      serviceConfig = {
        ExecStart = "${cfg.package}/bin/${unit} daemon";
        Restart = "on-failure";
        RestartSec = 10;
      };
    });
  };
}
