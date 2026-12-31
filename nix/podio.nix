{ stdenvNoCC, lib, runCommand, gitMinimal, cacert, makeWrapper, blood, ffmpeg, hear }:
let
  # Only this fixed-output fetch has network access. Keep the two locked
  # trees and Blood's provenance receipts, not its mutable git mirror.
  packages = runCommand "podio-blood-packages" {
    nativeBuildInputs = [ blood gitMinimal cacert ];
    outputHashMode = "recursive";
    outputHash = "sha256-atmn9Pgh7GVQ0hav0OtKjABxxoHButkfrCrxRoZNq/8=";
  } ''
    export HOME=$TMPDIR BLOOD_PKG_CACHE=$TMPDIR/pkgs
    mkdir project
    cd project
    cp ${../blood/package.blood} package.blood
    cp ${../blood/package.lock} package.lock
    blood pkg fetch
    mkdir $out
    cd "$BLOOD_PKG_CACHE"
    cp -r [0-9a-f]* .git-* .tag-* .ws-* $out/
  '';
  setup = ''
    export HOME=$TMPDIR BLOOD_OFFLINE=1 BLOOD_PKG_CACHE=$TMPDIR/pkgs
    cp -r ${packages} "$BLOOD_PKG_CACHE"
    chmod -R u+rwX,go-rwx "$BLOOD_PKG_CACHE"
  '';
in
stdenvNoCC.mkDerivation {
  pname = "podio";
  version = builtins.head (builtins.match ''.*VERSION: str = "([^"]+)".*''
    (builtins.readFile ../blood/src/version.blood));
  src = ../blood;
  nativeBuildInputs = [ blood makeWrapper ];
  dontConfigure = true;
  passthru.judge = runCommand "podio-judge" { nativeBuildInputs = [ blood ]; } ''
    ${setup}
    cp -r ${../blood} blood
    chmod -R u+w blood
    cd blood
    blood build podio.judge.main --release --offline -o judge-bin
    cp judge-bin "$out"
  '';
  buildPhase = ''
    ${setup}
    blood check --offline
    blood build podio.main --release --offline -o podio
  '';
  doCheck = true;
  checkPhase = ''
    blood test --engine native --release --offline
    blood test --engine native --release --seeds 0:300 --offline
    blood lint
  '';
  installPhase = ''
    install -Dm755 podio $out/bin/podio
    mkdir -p $out/share/podio
    cp -r data/* hear.py $out/share/podio/
    wrapProgram $out/bin/podio \
      --set-default PODIO_PYTHON ${hear}/bin/python \
      --set-default PODIO_HEAR $out/share/podio/hear.py \
      --set-default PODIO_FFMPEG ${ffmpeg}/bin/ffmpeg
  '';
  meta = {
    description = "Clean, level and censor podcast recordings, ready for production";
    license = lib.licenses.lgpl3Plus;
    mainProgram = "podio";
  };
}
