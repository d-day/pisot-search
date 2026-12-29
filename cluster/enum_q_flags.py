"""Compiler flags that no enum_q build outside the unit tests may use.

enum_q's floating-point bounds assume IEEE binary64 with round-to-nearest and no value-changing
optimisation (analysis/cube-pair/ERROR_BUDGET_A.md), and the cube-pair test macros change what
the A1B0 cut prunes. So a production flag string may not:

- change floating-point semantics: -ffast-math, -Ofast, -funsafe-math-optimizations,
  -ffinite-math-only, -fassociative-math, -freciprocal-math, -mpc32/-mpc64/-mpc80, -mfpmath=...,
  -mno-sse..., -m32;
- touch the preprocessor at all: -D, -U, -I, -i... (-include, -imacros, -isystem, ...), -Wp,...,
  -Xpreprocessor, --define-macro, --undefine-macro, --include..., -nostdinc, --sysroot;
- read flags or tools from elsewhere: @file (GCC response files), -specs, -B, -fplugin;
- name a cube-pair test macro in any form.

ARCH_FLAGS is narrower still: only -march=NAME and -mtune=NAME (arch_refused). CC must be one word
that names a program (cc_refused).

  refused('-O3 -march=native')        -> []
  refused('-O3 -ffast-math @x')       -> ['-ffast-math', '@x']

cluster/enum_q_flags.sh holds the same lists for the shell build scripts;
checks/test_enum_q_build_flags.py keeps the two equal and scans the build scripts. The unit tests
build enum_q themselves, with -DENUM_Q_TEST_BUILD, and are not checked here.
Only the Python standard library is used.
"""
import fnmatch
import re
import shlex

# Shell-style patterns, matched against each word of a flag string.
FORBIDDEN = (
    '@*',
    '-D*',
    '-U*',
    '-I*',
    '-i*',
    '-Wp,*',
    '-Xpreprocessor*',
    '--define-macro*',
    '--undefine-macro*',
    '--include*',
    '--imacros*',
    '--sysroot*',
    '-nostdinc*',
    '-specs*',
    '--specs*',
    '-B*',
    '-fplugin*',
    '-ffast-math*',
    '-Ofast*',
    '-funsafe-math-optimizations*',
    '-ffinite-math-only*',
    '-fassociative-math*',
    '-freciprocal-math*',
    '-mpc32',
    '-mpc64',
    '-mpc80',
    '-mfpmath*',
    '-mno-sse*',
    '-m32',
    '*CPA_TEST_CUT*',
    '*CPA_KILL_BELOW*',
    '*CPC_TEST_*',
    '*CK_DUMP_A*',
    '*ENUM_Q_TEST_BUILD*',
)
ARCH_WORD = re.compile(r'-m(?:arch|tune)=[A-Za-z0-9._-]+')
CC_WORD = re.compile(r'[A-Za-z0-9_./+][A-Za-z0-9_./+-]*')


def refused(*flag_strings):
    """The words of the given flag strings that match a FORBIDDEN pattern, in order."""
    bad = []
    for s in flag_strings:
        for word in shlex.split(s or ''):
            if any(fnmatch.fnmatchcase(word, p) for p in FORBIDDEN):
                bad.append(word)
    return bad


def arch_refused(arch_flags):
    """The words of ARCH_FLAGS that are not -march=NAME or -mtune=NAME."""
    return [w for w in shlex.split(arch_flags or '') if not ARCH_WORD.fullmatch(w)]


def cc_refused(cc):
    """[cc] unless cc is one word naming a program (no options, no @file)."""
    words = shlex.split(cc or '')
    return [] if len(words) == 1 and CC_WORD.fullmatch(words[0]) else [cc]
