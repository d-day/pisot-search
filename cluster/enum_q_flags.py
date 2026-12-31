r"""Compiler flags that no enum_q build outside the unit tests may use.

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
that names a program (cc_refused). The Python builders (replay_job.py, certify_consts_a.py) go
further: compiler_words() splits their --cflags once, checks every word against an allowlist of
optimisation flags (ALLOWED) as well as FORBIDDEN, and returns the list they must pass to gcc as is.

Words are split on whitespace only, never with shell quoting (shlex): that is how bash splits an
unquoted $EXTRA_FLAGS and how the builders build their argument list, so the words checked are the
words gcc gets. (With shlex, '-frandom-seed=x\ @f.rsp' was one harmless word here and two words,
one of them a response file, for gcc.)

  refused('-O3 -march=native')        -> []
  refused('-O3 -ffast-math @x')       -> ['-ffast-math', '@x']
  compiler_words('-O3 -march=native') -> ['-O3', '-march=native']

GCC also reads include paths, tool paths and options from the environment (CPATH, C_INCLUDE_PATH,
GCC_EXEC_PREFIX, LPATH, ...): a header or a specs file found there can add a cpc_allow row. A list
of names to remove will always miss the next one, so compiler_env() is an allowlist: the
environment the builders compile with holds only ENV_KEPT, copied from the caller's.
cluster/build_linux.sh compiles with `env -i` and the same names, and also unsets ENV_CLEARED, the
documented list of variables known to change what gcc reads. Trust that stays: gcc and the tools
it runs are found through PATH, so a fake gcc earlier in PATH is trusted like the machine itself.

cluster/enum_q_flags.sh holds the same lists for the shell build scripts;
checks/test_enum_q_build_flags.py keeps the two equal and scans the build scripts. The unit tests
build enum_q themselves, with -DENUM_Q_TEST_BUILD, and are not checked here.
Only the Python standard library is used.
"""
import fnmatch
import re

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
    '--machine-fpmath*',
    '--optimize=fast*',
    '-mlong-double-64',
    '-fsingle-precision-constant*',
    '-mrecip*',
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
# The only words the Python builders accept in --cflags (each word must also pass FORBIDDEN).
ALLOWED = re.compile(r'-O[0-3s]|-Og|-g[0-3]?|-pipe|-w|-Wall|-Wextra|-fno-math-errno'
                     r'|-m(?:arch|tune)=[A-Za-z0-9._-]+')


def refused(*flag_strings):
    """The words of the given flag strings that match a FORBIDDEN pattern, in order."""
    bad = []
    for s in flag_strings:
        for word in (s or '').split():
            if any(fnmatch.fnmatchcase(word, p) for p in FORBIDDEN):
                bad.append(word)
    return bad


def arch_refused(arch_flags):
    """The words of ARCH_FLAGS that are not -march=NAME or -mtune=NAME."""
    return [w for w in (arch_flags or '').split() if not ARCH_WORD.fullmatch(w)]


def cc_refused(cc):
    """[cc] unless cc is one word naming a program (no options, no @file)."""
    words = (cc or '').split()
    return [] if len(words) == 1 and CC_WORD.fullmatch(words[0]) else [cc]


# Environment variables known to make GCC read paths, files or options from elsewhere (LPATH: GCC
# looks there for a specs file). build_linux.sh unsets exactly these (a test keeps them equal);
# none of them is ever in ENV_KEPT.
ENV_CLEARED = ('CPATH', 'C_INCLUDE_PATH', 'CPLUS_INCLUDE_PATH', 'OBJC_INCLUDE_PATH', 'GCC_EXEC_PREFIX',
               'COMPILER_PATH', 'LIBRARY_PATH', 'LPATH', 'LD_RUN_PATH', 'DEPENDENCIES_OUTPUT',
               'SUNPRO_DEPENDENCIES', 'GCC_COMPARE_DEBUG')

# The only variables a build passes on to gcc (compiler_env, and build_linux.sh's `env -i`):
#   PATH               to find gcc and the assembler and linker it runs (accepted trust, see above)
#   HOME               gcc does not read it; kept because a compiler on PATH may be a wrapper that does
#   TMPDIR             where gcc writes its temporary files; it does not change the output
#   LANG, LC_ALL, LC_CTYPE, LC_MESSAGES   language and character set of gcc's messages only
#   SOURCE_DATE_EPOCH  fixes __DATE__ and __TIME__ for reproducible builds (enum_q.c uses neither)
#   TERM               whether gcc colours its diagnostics
ENV_KEPT = ('PATH', 'HOME', 'TMPDIR', 'LANG', 'LC_ALL', 'LC_CTYPE', 'LC_MESSAGES', 'SOURCE_DATE_EPOCH',
            'TERM')


def compiler_env(environ=None):
    """The environment for gcc: only the ENV_KEPT variables of environ (os.environ by default)."""
    import os
    src = os.environ if environ is None else environ
    return {k: src[k] for k in ENV_KEPT if k in src}


def compiler_words(cflags):
    """The words of a Python builder's --cflags, split once on whitespace, to pass to gcc exactly
    as returned. Raises ValueError naming every word that is not in ALLOWED or matches FORBIDDEN."""
    words = (cflags or '').split()
    bad = [w for w in words if not ALLOWED.fullmatch(w) or refused(w)]
    if bad:
        raise ValueError(' '.join(bad))
    return words
