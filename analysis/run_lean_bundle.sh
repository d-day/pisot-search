#!/usr/bin/env bash
# Build a Lean project that arrived as a job's private bundle, and say what happened.
#
#   run_lean_bundle.sh PROJECT_DIR OUT WORKERS [LAKE_BUILD_TARGET ...]
#
# It is a program job's program (docs/JOBS.md, "Bundles"): the job gives it {bundle}/<project>, {out},
# {workers} and the targets. It holds nothing private. Anything specific to one proof lives in the
# bundle itself, as the optional script PROJECT_DIR/job_check.sh, which runs after the build.
#
# Exit status, as the job system reads it:
#   0  built, and job_check.sh (if there is one) passed
#   3  the build failed with a Lean error, or job_check.sh exited 3
#   4  job_check.sh says the result is incomplete (it exited 4)
#   1  anything else: Lean or a package could not be downloaded, the build was killed (often out of
#      memory), or job_check.sh exited with another status. The job system tries these again.
#
# Writes to OUT: build.log (Lake's output at its error level: step lines and errors), progress.log
# (one line a minute), result.json, and cache.log when the Mathlib cache is fetched.
# The build products stay inside PROJECT_DIR/.lake, which is not copied out and is kept for a restart.
set -uo pipefail

# Lean's installer, pinned: the release asset and its SHA-256 (checked below). A test points
# LEAN_BUNDLE_ELAN_URL at a local file; a job cannot set it.
ELAN_URL="${LEAN_BUNDLE_ELAN_URL:-https://github.com/leanprover/elan/releases/download/v4.5.0/elan-x86_64-unknown-linux-gnu.tar.gz}"
ELAN_SHA256="797beeb1244d07a6887942f85b32b5c03339c5a69adbb24ffa6ca747eb6bd5e4"

if [ "$#" -lt 3 ]; then
  echo "usage: run_lean_bundle.sh PROJECT_DIR OUT WORKERS [LAKE_BUILD_TARGET ...]" >&2
  exit 2
fi
PROJ="$1"; OUT="$2"; WORKERS="$3"; shift 3
mkdir -p "$OUT"
say() { echo "[lean $(date -u +%H:%M:%S)] $*" | tee -a "$OUT/progress.log"; }

[ -d "$PROJ" ] || { say "no project folder $PROJ in the bundle"; exit 1; }
[ -f "$PROJ/lean-toolchain" ] || { say "$PROJ has no lean-toolchain file"; exit 1; }
export PATH="$HOME/.elan/bin:$PATH"

if ! command -v lake >/dev/null 2>&1; then
  if [ "$(uname -m)" != x86_64 ]; then
    say "no Lean on this node, and the pinned installer is for x86_64 (this is $(uname -m)): pick an x86_64 node"
    exit 1
  fi
  say "no Lean on this node: installing elan from the pinned release"
  tmp="$(mktemp -d)"
  curl -fsSL "$ELAN_URL" -o "$tmp/elan.tgz" || { say "could not download elan"; rm -rf "$tmp"; exit 1; }
  if ! echo "$ELAN_SHA256  $tmp/elan.tgz" | sha256sum -c --status -; then
    say "the elan download does not match its pinned SHA-256: not installing it"
    rm -rf "$tmp"; exit 1
  fi
  tar -xzf "$tmp/elan.tgz" -C "$tmp" && "$tmp/elan-init" -y --default-toolchain none --no-modify-path >/dev/null 2>&1 \
    || { say "elan did not install"; rm -rf "$tmp"; exit 1; }
  rm -rf "$tmp"
  command -v lake >/dev/null 2>&1 || { say "elan installed but lake is not on the path"; exit 1; }
fi

cd "$PROJ" || exit 1
start=$(date +%s)
# The first lake call in the folder downloads the Lean version named in lean-toolchain. Doing it on its own
# means a failed download is a failure to try again, not mistaken for a Lean error in the build.
lake --version >"$OUT/toolchain.log" 2>&1 || { say "the Lean toolchain could not be installed (see toolchain.log)"; exit 1; }
export LEAN_NUM_THREADS="$WORKERS"

# Mathlib's prebuilt files, when the project uses it. Compiling Mathlib from source takes hours, so a
# failed download is a failure of the job, not something to carry on from.
if grep -q '"name": *"mathlib"' lake-manifest.json 2>/dev/null; then
  say "fetching the Mathlib cache"
  lake exe cache get >"$OUT/cache.log" 2>&1 || { say "the Mathlib cache download failed (see cache.log)"; exit 1; }
fi

say "building ${*:-the default targets} with $WORKERS threads"
lake build --log-level=error "$@" >"$OUT/build.log" 2>&1 &
pid=$!
trap 'kill -TERM "$pid" 2>/dev/null; wait "$pid" 2>/dev/null; say "stopped on request"; exit 143' TERM INT
n=0
while kill -0 "$pid" 2>/dev/null; do
  sleep 1; n=$((n + 1))
  if [ $((n % ${LEAN_BUNDLE_PROGRESS_SEC:-60})) -eq 0 ]; then
    last="$(grep -aE '\[[0-9]+/[0-9]+\]' "$OUT/build.log" 2>/dev/null | tail -n 1 | cut -c1-120)"
    say "running for $(( $(date +%s) - start )) s; ${last:-no step reported yet}"
  fi
done
wait "$pid"; rc=$?
secs=$(( $(date +%s) - start ))

printf '{"build_rc": %s, "seconds": %s, "workers": %s}\n' "$rc" "$secs" "$WORKERS" >"$OUT/result.json"
if [ "$rc" -ne 0 ]; then
  # Lake usually exits 1 when the Lean process it started was killed, so the log says more than the status.
  if [ "$rc" -ge 128 ] || grep -aqE 'exited with code (1[2-9][0-9]|2[0-5][0-9])|Killed|std::bad_alloc|out of memory' "$OUT/build.log"; then
    say "the build was killed after $secs s, often out of memory; it can be tried again"
    exit 1
  fi
  if grep -aqiE 'could not resolve host|failed to connect|unable to access|connection (timed out|refused|reset)|network is unreachable|curl: \([0-9]+\)|failed to fetch|download failed' "$OUT/build.log"; then
    say "the build could not download something after $secs s (see build.log); it can be tried again"
    exit 1
  fi
  say "the build failed (status $rc) after $secs s; the errors are in build.log"
  exit 3
fi
say "the build finished in $secs s"

if [ -f job_check.sh ]; then
  say "running job_check.sh from the bundle"
  bash job_check.sh "$OUT"; crc=$?
  case "$crc" in
    0) say "job_check.sh passed" ;;
    3|4) say "job_check.sh ended with status $crc"; exit "$crc" ;;
    *) say "job_check.sh failed with status $crc"; exit 1 ;;
  esac
fi
exit 0
