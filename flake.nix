{
  description = "leapmotor-ha development shell";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "x86_64-darwin"
        "aarch64-darwin"
      ];
      forAllSystems = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      devShells = forAllSystems (pkgs: {
        default = pkgs.mkShell {
          packages = with pkgs; [
            # Same interpreters as CI: 3.14 for unit tests / latest HA,
            # 3.13 for the minimum supported Home Assistant (python3.13).
            python314
            python313
            uv
            ruff
            git
            zip
            jq
            nixfmt-rfc-style
          ];

          # Prebuilt wheels (cryptography, Home Assistant deps, ...) expect
          # these system libraries, which the Nix interpreter cannot see otherwise.
          env.LD_LIBRARY_PATH = pkgs.lib.makeLibraryPath [
            pkgs.stdenv.cc.cc.lib
            pkgs.zlib
          ];

          # Use the Nix interpreters only; uv must not download its own.
          env.UV_PYTHON_DOWNLOADS = "never";
          env.UV_PYTHON = "${pkgs.python314}/bin/python3.14";

          shellHook = ''
            if [ ! -x .venv/bin/python ]; then
              uv venv --quiet .venv
            fi
            # Same packages the Validate workflow installs for the unit tests.
            uv pip install --quiet --python .venv/bin/python \
              'requests>=2.31.0' 'cryptography>=42.0.0' voluptuous
            source .venv/bin/activate
          '';
        };
      });

      formatter = forAllSystems (pkgs: pkgs.nixfmt-rfc-style);
    };
}
