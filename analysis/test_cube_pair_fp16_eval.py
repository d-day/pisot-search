"""Does an AVX512-FP16 build of enum_q.c compute the same doubles as a plain x86-64-v3 build?
python3 -m unittest -v analysis.test_cube_pair_fp16_eval

Why: with -march=native on a CPU that has AVX512-FP16, GCC defines __FLT_EVAL_METHOD__ as 16.
CPC_FP_OK in enum_q.c accepts 0 and 16, so the A1B0 cube-pair cut is on there too. The reason
(analysis/cube-pair/ERROR_BUDGET_A.md) is that method 16 widens only types narrower than _Float16,
so the double arithmetic is unchanged. This test looks for a counterexample:

The builds, all with the node flags:

  A  x86-64-v3 (method 0): the cut is on.
  B  FP16 target (method 16) plus -fpermitted-flt-eval-methods=c11, which makes the compiler report
     method 0: the cut is on. Not a production build, because of that extra flag.
  C  the same FP16 target and no extra flag, from GUARD_SOURCE: the repository's enum_q.c,
     whose guard accepts method 16 as well as 0. No test-only guard or flag.
  D  the program of build A run with ENUM_Q_CUBE_PAIR_A=0: a search with the cut really off.

1. Static (compile only): enum_q.c for x86-64-v3 and for FP16 targets has no half-precision
   (*sh, *ph) instruction. A small _Float16 source is the positive control: the same search must
   find such instructions there. Object code of C and B is the same: instructions, relocations and
   the contents of every section.
2. Differential: on one or more small windows for each of the 18 (t, L) the cut allows, A, B and C
   have the same survivors and counters (nodes and cuts per depth included). For t = 13..16,
   L = 4..8 the constants the cut reads (hex floats), the certification's reference values
   (31 digits, enough to identify an 80-bit long double) and its largest differences (dw, dk, dm,
   dc, as hex floats) must be the same text. A 1e-9 change to one weight must show up.
3. CutOffBaseline: A has the survivors of D, in order, more than 0 cuts and no more nodes than D.
   Same windows, but for six (t = 15, L = 6, 7; t = 16, L = 4..7) that take D minutes: there only a
   part of the window (NARROW) is compared with D. Needs no FP16 CPU.
4. ProfileGuided: A and C built as cluster/build_linux.sh does by default (PGO: instrumented build,
   its two training runs, final build). Survivors, nodes, cuts and all other counters must be the
   same on the same windows. The code is not compared: A and C are for different targets.
5. test_guard_*: in an unmodified FP16 build of enum_q.c CPC_FP_OK is 1, all 1000 certifications
   pass, and the cut prunes and keeps the survivors of the same program with the cut off.
6. NativeFp16: says UNDECIDED, and skips, where no -march=native FP16 build could be compared.

Where B and C run: the CPU must list every instruction set their flags allow. The one exception is
avx512fp16 itself, which is needed only if the disassembly of that very binary has an AVX512-FP16
instruction. On a CPU that has it (Linux writes avx512_fp16), -march=native builds (the node build) are compared too.
Whatever cannot run here is skipped and the reason printed.

Claim level: computer-assisted. A pass is evidence of identical arithmetic on these windows, on the
first E_1 slice of each (t, L), and for this compiler. Only two of the windows (t = 13, L = 5 and 6)
have a survivor; in the others the comparison rests on the node and cut counts. It is not a proof
that the guard is unnecessary, and it does not replace a mathematical review. Still missing: a run on
a real AVX512-FP16 CPU, the -march=native build there, and a replay of its cuts.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'analysis'))
sys.path.insert(0, os.path.join(ROOT, 'cluster'))

import enum_q_flags  # noqa: E402
from test_cube_pair_consts_a import CC, NODE, cert_platform, fp_ok, parse  # noqa: E402
from test_cube_pair_cut_a import (CUT, IN_GATE, IN_GATE_NEW, NOTHING, SRC, T15, TEST, WA6,  # noqa: E402
                                  counters, depth_counts, per_depth_nodes, strip)

OBJDUMP = shutil.which('objdump')
V3 = NODE + ['-march=x86-64-v3']
FP16 = {'v3_fp16': NODE + ['-march=x86-64-v3', '-mavx512fp16'], 'sapphirerapids': NODE + ['-march=sapphirerapids']}
C11 = ['-fpermitted-flt-eval-methods=c11']
# What /proc/cpuinfo calls the sets of -march=x86-64-v3 (abm is lzcnt, pni is sse3).
V3_CPU = set('cx16 lahf_lm popcnt pni ssse3 sse4_1 sse4_2 avx avx2 bmi1 bmi2 f16c fma abm movbe xsave'.split())
# The (t, L) of the gate that test_cube_pair_cut_a has no window for: the first three E_k of the
# prefix a run of the whole cell had reached after 4 s.
MORE = tuple(('A1B0', w) for w in (
    '15 4 52 2 82 82 741 741 3898 3898', '15 6 50 2 120 120 1061 1061 5475 5475',
    '15 7 49 2 140 140 1234 1234 6330 6330', '16 4 56 2 88 88 861 861 4956 4956',
    '16 5 55 2 109 109 1055 1055 5993 5993', '16 6 54 2 129 129 1238 1238 7015 7015',
    '16 7 53 2 150 150 1435 1435 8105 8105'))
# Without the cut the last six of MORE take from about a minute to more than 8 minutes each, too long
# here. NARROW is a part of each, a few values of E_4, that a run without the cut finishes in seconds.
E4 = ('18321 18324', '21003 21006', '18703 18705', '22244 22247', '26147 26149', '30099 30101')
NARROW = tuple((mode, f'{args} {e4}') for (mode, args), e4 in zip(MORE[1:], E4))
WINDOWS = IN_GATE + IN_GATE_NEW + MORE + NARROW
CUT_OFF_WINDOWS = tuple(w for w in WINDOWS if w not in MORE[1:])      # what build D runs
GATE = {(t, L) for t, top in ((13, 8), (14, 7), (15, 7), (16, 8)) for L in range(4, top + 1)}
SLICES = [(t, L) for t in range(13, 17) for L in range(4, 9)]
# Includes enum_q.c unchanged and, when its constants dump exits, prints the certification's four
# largest differences exactly (the dump itself prints them with 4 digits).
HARNESS = '''#include "%s"
static void diffbits(void){ fprintf(stderr,"DIFFBITS %%La %%La %%La %%La\\n",cpc_dw,cpc_dk,cpc_dm,cpc_dc); }
__attribute__((constructor)) static void diffbits_at_exit(void){ atexit(diffbits); }
'''


def repository_guard(folder):
    """The repository's own enum_q.c (folder is unused)."""
    return SRC


