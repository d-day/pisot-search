# Compiler flags that no enum_q build outside the unit tests may use (cluster/enum_q_flags.py
# explains why and holds the same list; checks/test_enum_q_build_flags.py keeps them equal).
# Source this file, then: enum_q_check_flags "$CC" "$ARCH_FLAGS" "${CFLAGS:-}" || exit 2
ENUM_Q_FORBIDDEN_FLAGS='-ffast-math* -Ofast* -funsafe-math-optimizations* -ffinite-math-only* -fassociative-math* -freciprocal-math* *CPA_TEST_CUT* *CPA_KILL_BELOW* *CPC_TEST_* *CK_DUMP_A* *ENUM_Q_TEST_BUILD*'

enum_q_check_flags() {
  local arg word pat rc=0 noglob=0
  case $- in *f*) noglob=1;; esac
  set -f                                      # no globbing while splitting the flag strings
  for arg in "$@"; do
    for word in $arg; do
      for pat in $ENUM_Q_FORBIDDEN_FLAGS; do
        # shellcheck disable=SC2254
        case "$word" in
          $pat) echo "refusing enum_q build flag: $word (analysis/cube-pair/ERROR_BUDGET_A.md)" >&2; rc=2;;
        esac
      done
    done
  done
  [ "$noglob" = 1 ] || set +f
  return $rc
}
