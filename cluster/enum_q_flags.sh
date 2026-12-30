# Compiler flags that no enum_q build outside the unit tests may use (cluster/enum_q_flags.py
# explains why and holds the same lists; checks/test_enum_q_build_flags.py keeps them equal).
# Source this file, then:
#   enum_q_check_cc "$CC" && enum_q_check_arch "$ARCH_FLAGS" &&
#     enum_q_check_flags "$EXTRA_FLAGS" "${CFLAGS:-}" || exit 2
#   enum_q_clean_env "$CC" $EXTRA_FLAGS -o enum_q enum_q.c -lm    # compile with only ENUM_Q_ENV_KEPT
ENUM_Q_FORBIDDEN_FLAGS='@* -D* -U* -I* -i* -Wp,* -Xpreprocessor* --define-macro* --undefine-macro* --include* --imacros* --sysroot* -nostdinc* -specs* --specs* -B* -fplugin* -ffast-math* -Ofast* -funsafe-math-optimizations* -ffinite-math-only* -fassociative-math* -freciprocal-math* -mpc32 -mpc64 -mpc80 -mfpmath* --machine-fpmath* --optimize=fast* -mlong-double-64 -fsingle-precision-constant* -mrecip* -mno-sse* -m32 *CPA_TEST_CUT* *CPA_KILL_BELOW* *CPC_TEST_* *CK_DUMP_A* *ENUM_Q_TEST_BUILD*'

# The only variables a compile passes on to gcc (= enum_q_flags.ENV_KEPT, which says why each is
# kept). Anything else, such as CPATH or LPATH (a folder GCC reads a specs file from), is dropped.
ENUM_Q_ENV_KEPT='PATH HOME TMPDIR LANG LC_ALL LC_CTYPE LC_MESSAGES SOURCE_DATE_EPOCH TERM'

# Run "$@" (a compiler and its arguments) under env -i with only the ENUM_Q_ENV_KEPT variables.
enum_q_clean_env() {
  local v keep=()
  for v in $ENUM_Q_ENV_KEPT; do
    if [ -n "${!v+x}" ]; then keep+=("$v=${!v}"); fi
  done
  env -i "${keep[@]}" "$@"
}

_enum_q_noglob_on() { case $- in *f*) _enum_q_noglob=1;; *) _enum_q_noglob=0;; esac; set -f; }
_enum_q_noglob_off() { [ "$_enum_q_noglob" = 1 ] || set +f; }

# Every word of every argument is checked against ENUM_Q_FORBIDDEN_FLAGS.
enum_q_check_flags() {
  local arg word pat rc=0
  _enum_q_noglob_on                           # no globbing while splitting the flag strings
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
  _enum_q_noglob_off
  return $rc
}

# ARCH_FLAGS: only -march=NAME and -mtune=NAME, NAME of letters, digits, '.', '_' and '-'.
enum_q_check_arch() {
  local word rc=0
  _enum_q_noglob_on
  for word in $1; do
    case "$word" in
      -march=*|-mtune=*)
        case "${word#*=}" in
          ''|*[!A-Za-z0-9._-]*) echo "refusing ARCH_FLAGS word: $word" >&2; rc=2;;
        esac;;
      *) echo "refusing ARCH_FLAGS word: $word (only -march=NAME and -mtune=NAME)" >&2; rc=2;;
    esac
  done
  _enum_q_noglob_off
  return $rc
}

# CC: exactly one word naming a program, with no options and no @file.
enum_q_check_cc() {
  local n=0 word rc=0
  _enum_q_noglob_on
  for word in $1; do n=$((n + 1)); done
  case "$1" in
    ''|-*|@*|*[!A-Za-z0-9_./+-]*) rc=2;;
  esac
  [ "$n" = 1 ] || rc=2
  _enum_q_noglob_off
  [ "$rc" = 0 ] || echo "refusing CC: '$1' (one program name, no options)" >&2
  return $rc
}
