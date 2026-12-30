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
# Refuse flags that change floating-point semantics, touch the preprocessor (-D, -U, -include,
# @file response files, ...) or name a cube-pair test macro; ARCH_FLAGS may hold only -march= and
# -mtune=, and CC one program name (cluster/enum_q_flags.sh; enum_q.c refuses some at compile
# time too). GCC also reads include, tool and specs paths from the environment: the known ones
# are unset, and every compile runs under `env -i` with only ENUM_Q_ENV_KEPT (enum_q_clean_env).
. "$ROOT_DIR/cluster/enum_q_flags.sh"
enum_q_check_cc "$CC" || exit 2
enum_q_check_arch "$ARCH_FLAGS" || exit 2
enum_q_check_flags "$CC" "$ARCH_FLAGS" "$EXTRA_FLAGS" "${CFLAGS:-}" || exit 2
unset CPATH C_INCLUDE_PATH CPLUS_INCLUDE_PATH OBJC_INCLUDE_PATH GCC_EXEC_PREFIX COMPILER_PATH \
      LIBRARY_PATH LPATH LD_RUN_PATH DEPENDENCIES_OUTPUT SUNPRO_DEPENDENCIES GCC_COMPARE_DEBUG   # = enum_q_flags.ENV_CLEARED

if [ "$PGO" = "1" ]; then
  echo "=== Building enum_q with PGO ($CC $EXTRA_FLAGS) ==="
  PGO_DIR="$(mktemp -d)"
  enum_q_clean_env "$CC" $EXTRA_FLAGS -fprofile-generate="$PGO_DIR" -o "$PIPE_DIR/enum_q" "$PIPE_DIR/enum_q.c" -lm
  ENUM_Q_MODE=B1 "$PIPE_DIR/enum_q" 9 4 15 1 >/dev/null 2>&1 || true
  ENUM_Q_MODE=A1B0 "$PIPE_DIR/enum_q" 8 3 25 2 >/dev/null 2>&1 || true
  enum_q_clean_env "$CC" $EXTRA_FLAGS -fprofile-use="$PGO_DIR" -fprofile-correction -o "$PIPE_DIR/enum_q" "$PIPE_DIR/enum_q.c" -lm
  rm -rf "$PGO_DIR"
else
  echo "=== Building enum_q ($CC $EXTRA_FLAGS) ==="
  enum_q_clean_env "$CC" $EXTRA_FLAGS -o "$PIPE_DIR/enum_q" "$PIPE_DIR/enum_q.c" -lm
fi

echo "=== Checking Python dependencies ==="
python3 -c "import sympy, mpmath; print('sympy:', sympy.__version__, '| mpmath:', mpmath.__version__)"

echo "=== Running Stage-1 LLL self-test ==="
python3 "$PIPE_DIR/pisot_solver.py" --self-test

echo "=== Build & smoke-test complete ==="