# Where build C comes from: the unmodified repository source.
GUARD_SOURCE = repository_guard

WORK = {}                       # this module's temporary folder and the source of build C
OBJECTS = {}                    # gcc arguments -> object file: each is compiled once for all classes


def setUpModule():
    tmp = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(tmp.cleanup)
    OBJECTS.clear()
    WORK.update(dir=tmp.name, guard=GUARD_SOURCE(tmp.name))


CONTROL = '_Float16 f(_Float16 a, _Float16 b){ return a*b+a; }\ndouble g(_Float16 a){ return a; }\n'


def skip(reason):
    print(f'\nSKIP test_cube_pair_fp16_eval: {reason}', file=sys.stderr)
    raise unittest.SkipTest(reason)


def macros(flags):
    """The compiler's predefined macros with these flags; None if it does not take them."""
    p = subprocess.run([CC, *flags, '-dM', '-E', '-x', 'c', os.devnull], capture_output=True, text=True,
                       env=enum_q_flags.compiler_env())
    return dict(re.findall(r'^#define (\w+) (.*)$', p.stdout, re.M)) if p.returncode == 0 else None


def eval_method(flags):
    m = macros(flags)
    return int(m['__FLT_EVAL_METHOD__']) if m else None


def guard_value(source, flags):
    """CPC_FP_OK of this source file with these flags, from the preprocessor (as fp_ok does for SRC)."""
    p = subprocess.run([CC, *flags, '-dM', '-E', source], capture_output=True, text=True,
                       env=enum_q_flags.compiler_env())
    assert p.returncode == 0, p.stderr[-2000:]
    return int(re.search(r'^#define CPC_FP_OK (\d+)', p.stdout, re.M)[1])


# How Linux spells AVX512-FP16 in /proc/cpuinfo. GCC's option and macro have no second underscore
# (-mavx512fp16, __AVX512FP16__); that spelling never appears in /proc/cpuinfo and is not accepted.
CPU_FP16 = 'avx512_fp16'


def cpuinfo_text():
    with open('/proc/cpuinfo') as fh:
        return fh.read()


