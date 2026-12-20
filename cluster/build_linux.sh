#!/usr/bin/env bash
# Portable Linux / HPC build & smoke-test script for the Pisot trace -2 pipeline.
# Usage:
#   bash cluster/build_linux.sh                  # native CPU optimization (-march=native)
#   ARCH_FLAGS="-march=x86-64-v3" bash cluster/build_linux.sh  # heterogeneous cluster nodes
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PIPE_DIR="$ROOT_DIR/muse-resume/pipeline"
ARCH_FLAGS="${ARCH_FLAGS:--march=native}"
CC="${CC:-gcc}"
PGO="${PGO:-1}"
EXTRA_FLAGS="-O3 -fno-math-errno $ARCH_FLAGS"

if [ "$PGO" = "1" ]; then
  echo "=== Building enum_q with PGO ($CC $EXTRA_FLAGS) ==="
  PGO_DIR="$(mktemp -d)"
  "$CC" $EXTRA_FLAGS -fprofile-generate="$PGO_DIR" -o "$PIPE_DIR/enum_q" "$PIPE_DIR/enum_q.c" -lm
  ENUM_Q_MODE=B1 "$PIPE_DIR/enum_q" 9 4 15 1 >/dev/null 2>&1 || true
  ENUM_Q_MODE=A1B0 "$PIPE_DIR/enum_q" 8 3 25 2 >/dev/null 2>&1 || true
  "$CC" $EXTRA_FLAGS -fprofile-use="$PGO_DIR" -fprofile-correction -o "$PIPE_DIR/enum_q" "$PIPE_DIR/enum_q.c" -lm
  rm -rf "$PGO_DIR"
else
  echo "=== Building enum_q ($CC $EXTRA_FLAGS) ==="
  "$CC" $EXTRA_FLAGS -o "$PIPE_DIR/enum_q" "$PIPE_DIR/enum_q.c" -lm
fi

if [ -f "$ROOT_DIR/muse-resume/old_racer/enum_u2.c" ]; then
  echo "=== Building optional legacy enumerators (enum_r2, enum_u2) ==="
  "$CC" -O3 $ARCH_FLAGS -o "$ROOT_DIR/muse-resume/old_racer/enum_r2" "$ROOT_DIR/muse-resume/old_racer/enum_r2.c" -lm
  "$CC" -O3 $ARCH_FLAGS -o "$ROOT_DIR/muse-resume/old_racer/enum_u2" "$ROOT_DIR/muse-resume/old_racer/enum_u2.c" -lm
fi

echo "=== Checking Python dependencies ==="
python3 -c "import sympy, mpmath; print('sympy:', sympy.__version__, '| mpmath:', mpmath.__version__)"

echo "=== Running Stage-1 LLL self-test ==="
python3 "$PIPE_DIR/pisot_solver.py" --self-test

echo "=== Build & smoke-test complete ==="
