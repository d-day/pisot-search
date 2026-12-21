#!/usr/bin/env bash
# Build baseline and cube-pair-patched enum_q side by side in a scratch dir.
#   usage: bench/setup.sh [WORKDIR]      (default ~/abench)
# Leaves WORKDIR/{enum_base,enum_patched,pipe_base/}. Never touches the repo tree.
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)            # analysis/cube-pair
REPO=$(cd "$HERE/../.." && pwd)
W=${1:-$HOME/abench}
case "$W" in /|"$HOME"|"$REPO"*) echo "refusing WORKDIR=$W" >&2; exit 2;; esac
rm -rf "$W" && mkdir -p "$W" && cd "$W"
cp -r "$REPO/muse-resume/pipeline" ./pipe_base
rm -rf pipe_base/q_search_checkpoint pipe_base/enum_q        # benchmarks use their own temp checkpoints
tr -d '\r' < "$REPO/muse-resume/pipeline/enum_q.c" > base.c  # Windows checkouts have CRLF
cp base.c patched.c
tr -d '\r' < "$HERE/cube-pair.patch" | sed 's#a/muse-resume/pipeline/enum_q.c#a/patched.c#; s#b/muse-resume/pipeline/enum_q.c#b/patched.c#' > p.patch
patch -p1 < p.patch
F="-O3 -fno-math-errno -march=native"
gcc $F -o enum_base base.c -lm
gcc $F -Wall -o enum_patched patched.c -lm
echo "built $W/enum_base and $W/enum_patched"
