{ stdenvNoCC, fetchurl, clang_21, bubblewrap, apple-sdk, coreutils, bash }:
let
  version = "0.0.26";
  builds = {
    aarch64-linux = { name = "linux-arm64"; sha256 = "5dfb7513c951b806aa32caf6c2bfedefd07e509571634624f5f27062ad219870"; };
    x86_64-linux = { name = "linux-x86_64"; sha256 = "48d8559540831112ae35d5699db990eec5176566eee8e3ac29505fd34e62c1e6"; };
    aarch64-darwin = { name = "macos-arm64"; sha256 = "d057a989731a975d68da322a5cee546b72dff5a0553ae9a7df0bf3cdbe2bf028"; };
  };
  build = builds.${stdenvNoCC.hostPlatform.system};
in
stdenvNoCC.mkDerivation {
  pname = "blood";
  inherit version;
  src = fetchurl {
    url = "https://github.com/anomalyco/blood/releases/download/v${version}/blood-${version}-${build.name}.tar.gz";
    inherit (build) sha256;
  };
  sourceRoot = ".";
  dontFixup = true;
  installPhase = ''
    mkdir -p $out/libexec/blood $out/bin
    cp -r . $out/libexec/blood
    substitute ${./blood.sh} $out/bin/blood --subst-var out \
      --subst-var-by shell ${bash}/bin/bash --subst-var-by clang ${clang_21} \
      --subst-var-by coreutils ${coreutils} --subst-var-by bubblewrap "${if stdenvNoCC.hostPlatform.isLinux then bubblewrap else ""}" \
      --subst-var-by sdkroot "${if stdenvNoCC.hostPlatform.isDarwin then apple-sdk.sdkroot else ""}"
    chmod +x $out/bin/blood
  '';
  meta.platforms = builtins.attrNames builds;
}
