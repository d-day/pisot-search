"""Compiler flags that no enum_q build outside the unit tests may use.

enum_q's floating-point bounds assume IEEE binary64 with round-to-nearest and no value-changing
optimisation (analysis/cube-pair/ERROR_BUDGET_A.md), so fast-math style flags are refused. The
cube-pair test macros change what the A1B0 cut prunes, so they are refused too; the unit tests
build enum_q themselves and are not checked here.

  refused('-O3 -march=native')        -> []
  refused('-O3 -ffast-math')          -> ['-ffast-math']

cluster/enum_q_flags.sh holds the same list for the shell build scripts;
checks/test_enum_q_build_flags.py keeps the two lists equal and scans the build scripts.
Only the Python standard library is used.
"""
import fnmatch
import shlex

# Shell-style patterns, matched against each word of a flag string.
FORBIDDEN = (
    '-ffast-math*',
    '-Ofast*',
    '-funsafe-math-optimizations*',
    '-ffinite-math-only*',
    '-fassociative-math*',
    '-freciprocal-math*',
    '*CPA_TEST_CUT*',
    '*CPA_KILL_BELOW*',
    '*CPC_TEST_*',
    '*CK_DUMP_A*',
    '*ENUM_Q_TEST_BUILD*',
)


def refused(*flag_strings):
    """The words of the given flag strings that match a FORBIDDEN pattern, in order."""
    bad = []
    for s in flag_strings:
        for word in shlex.split(s or ''):
            if any(fnmatch.fnmatchcase(word, p) for p in FORBIDDEN):
                bad.append(word)
    return bad