def cpu_flags(text):
    """The instruction sets that this /proc/cpuinfo text lists for its first CPU."""
    return set((re.search(r'^flags\s*:(.*)$', text, re.M) or [0, ''])[1].split())


def fp16_targets(cpu, native=True):
    """{name: flags} of the FP16 builds to run on a CPU with these flags: -march=native (the node
    build) too where the CPU has AVX512-FP16 and the compiler gives method 16 for it."""
    targets = {'v3_fp16': FP16['v3_fp16']}
    if native and CPU_FP16 in cpu and eval_method(NODE + ['-march=native']) == 16:
        targets['native'] = NODE + ['-march=native']
    return targets


def need_compiler():
    if not CC:
        skip('no C compiler')
    ok, why = cert_platform(CC, V3)
    if not ok:
        skip(why)


def compile_all(jobs):
    """Run gcc argument lists, at most one per CPU at a time."""
    def one(args):
        return subprocess.run([CC, *args], capture_output=True, text=True, env=enum_q_flags.compiler_env())
    with ThreadPoolExecutor(os.cpu_count() or 1) as ex:
        for args, p in zip(jobs, ex.map(one, jobs)):
            assert p.returncode == 0, (args, p.stderr[-2000:])


def objects(jobs):
    """{name: object file} for jobs = {name: gcc arguments with the source last}."""
    new = [a for a in dict.fromkeys(map(tuple, jobs.values())) if a not in OBJECTS]
    paths = {a: os.path.join(WORK['dir'], f'{len(OBJECTS) + i}.o') for i, a in enumerate(new)}
    compile_all([[*a[:-1], '-c', '-o', paths[a], a[-1]] for a in new])
    OBJECTS.update(paths)
    return {n: OBJECTS[tuple(a)] for n, a in jobs.items()}


def mnemonics(path):
    p = subprocess.run([OBJDUMP, '-d', '--no-show-raw-insn', path], capture_output=True, text=True, check=True)
    return re.findall(r'^\s*[0-9a-f]+:\t(?:\{\w+\} )?(\S+)', p.stdout, re.M)


def object_text(path):
    """Everything an object file holds but its name: instructions, relocations, section contents."""
    p = subprocess.run([OBJDUMP, '-d', '-r', '-s', path], capture_output=True, text=True, check=True)
    lines = p.stdout.splitlines()
    named = [x for x in lines if path in x]
    assert len(named) == 1 and 'file format' in named[0], named
    return [x for x in lines if x is not named[0]]


def half(names):
    """The half-precision instructions among names: scalar (*sh) and packed (*ph). vcvtph2ps and
    vcvtps2ph are left out: they are F16C, part of x86-64-v3 (FP16's own forms end in x)."""
    return sorted(n for n in names if re.fullmatch(r'v\w*(sh|ph)([xyz]|2\w+)?', n)
                  and n not in ('vcvtph2ps', 'vcvtps2ph'))


def half_or_vmovw(names):
    """half() plus vmovw, a 16-bit move that is an AVX512-FP16 instruction but no arithmetic."""
    return half(names) + [n for n in names if n == 'vmovw']


