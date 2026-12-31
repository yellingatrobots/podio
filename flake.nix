{
  description = "podio — clean, level and censor podcast recordings, ready for production";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    flake-utils.url = "github:numtide/flake-utils";
    # Last Python release. Only the judges need its source and dependencies.
    reference = {
      url = "github:yellingatrobots/podio/a16e909cde4798e973f914cb7ee6bb069100a78c";
      flake = false;
    };

    pyproject-nix = {
      url = "github:pyproject-nix/pyproject.nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    uv2nix = {
      url = "github:pyproject-nix/uv2nix";
      inputs.pyproject-nix.follows = "pyproject-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    pyproject-build-systems = {
      url = "github:pyproject-nix/build-system-pkgs";
      inputs.pyproject-nix.follows = "pyproject-nix";
      inputs.uv2nix.follows = "uv2nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = { self, nixpkgs, flake-utils, reference, pyproject-nix, uv2nix, pyproject-build-systems }:
    # The platforms uv.lock resolves for; see [tool.uv] in pyproject.toml.
    flake-utils.lib.eachSystem [ "aarch64-darwin" "aarch64-linux" "x86_64-linux" ] (system:
      let
        pkgs = nixpkgs.legacyPackages.${system};
        inherit (nixpkgs) lib;

        # Each Python environment uses its own uv.lock. Podio itself is Blood.
        python = pkgs."python${lib.replaceStrings [ "." ] [ "" ] (lib.fileContents ./.python-version)}";

        # Linux wheels go through autoPatchelf; these are the ones it cannot
        # satisfy by itself.
        fixups = final: prev:
          let
            # libtorch ships inside the torch wheel, not in a lib/ directory
            # autoPatchelf searches.
            linkLibtorch = old: lib.optionalAttrs pkgs.stdenv.hostPlatform.isLinux {
              preFixup = (old.preFixup or "") + ''
                addAutoPatchelfSearchPath ${final.torch}/${python.sitePackages}/torch/lib
              '';
            };
          in {
            # Published only as an sdist, with no build system in the lock.
            antlr4-python3-runtime = prev.antlr4-python3-runtime.overrideAttrs (old: {
              nativeBuildInputs = old.nativeBuildInputs ++ final.resolveBuildSystem { setuptools = [ ]; };
            });
            # whisperx requires triton on x86_64 Linux. libcuda comes from a GPU
            # driver, and these builds run on the CPU.
            triton = prev.triton.overrideAttrs (old: {
              autoPatchelfIgnoreMissingDeps = [ "libcuda.so.1" ];
            });
            # pyannote requires it, but hear.py gets samples, not a file to decode.
            torchcodec = prev.torchcodec.overrideAttrs (old: {
              autoPatchelfIgnoreMissingDeps = true;
            });
            # Its FFmpeg and sox backends load only on demand, and podio uses neither.
            torchaudio = prev.torchaudio.overrideAttrs (old: linkLibtorch old // {
              autoPatchelfIgnoreMissingDeps = [ "libav*" "libsw*" "libsox.so" ];
            });
            torchvision = prev.torchvision.overrideAttrs linkLibtorch;
          };

        packagesFor = workspaceRoot:
          let workspace = uv2nix.lib.workspace.loadWorkspace { inherit workspaceRoot; };
          in (pkgs.callPackage pyproject-nix.build.packages { inherit python; }).overrideScope
          (lib.composeManyExtensions [
            pyproject-build-systems.overlays.default
            (workspace.mkPyprojectOverlay { sourcePreference = "wheel"; })
            fixups
          ]);

        pythonSet = packagesFor ./.;
        judgeEnv = (packagesFor reference).mkVirtualEnv "podio-reference" {
          pydantic = [ ]; whisperx = [ ];
        };
        judgeVars = {
          PODIO_REFERENCE = "${reference}/src";
          PODIO_JUDGE_PYTHON = "${judgeEnv}/bin/python";
        };

        # ffmpeg-full carries OpenAL. Linux can fall back to Pulse or ALSA;
        # avfoundation loses 11-17% of what it captures (see capture.blood).
        #
        # The version follows whatever nixpkgs the consumer supplies. podio
        # scrapes ffmpeg's stderr, so the pytest check below runs the
        # end-to-end parser tests against this exact binary.
        ffmpeg = pkgs.ffmpeg-full;

        blood = pkgs.callPackage ./nix/blood.nix { };
        hear = pythonSet.mkVirtualEnv "podio-hear" { whisperx = [ ]; };
        podio = pkgs.callPackage ./nix/podio.nix { inherit blood ffmpeg hear; };

        # tests/test_end_to_end.py skips itself when ffmpeg is off PATH, so
        # dropping ffmpeg here turns the parser check into a no-op.
        pytest = pkgs.stdenv.mkDerivation {
          name = "podio-pytest";
          src = ./.;
          nativeBuildInputs = [ devVenv ffmpeg ];
          env = judgeVars;
          dontConfigure = true;
          buildPhase = ''
            export HOME=$TMPDIR
            mkdir -p blood/out
            ln -s ${podio.judge} blood/out/judge
            ln -s ${podio}/bin/podio blood/out/podio
            python -m pytest -q -p no:cacheprovider
            cd blood
            python judge/run.py --quick
          '';
          installPhase = "touch $out";
        };

        format = pkgs.runCommand "podio-format" { nativeBuildInputs = [ blood ]; } ''
          export HOME=$TMPDIR
          cp -r ${./blood/tools/format} tool
          chmod -R u+w tool
          cd tool
          blood test --engine native --release --offline
          blood build format.main --release --offline -o format
          ./format --check ${./blood}
          touch $out
        '';

        # Ruff's rules are named in pyproject.toml; its version follows
        # flake.lock.
        lint = pkgs.runCommand "podio-lint" { nativeBuildInputs = [ pkgs.ruff ]; } ''
          cd ${./.}
          ruff check --no-cache tests blood/hear.py blood/judge
          touch $out
        '';

        # No checkout, PATH or model weights. Exercise the installed data,
        # decoder, Python, word adapter protocol and final encode together.
        installed = pkgs.runCommand "podio-installed" { } ''
          export HOME=$TMPDIR
          app=${podio}/bin/podio
          "$app" --version | grep -Fx "podio ${podio.version}"
          grep -F "${ffmpeg}/bin/ffmpeg" "$app"
          grep -F "${hear}/bin/python" "$app"
          grep -F "${podio}/share/podio/hear.py" "$app"
          cmp ${./blood/hear.py} ${podio}/share/podio/hear.py
          diff -r ${./blood/data/rigs} ${podio}/share/podio/rigs
          cmp ${./blood/data/wordlist.toml} ${podio}/share/podio/wordlist.toml
          cmp ${./blood/data/tune_guide.md} ${podio}/share/podio/tune_guide.md
          ${ffmpeg}/bin/ffmpeg -v error -f lavfi -i anoisesrc=d=2:c=pink:a=0.1:s=11 guest.wav
          PATH=/no-tools PODIO_HEAR=${./blood/judge/fake_hear.py} \
            "$app" prep guest.wav --rig default --keep-temp kept
          test -s guest_prepped.wav
          test -s kept/guest/guest_transcript.json
          test -s kept/guest/guest_manifest.json
          test -s kept/guest/audio_analysis.toml
          touch $out
        '';

        # The reference's Python and its dependencies stay out of this PATH.
        devVenv = pythonSet.mkVirtualEnv "podio-dev-env" {
          whisperx = [ ]; pytest = [ ];
        };
      in {
        packages.default = podio;
        checks = {
          default = pytest;
          blood = podio;
          inherit format lint installed;
        };

        devShells.default = pkgs.mkShell {
          packages = [ podio blood devVenv pkgs.uv ffmpeg pkgs.just pkgs.ruff ];
          env = judgeVars // {
            UV_NO_SYNC = "1";
            UV_PYTHON = "${devVenv}/bin/python";
            # `uv run` here uses the shell's venv, never a .venv from `uv sync`.
            UV_PROJECT_ENVIRONMENT = "${devVenv}";
            UV_PYTHON_DOWNLOADS = "never";
          };
          shellHook = ''
            unset PYTHONPATH
            echo "podio dev shell — run 'just' to see tasks"
          '';
        };
      });
}
