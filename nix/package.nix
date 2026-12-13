{
  lib,
  python3Packages,
  matugen,
}:

python3Packages.buildPythonApplication {
  pname = "tidewater";
  version = (lib.importTOML ../pyproject.toml).project.version;
  pyproject = true;

  src = lib.fileset.toSource {
    root = ./..;
    fileset = lib.fileset.unions [
      ../pyproject.toml
      ../LICENSE
      ../src
      ../tests
      ../systemd
      ../config
      ../assets
    ];
  };

  build-system = [ python3Packages.hatchling ];

  dependencies = with python3Packages; [
    httpx
    icalendar
    pydantic
    recurring-ical-events
    typer
    watchfiles
  ];

  # The default color profiles (config/config.toml) run matugen and
  # tidewater-matugen-to-color-schema; both are found even when not installed.
  # Appended, so a matugen of your own comes first.
  makeWrapperArgs = [
    "--suffix"
    "PATH"
    ":"
    (lib.makeBinPath [ matugen ] + ":${placeholder "out"}/bin")
  ];

  nativeCheckInputs = with python3Packages; [
    pytestCheckHook
    pytest-asyncio
  ];

  # The tests run the installed executables. `live` tests (real network) are
  # deselected by the addopts in pyproject.toml.
  preCheck = ''
    export PATH=$out/bin:$PATH
  '';

  # The units of phase 7, pointing into the store, for use without the NixOS module.
  postInstall = ''
    for unit in systemd/*.service; do
      install -Dm644 "$unit" "$out/lib/systemd/user/$(basename "$unit")"
    done
    substituteInPlace $out/lib/systemd/user/*.service \
      --replace-fail '%h/.local/bin/' "$out/bin/"

    install -Dm644 config/config.toml $out/share/tidewater/config.toml
    install -Dm644 assets/logo.svg $out/share/tidewater/logo.svg
    install -Dm644 assets/wallpaper.png $out/share/tidewater/wallpaper.png
  '';

  meta = {
    description = "Small daemons that keep weather, location and public ip data fresh in JSON files";
    homepage = "https://github.com/miekmesserschmidt/tidewater";
    license = lib.licenses.mit;
    platforms = lib.platforms.linux;
    mainProgram = "tidewater-monitor";
  };
}
