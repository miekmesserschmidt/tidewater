{
  lib,
  python3Packages,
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
    ];
  };

  build-system = [ python3Packages.hatchling ];

  dependencies = with python3Packages; [
    httpx
    pydantic
    typer
    watchfiles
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
  '';

  meta = {
    description = "Small daemons that keep weather, location and public ip data fresh in JSON files";
    homepage = "https://github.com/miekmesserschmidt/tidewater";
    license = lib.licenses.mit;
    platforms = lib.platforms.linux;
    mainProgram = "tidewater-monitor";
  };
}