class Static(unittest.TestCase):
    """Compile only: runs on any x86-64 machine with GCC 13 or later and objdump."""

    @classmethod
    def setUpClass(cls):
        need_compiler()
        if not OBJDUMP:
            skip('no objdump')
        cls.targets = {k: f for k, f in FP16.items() if eval_method(f) == 16}
        for k in set(FP16) - set(cls.targets):
            print(f'\n{k}: left out, this compiler gives method {eval_method(FP16[k])}, not 16', file=sys.stderr)
        if not cls.targets:
            skip('this compiler gives evaluation method 16 for no FP16 target')
        ctl = os.path.join(WORK['dir'], 'control.c')
        with open(ctl, 'w') as fh:
            fh.write(CONTROL)
        jobs = {('enum_q', 'v3'): [*V3, TEST, SRC]}
        for name, flags in cls.targets.items():       # x86-64-v3 has no half-precision arithmetic: no control
            jobs['control', name] = [*flags, ctl]
            jobs['enum_q', name] = [*flags, TEST, SRC]
            # Builds B and C. C is the repaired guard; the old guard let GCC drop the certification code.
            jobs['build B', name] = [*flags, *C11, TEST, SRC]
            jobs['build C, repaired guard', name] = [*flags, TEST, WORK['guard']]
        cls.obj = objects(jobs)

    def test_evaluation_methods_are_the_ones_under_test(self):
        self.assertEqual(eval_method(V3), 0)
        for name, flags in self.targets.items():
            self.assertEqual((name, eval_method(flags)), (name, 16))

    def test_no_half_precision_instruction(self):
        for (kind, name), path in self.obj.items():
            with self.subTest(kind=kind, target=name):
                names = mnemonics(path)
                found = half(names)
                print(f'\n {kind} {name}: {len(names)} instructions, half-precision: '
                      f'{len(found)} {sorted(set(found))}, vmovw: {names.count("vmovw")}')
                if kind == 'control':
                    self.assertTrue([n for n in found if 'sh' in n], 'the search misses a real _Float16 source')
                else:
                    self.assertGreater(len(names), 10000)       # the disassembly was read
                    self.assertEqual(found, [])

    def test_repaired_guard_object_code_equals_the_c11_build(self):
        for name in self.targets:
            with self.subTest(target=name):
                b_text = object_text(self.obj['build B', name])
                c_text = object_text(self.obj['build C, repaired guard', name])
                self.assertGreater(len(b_text), 10000)          # the dump was read
                self.assertTrue(b_text == c_text, f'{name}: object code of C differs from B')
                print(f'\n {name}: B and C objects the same, {len(c_text)} lines')

    def test_repaired_guard_is_on_for_fp16_targets(self):
        self.assertEqual(guard_value(WORK['guard'], V3), 1)
        for name, flags in self.targets.items():
            self.assertEqual((name, guard_value(WORK['guard'], flags)), (name, 1))


def run_program(exe, mode, args, **env):
    """(stdout, stderr) of one enum_q run with only these ENUM_Q_ settings."""
    full = {k: v for k, v in os.environ.items() if not k.startswith(('ENUM_Q_', 'CPC_TEST_'))}
    full.update(ENUM_Q_MODE=mode, ENUM_Q_TRACE='2', **env)
    p = subprocess.run([exe, *map(str, args)], env=full, capture_output=True, text=True, timeout=600)
    assert p.returncode == 0, (exe, args, p.stderr[-500:])
    return p.stdout, p.stderr


def run_windows(runs, windows=WINDOWS):
    """{(name, window): (stdout, stderr)} for runs = {name: (exe, value of the cut's switch)}, one
    run per CPU at a time. The counters do not depend on the time a run takes."""
    keys = [(n, w) for n in runs for w in reversed(windows)]         # the longest are at the end
    with ThreadPoolExecutor(os.cpu_count() or 1) as ex:
        done = ex.map(lambda k: run_program(runs[k[0]][0], k[1][0], k[1][1].split(), **{CUT: runs[k[0]][1]}), keys)
        return dict(zip(keys, done))


