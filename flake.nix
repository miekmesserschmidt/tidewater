{
  description = "Small daemons that keep weather, location and public ip data fresh in JSON files";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
    let
      lib = nixpkgs.lib;
      systems = [
        "x86_64-linux"
        "aarch64-linux"
      ];
      forAllSystems = f: lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
      executables = [
        "tidewater-public-ip"
        "tidewater-location"
        "tidewater-weather"
        "tidewater-monitor"
        "tidewater-wallpaper"
        "tidewater-wallpaper-colors"
        "tidewater-matugen-to-color-schema"
        "tidewater-calendar"
      ];
    in
    {
      packages = forAllSystems (pkgs: {
        default = pkgs.callPackage ./nix/package.nix { python3Packages = pkgs.python314Packages; };
      });

      apps = forAllSystems (
        pkgs:
        lib.genAttrs executables (name: {
          type = "app";
          program = "${self.packages.${pkgs.stdenv.hostPlatform.system}.default}/bin/${name}";
        })
      );

      overlays.default = final: _prev: {
        tidewater = final.callPackage ./nix/package.nix { python3Packages = final.python314Packages; };
      };

      nixosModules.default = import ./nix/module.nix { inherit self; };

      devShells = forAllSystems (pkgs: {
        default = pkgs.mkShell {
          packages = [
            pkgs.python314
            pkgs.uv
            pkgs.ruff
            pkgs.matugen
          ];
          env = {
            UV_PYTHON = "${pkgs.python314}/bin/python3";
            UV_PYTHON_DOWNLOADS = "never";
          };
        };
      });

      checks = forAllSystems (
        pkgs:
        let
          system = pkgs.stdenv.hostPlatform.system;
          # `settings` and `configFile` together must fail an assertion.
          both = lib.nixosSystem {
            inherit system;
            modules = [
              self.nixosModules.default
              {
                boot.isContainer = true;
                system.stateVersion = "26.05";
                services.tidewater = {
                  enable = true;
                  settings.weather.forecast-days = 3;
                  configFile = ./README.md;
                };
              }
            ];
          };
          failed = lib.filter (a: !a.assertion) both.config.assertions;
          # The wallpaper-colors daemon without a profile must fail an assertion.
          noProfile = lib.nixosSystem {
            inherit system;
            modules = [
              self.nixosModules.default
              {
                boot.isContainer = true;
                system.stateVersion = "26.05";
                services.tidewater = {
                  enable = true;
                  daemons = [ "wallpaper-colors" ];
                  settings.wallpaper-colors.profile = [ ];
                };
              }
            ];
          };
          noProfileFailed = lib.filter (a: !a.assertion) noProfile.config.assertions;
          # With nothing set, /etc gets the shipped config/config.toml as it is.
          plain = lib.nixosSystem {
            inherit system;
            modules = [
              self.nixosModules.default
              {
                boot.isContainer = true;
                system.stateVersion = "26.05";
                services.tidewater.enable = true;
              }
            ];
          };
        in
        {
          package = self.packages.${system}.default;
          vm = import ./nix/test.nix { inherit self pkgs; };
          both-set =
            assert lib.any (a: lib.hasPrefix "services.tidewater" a.message) failed;
            pkgs.runCommand "tidewater-both-set" { } "touch $out";
          colors-without-profile =
            assert lib.any (a: lib.hasInfix "wallpaper-colors daemon needs" a.message) noProfileFailed;
            pkgs.runCommand "tidewater-colors-without-profile" { } "touch $out";
          default-config =
            assert plain.config.environment.etc."xdg/tidewater/config.toml".source == ./config/config.toml;
            pkgs.runCommand "tidewater-default-config" { } "touch $out";
        }
      );
    };
}
