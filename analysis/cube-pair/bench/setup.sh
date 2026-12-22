#!/usr/bin/env bash
# Build baseline and cube-pair-patched enum_q side by side in a scratch dir.
#   usage: bench/setup.sh [WORKDIR]      (default ~/abench)
# Leaves WORKDIR/{enum_base,enum_patched,pipe_base/}. Never touches the repo tree.
# WORKDIR must be new, empty, or a folder this script made before (it leaves a
# marker file there); anything else is refused rather than deleted.
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)            # analysis/cube-pair
REPO=$(cd "$HERE/../.." && pwd)
W=$(realpath -m "${1:-$HOME/abench}")
MARK=.cube-pair-scratch
case "$W" in /|"$HOME"|"$REPO"|"$REPO"/*) echo "refusing WORKDIR=$W" >&2; exit 2;; esac
if [ -e "$W" ]; then
  if [ -f "$W/$MARK" ]; then
    rm -rf "$W"
  elif [ ! -d "$W" ] || [ -n "$(ls -A "$W")" ]; then
    echo "refusing WORKDIR=$W: it exists and was not made by this script" >&2; exit 2
  fi
fi
mkdir -p "$W" && touch "$W/$MARK" && cd "$W"
# Copy the pipeline without checkpoints (a node's can be gigabytes) or the built binary.
tar -C "$REPO/muse-resume" --exclude=pipeline/q_search_checkpoint --exclude=pipeline/enum_q \
  -cf - pipeline | tar -xf -
mv pipeline pipe_base                                        # benchmarks use their own temp checkpoints
tr -d '\r' < "$REPO/muse-resume/pipeline/enum_q.c" > base.c  # Windows checkouts have CRLF
cp base.c patched.c
tr -d '\r' < "$HERE/cube-pair.patch" | sed 's#a/muse-resume/pipeline/enum_q.c#a/patched.c#; s#b/muse-resume/pipeline/enum_q.c#b/patched.c#' > p.patch
patch -p1 < p.patch
F="-O3 -fno-math-errno -march=native"
gcc $F -o enum_base base.c -lm
gcc $F -Wall -o enum_patched patched.c -lm
echo "built $W/enum_base and $W/enum_patched"