class Builds(unittest.TestCase):
    """Shared by the classes that run an FP16 build: which targets this CPU can run, and how."""
    NATIVE = True                    # also compare -march=native where it gives method 16

    @classmethod
    def setUpClass(cls):
        need_compiler()
        if not OBJDUMP:
            skip('no objdump, so an FP16 build cannot be checked before it runs')
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.tmp, cls.exe = tmp.name, {}
        try:
            text = cpuinfo_text()
        except OSError:
            skip('no /proc/cpuinfo to say what this CPU can run')
        cls.cpu = cpu_flags(text)
        model = (re.search(r'^model name\s*:\s*(.*)$', text, re.M) or [0, 'unknown CPU'])[1]
        cls.where = f'{model}, {CPU_FP16}: {"yes" if CPU_FP16 in cls.cpu else "no"}'
        cls.targets = fp16_targets(cls.cpu, cls.NATIVE)
        for flags in cls.targets.values():
            if eval_method(flags) != 16:
                skip(f'this compiler gives evaluation method {eval_method(flags)}, not 16, for {" ".join(flags)}')
        sets = {'avx512' + m.lower() for m in re.findall(r'__AVX512(\w+?)__', ' '.join(macros(cls.targets['v3_fp16'])))}
        assert 'avx512fp16' in sets, sets                      # GCC's spelling, from its macros
        missing = (V3_CPU | sets) - {'avx512fp16'} - cls.cpu
        if missing:
            skip(f'this CPU ({cls.where}) lacks {" ".join(sorted(missing))}, which the FP16 build may use')

    @classmethod
    def build(cls, jobs):
        """jobs: {name: gcc arguments}. FP16 builds are disassembled before anything runs them."""
        cls.exe = {n: os.path.join(cls.tmp, n) for n in jobs}
        compile_all([[o, '-o', cls.exe[n], '-lm'] for n, o in objects(jobs).items()])
        cls.check_can_run(jobs)
        print(f'\n running on {cls.where}')

    @classmethod
    def check_can_run(cls, jobs):
        if CPU_FP16 not in cls.cpu:
            for n in jobs:
                used = sorted(set(half_or_vmovw(mnemonics(cls.exe[n]))))
                if used:
                    skip(f'this CPU ({cls.where}) has no {CPU_FP16} and build {n} uses {" ".join(used)}')

    def run_exe(self, name, mode, args, **env):
        return run_program(self.exe[name], mode, args, **env)

    def same_as(self, a_run, b_run, args):
        """Survivors, nodes and cuts per depth and every other counter of two runs with the cut on."""
        (a_out, a_err), (b_out, b_err) = a_run, b_run
        t, a, b = int(args.split()[0]), counters(a_err), counters(b_err)
        self.assertEqual((b['cpc_mode'], b['cpc_cert_fail'], b['cpc_ovf']), (1, 0, 0))
        self.assertEqual(b_out, a_out)
        self.assertEqual(per_depth_nodes(b_err), per_depth_nodes(a_err))
        self.assertEqual(b['cpc_cuts'], a['cpc_cuts'])
        self.assertEqual(depth_counts(b, 'cpc_cuts', t), depth_counts(a, 'cpc_cuts', t))
        self.assertEqual(strip(b_err, NOTHING), strip(a_err, NOTHING))   # every other counter too

    def cut_ran(self, run, args):
        """The run's counters, after checking that its cut was certified, stayed on and cut."""
        c = counters(run[1])
        self.assertEqual((c['cpc_mode'], c['cpc_cert_fail'], c['cpc_ovf']), (1, 0, 0), args)
        self.assertGreater(c['cpc_cuts'], 0, args)
        return c

    def dump(self, name, t, L):
        """The constants dump of A1B0 (t, L), as test_cube_pair_consts_a.ConstsA.dump asks for it."""
        return self.run_exe('dump_' + name, 'A1B0', (t, L, 4 * t - 4 - L, 2), ENUM_Q_CUBE_PAIR_PROBE_A='1')


def fake_cpuinfo(*extra):
    """A /proc/cpuinfo text of a CPU with x86-64-v3, the AVX-512 sets of an FP16 build and extra."""
    flags = sorted(V3_CPU | {'avx512f', 'avx512bw', 'avx512cd', 'avx512dq', 'avx512vl'} | set(extra))
    return ''.join(f'processor\t: {i}\nmodel name\t: Fake CPU\nflags\t\t: {" ".join(flags)}\n'
                   f'bugs\t\t: spectre_v1\n\n' for i in range(2))


class CpuInfo(unittest.TestCase):
    """Which builds run, from a fake /proc/cpuinfo text: the native build only with avx512_fp16."""

    def chosen(self, text, native=True):
        """The targets Builds.setUpClass picks on such a CPU whose -march=native gives method 16."""
        class Fake(Builds):
            NATIVE = native
        with mock.patch.dict(globals(), cpuinfo_text=lambda: text, eval_method=lambda flags: 16):
            try:
                Fake.setUpClass()
            finally:
                Fake.doClassCleanups()
        return set(Fake.targets), Fake.where

    def test_the_kernel_spelling_adds_the_native_build(self):
        text = fake_cpuinfo('avx512_fp16')
        self.assertIn('avx512_fp16', cpu_flags(text))
        self.assertEqual(self.chosen(text), ({'v3_fp16', 'native'}, 'Fake CPU, avx512_fp16: yes'))
        self.assertEqual(self.chosen(text, native=False)[0], {'v3_fp16'})

    def test_no_native_build_without_the_flag(self):
        # avx512fp16 is GCC's spelling, not Linux's: alone it does not count as FP16-capable.
        for extra in ((), ('avx512_vnni',), ('avx512fp16',)):
            with self.subTest(extra=extra):
                self.assertEqual(self.chosen(fake_cpuinfo(*extra)), ({'v3_fp16'}, 'Fake CPU, avx512_fp16: no'))

    def test_only_the_flags_line_counts(self):
        text = fake_cpuinfo().replace('Fake CPU', 'avx512_fp16').replace('spectre_v1', 'avx512_fp16')
        self.assertNotIn('avx512_fp16', cpu_flags(text))
        self.assertEqual(cpu_flags(''), set())


