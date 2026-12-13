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
  # Run by default; "wallpaper-colors" needs configured profiles, so it is opt-in.
  defaultDaemons = [
    "public-ip"
    "location"
    "weather"
  ];
  daemons = defaultDaemons ++ [ "wallpaper-colors" ];
  colorsEnabled = lib.elem "wallpaper-colors" cfg.daemons;

  # The defaults of design §3.3. No `root`: each user keeps ~/.local/state/tidewater.
  defaults = {
    public-ip.refresh-cadence = 10;
    location.refresh-cadence = 0;
    weather = {
      refresh-cadence = 30;
      forecast-days = 7;
      history-days = 7;
    };
  };

  configFile =
    if cfg.configFile != null then
      cfg.configFile
    else
      toml.generate "tidewater-config.toml" (lib.recursiveUpdate defaults cfg.settings);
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
        over the defaults:

        ```toml
        [public-ip]
        refresh-cadence = 10
        [location]
        refresh-cadence = 0
        [weather]
        refresh-cadence = 30
        forecast-days = 7
        history-days = 7
        ```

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
      default = defaultDaemons;
      example = [
        "public-ip"
        "location"
        "weather"
        "wallpaper-colors"
      ];
      description = ''
        The daemons to run. `wallpaper-colors` is not run by default: it needs
        at least one `[[wallpaper-colors.profile]]` in the settings.
      '';
    };

    wallpaperColors.path = lib.mkOption {
      type = lib.types.listOf lib.types.package;
      default = [ ];
      example = lib.literalExpression "[ pkgs.matugen ]";
      description = ''
        Packages on the `PATH` of the wallpaper-colors daemon, for the commands
        of the color profiles (tidewater, `sh` and coreutils are always there).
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
          !colorsEnabled || cfg.configFile != null || (cfg.settings.wallpaper-colors.profile or [ ]) != [ ];
        message = "services.tidewater: the wallpaper-colors daemon needs at least one settings.wallpaper-colors.profile.";
      }
    ];

    environment.systemPackages = [ cfg.package ];

    # Found through $XDG_CONFIG_DIRS by the daemons and by commands run by hand
    # alike; a user's own ~/.config/tidewater/config.toml still comes first.
    environment.etc."xdg/tidewater/config.toml".source = configFile;

    systemd.user.services = lib.genAttrs (map (name: "tidewater-${name}") cfg.daemons) (unit: {
      description =
        if unit == "tidewater-wallpaper-colors" then
          "tidewater: keep std/color-profile in step with the wallpaper"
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
