#!/usr/bin/env bash
# rust/build.sh CRATE OUT_DIR
# Builds rust/CRATE (release, --locked) and copies its binary to OUT_DIR/CRATE.
# The toolchain is pinned and installed on first use under PISOT_RUST_HOME (default
# ~/.pisot-rust), never system-wide: about 1 GB with the build folder. GMP is built from
# source by the rug crate, which needs a C compiler and m4 (cluster/node/bootstrap.sh
# installs both). The first build takes a few minutes; later ones reuse the build folder.
set -euo pipefail
TOOLCHAIN=1.100.1
die() { echo "rust/build.sh: $*" >&2; exit 3; }
[ $# -eq 2 ] || die "usage: rust/build.sh CRATE OUT_DIR"
crate="$1" out="$2"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[[ "$crate" =~ ^[a-z][a-z0-9-]*$ ]] && [ -f "$here/$crate/Cargo.toml" ] || die "no crate rust/$crate"
# Nodes bootstrapped before m4 was in cluster/node/bootstrap.sh get it here, if sudo allows.
command -v m4 >/dev/null || { sudo -n apt-get install -y -qq m4 >/dev/null 2>&1 \
  || { sudo -n apt-get update -qq >/dev/null 2>&1 && sudo -n apt-get install -y -qq m4 >/dev/null 2>&1; }; } || true
command -v m4 >/dev/null || die "m4 is missing (GMP needs it): sudo apt-get install -y m4"
command -v cc >/dev/null || command -v gcc >/dev/null || die "no C compiler: sudo apt-get install -y gcc"
RH="${PISOT_RUST_HOME:-$HOME/.pisot-rust}"
export RUSTUP_HOME="$RH/rustup" CARGO_HOME="$RH/cargo" PATH="$RH/cargo/bin:$PATH"
if [ ! -x "$CARGO_HOME/bin/rustup" ]; then
  command -v curl >/dev/null || die "curl is missing"
  echo "rust/build.sh: installing Rust $TOOLCHAIN under $RH (once)"
  curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \
    | sh -s -- -y --no-modify-path --profile minimal --default-toolchain "$TOOLCHAIN" >/dev/null
fi
rustup toolchain list | grep -q "^$TOOLCHAIN" || rustup toolchain install "$TOOLCHAIN" --profile minimal >/dev/null
echo "rust/build.sh: building $crate with Rust $TOOLCHAIN"
cargo "+$TOOLCHAIN" build --release --locked --quiet \
  --manifest-path "$here/$crate/Cargo.toml" --target-dir "$RH/target/$crate"
mkdir -p "$out"
cp "$RH/target/$crate/release/$crate" "$out/$crate.tmp"
mv -f "$out/$crate.tmp" "$out/$crate"
echo "rust/build.sh: $out/$crate $(sha256sum "$out/$crate" | cut -c1-16)"
