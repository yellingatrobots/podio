#!@shell@
# Starts the Blood compiler as it was released. It checks its own bytes, so it cannot be patched for Nix:
# on Linux it gets a root in which the loader is where it looks for it.
set -euo pipefail
export PATH=@clang@/bin:$PATH
compiler=@out@/libexec/blood/blood
[ "$(@coreutils@/bin/uname -s)" = Linux ] || exec "$compiler" "$@"
loader="$(< @clang@/nix-support/dynamic-linker)"
lib=/lib
[ "$(@coreutils@/bin/uname -m)" != x86_64 ] || lib=/lib64
root=(--tmpfs /)
for path in /*; do
  [ "$path" = "$lib" ] || root+=(--dev-bind "$path" "$path")
done
exec @bubblewrap@/bin/bwrap "${root[@]}" --symlink "$loader" "$lib/${loader##*/}" --chdir "$PWD" -- "$compiler" "$@"