class Differential(Builds):
    """Build A (x86-64-v3) against the FP16 builds with the cut on: B (c11 flag) and C (the
    repaired guard from GUARD_SOURCE, no extra flag)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        dump = {}
        for src in {SRC, WORK['guard']}:
            harness = os.path.join(cls.tmp, f'dump{len(dump)}.c')
            with open(harness, 'w') as fh:
                fh.write(HARNESS % src)
            dump[src] = [TEST, '-DCK_DUMP_A=1', harness]
        flags = {'A': (V3, SRC)}
        for k, f in cls.targets.items():
            flags['B_' + k], flags['C_' + k] = (f + C11, SRC), (f, WORK['guard'])
        jobs = {'dump_bump': [*V3, '-DCK_DUMP_A_BUMP=3', *dump[SRC]]}
        for n, (f, src) in flags.items():
            jobs[n], jobs['dump_' + n] = [*f, TEST, src], [*f, *dump[src]]
        cls.bs = [n for n in flags if n[0] == 'B']
        cls.cs = [n for n in flags if n[0] == 'C']
        cls.build(jobs)
        cls.runs = run_windows({n: (cls.exe[n], '1') for n in flags})

    def test_windows_cover_the_gate(self):
        self.assertEqual({tuple(map(int, w[1].split()[:2])) for w in WINDOWS}, GATE)
        for n in self.bs:
            self.assertEqual(fp_ok(CC, self.targets[n[2:]] + C11), 1)
        for n in self.cs:
            self.assertEqual(guard_value(WORK['guard'], self.targets[n[2:]]), 1)

    def test_same_survivors_nodes_and_cuts(self):
        lines, cuts = 0, 0
        for w in WINDOWS:
            (out, err), args = self.runs['A', w], w[1]
            a = self.cut_ran((out, err), args)
            lines, cuts = lines + len(out.splitlines()), cuts + a['cpc_cuts']
            print(f' t={args.split()[0]} L={args.split()[1]}: survivors {len(out.splitlines())}, '
                  f'nodes {sum(per_depth_nodes(err))}, cuts {a["cpc_cuts"]}')
            for n in self.bs:
                with self.subTest(build=n, window=args):
                    self.same_as((out, err), self.runs[n, w], args)
        self.assertGreater(lines, 0)
        print(f' {len(WINDOWS)} windows, {lines} survivors, {cuts} cuts; same in {self.bs}')

    def test_repaired_guard_same_survivors_nodes_and_cuts(self):
        for w in WINDOWS:
            for n in self.cs:
                for other in ('A', 'B' + n[1:]):
                    with self.subTest(build=n, against=other, window=w[1]):
                        self.cut_ran(self.runs[n, w], w[1])
                        self.same_as(self.runs[other, w], self.runs[n, w], w[1])
        print(f' repaired guard: {len(WINDOWS)} windows, {self.cs} the same as A and B')

    def constants(self, name, t, L):
        """(comparable text, parsed dump): all but the two measured times."""
        out, err = self.dump(name, t, L)
        d = parse(out)
        self.assertEqual((d['t'], d['L'], d['mode'], d['trace_k'], d['M0']), (t, L, 5, 2, 2 * t))
        bits = re.findall(r'^DIFFBITS .*$', err, re.M)
        self.assertEqual(len(bits), 1, err[-300:])
        text, n = re.subn(r' (ref_ns|slice_ns)=\d+', '', out)
        self.assertEqual(n, 2)
        return text.splitlines() + bits, d

    def compare_constants(self, names):
        with ThreadPoolExecutor(os.cpu_count() or 1) as ex:
            keys = [(n, t, L) for n in ('A', *names) for t, L in SLICES]
            got = dict(zip(keys, ex.map(lambda k: self.constants(*k), keys)))
        compared = 0
        for t, L in SLICES:
            a, da = got['A', t, L]
            self.assertEqual((da['cert']['pass'], da['cert']['reps']), ('1000', '1000'))
            for n in names:
                with self.subTest(build=n, t=t, L=L):
                    b, db = got[n, t, L]
                    self.assertEqual((db['cert']['pass'], db['cert']['reps']), ('1000', '1000'))
                    self.assertEqual(b, a)
                    compared += len(b)
        print(f' {names}: {len(SLICES)} slices, {compared} lines the same as A')

    def test_same_constants_bit_for_bit(self):
        self.compare_constants(self.bs)

    def test_repaired_guard_same_constants_bit_for_bit(self):
        self.compare_constants(self.cs)                  # B equals A too, so C equals B

    def test_control_a_changed_weight_is_noticed(self):
        a, bumped = self.constants('A', 13, 5)[0], self.constants('bump', 13, 5)[0]
        diff = {x.split()[0] for x, y in zip(a, bumped) if x != y}
        self.assertEqual(len(a), len(bumped))
        self.assertLessEqual({'KAP', 'CERT', 'DIFFBITS'}, diff)


class CutOffBaseline(unittest.TestCase):
    """Build A with the cut on against D, the same program with ENUM_Q_CUBE_PAIR_A=0."""

    @classmethod
    def setUpClass(cls):
        need_compiler()
        exe = os.path.join(WORK['dir'], 'cut_off')
        compile_all([[objects({'A': [*V3, TEST, SRC]})['A'], '-o', exe, '-lm']])
        try:
            cls.runs = run_windows({'A': (exe, '1'), 'D': (exe, '0')}, CUT_OFF_WINDOWS)
        except (AssertionError, OSError):
            missing = V3_CPU - cpu_flags(cpuinfo_text())
            if missing:
                skip(f'this CPU lacks {" ".join(sorted(missing))}, which x86-64-v3 may use')
            raise

    def test_cut_off_windows_cover_the_gate(self):
        self.assertEqual({tuple(map(int, w[1].split()[:2])) for w in CUT_OFF_WINDOWS}, GATE)

    def test_cut_keeps_the_survivors_and_saves_nodes(self):
        for w in CUT_OFF_WINDOWS:
            with self.subTest(window=w[1]):
                (a_out, a_err), (d_out, d_err) = self.runs['A', w], self.runs['D', w]
                a, d = counters(a_err), counters(d_err)
                a_nodes, d_nodes = sum(per_depth_nodes(a_err)), sum(per_depth_nodes(d_err))
                print(f' t={w[1].split()[0]} L={w[1].split()[1]}: survivors {len(a_out.splitlines())}, '
                      f'nodes cut on {a_nodes}, cut off {d_nodes}, cuts {a["cpc_cuts"]}')
                self.assertEqual((a['cpc_mode'], a['cpc_cert_fail'], a['cpc_ovf']), (1, 0, 0))
                self.assertEqual([k for k in d if k.startswith('cpc_')], [])     # D never had the cut
                self.assertEqual(a_out, d_out)                                   # the order too
                self.assertGreater(a['cpc_cuts'], 0)
                self.assertGreater(d_nodes, 0)
                self.assertLessEqual(a_nodes, d_nodes)


class ProfileGuided(Builds):
    """A and C (the repaired guard) built as cluster/build_linux.sh builds by default (PGO=1)."""
    # The script's two training runs; test_training_runs_are_the_script_s keeps them equal.
    TRAINING = (('B1', '9 4 15 1'), ('A1B0', '8 3 25 2'))
    USE = ['-fprofile-correction', '-Werror=missing-profile']   # the script's flag; fail without a profile

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        t0 = time.time()
        builds = {'A': (V3, SRC)}
        for k, f in cls.targets.items():
            builds['C_' + k] = (f, WORK['guard'])
        dirs = {n: os.path.join(cls.tmp, 'pgo_' + n) for n in builds}
        for d in dirs.values():
            os.mkdir(d)
        # GCC finds a profile by the output's name, so both steps write the same file, as the script does.
        cls.exe = {n: os.path.join(cls.tmp, 'enum_q_' + n) for n in builds}
        compile_all([[*f, f'-fprofile-generate={dirs[n]}', '-o', cls.exe[n], src, '-lm']
                     for n, (f, src) in builds.items()])
        cls.check_can_run(builds)
        for n in builds:
            for mode, args in cls.TRAINING:
                env = {k: v for k, v in os.environ.items() if not k.startswith('ENUM_Q_')}
                p = subprocess.run([cls.exe[n], *args.split()], env={**env, 'ENUM_Q_MODE': mode},
                                   capture_output=True, text=True, timeout=120)
                assert p.returncode == 0, (n, mode, args, p.stderr[-500:])
            assert [x for _, _, fs in os.walk(dirs[n]) for x in fs if x.endswith('.gcda')], f'{n}: no profile written'
        compile_all([[*f, f'-fprofile-use={dirs[n]}', *cls.USE, '-o', cls.exe[n], src, '-lm']
                     for n, (f, src) in builds.items()])
        cls.check_can_run(builds)
        cls.names = list(builds)
        print(f'\n PGO builds {cls.names} in {time.time() - t0:.1f} s, running on {cls.where}')
        cls.runs = run_windows({n: (cls.exe[n], '1') for n in builds})

    def test_training_runs_are_the_script_s(self):
        with open(os.path.join(ROOT, 'cluster', 'build_linux.sh')) as fh:
            script = fh.read()
        runs = re.findall(r'^\s*ENUM_Q_MODE=(\w+) "\$PIPE_DIR/enum_q" ([\d ]+?) >', script, re.M)
        self.assertEqual(tuple(runs), self.TRAINING)
        self.assertIn('-fprofile-use="$PGO_DIR" -fprofile-correction ', script)

    def test_repaired_guard_pgo_same_survivors_nodes_and_cuts(self):
        for w in WINDOWS:
            self.cut_ran(self.runs['A', w], w[1])
            for n in self.names[1:]:
                with self.subTest(build=n, window=w[1]):
                    self.same_as(self.runs['A', w], self.runs[n, w], w[1])
        print(f' PGO, repaired guard: {len(WINDOWS)} windows, {self.names[1:]} the same as A')


class Guard(Builds):
    """An FP16 build of the unmodified repository source runs the cut."""
    NATIVE = False

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        f = cls.targets['v3_fp16']
        cls.build({'C': [*f, TEST, SRC], 'dump_C': [*f, TEST, '-DCK_DUMP_A=1', SRC]})

    def test_guard_keeps_the_cut_on_in_an_fp16_run(self):
        d = parse(self.dump('C', 13, 5)[0])
        self.assertEqual((d['cert']['pass'], d['cert']['reps']), ('1000', '1000'))
        for mode, args in (WA6, T15):
            with self.subTest(window=args):
                on, off = (self.run_exe('C', mode, args.split(), **{CUT: v}) for v in '10')
                c = self.cut_ran(on, args)                      # certified, no fault, cuts above 0
                self.assertEqual([k for k in counters(off[1]) if k.startswith('cpc_')], [])
                self.assertEqual(on[0], off[0])
                on_nodes, off_nodes = (sum(per_depth_nodes(x[1])) for x in (on, off))
                self.assertLess(on_nodes, off_nodes)
                print(f' FP16 build, {args}: cuts {c["cpc_cuts"]}, nodes {on_nodes}, cut off {off_nodes}')


class GuardPredicate(unittest.TestCase):
    """The guard from the preprocessor alone, so it runs where an FP16 build cannot."""

    def test_guard_is_on_for_fp16_targets(self):
        need_compiler()
        seen = 0
        for name, flags in FP16.items():
            if eval_method(flags) == 16:
                with self.subTest(target=name):
                    self.assertEqual((fp_ok(CC, flags), fp_ok(CC, flags + C11)), (1, 1))
                    seen += 1
        if not seen:
            skip('this compiler gives evaluation method 16 for no FP16 target')


class NativeFp16(unittest.TestCase):
    """The node build on real FP16 hardware. Differential and ProfileGuided compare it where it exists."""

    def test_native_build_is_compared(self):
        need_compiler()
        try:
            cpu = cpu_flags(cpuinfo_text())
        except OSError:
            cpu = set()
        if CPU_FP16 not in cpu:
            skip('UNDECIDED acceptance criterion: the -march=native FP16 build was not compared with '
                 f'x86-64-v3, because this CPU has no {CPU_FP16}')
        native = NODE + ['-march=native']
        self.assertEqual((eval_method(native), fp_ok(CC, native)), (16, 1))
        self.assertIn('native', fp16_targets(cpu))              # so Differential and ProfileGuided had it

    def test_undecided_is_said_only_without_the_flag(self):
        fakes = dict(eval_method=lambda flags: 16, fp_ok=lambda cc, flags: 1)
        for extra in ((), ('avx512fp16',)):                     # GCC's spelling alone does not count
            with self.subTest(extra=extra), mock.patch.dict(
                    globals(), cpuinfo_text=lambda: fake_cpuinfo(*extra), **fakes):
                with self.assertRaisesRegex(unittest.SkipTest, 'UNDECIDED.*no avx512_fp16'):
                    self.test_native_build_is_compared()
        with mock.patch.dict(globals(), cpuinfo_text=lambda: fake_cpuinfo('avx512_fp16'), **fakes):
            self.test_native_build_is_compared()                # no skip


if __name__ == '__main__':
    unittest.main()
