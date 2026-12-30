"""Does an AVX512-FP16 build of enum_q.c compute the same doubles as a plain x86-64-v3 build?
python3 -m unittest -v analysis.test_cube_pair_fp16_eval

Why: with -march=native on a CPU that has AVX512-FP16, GCC defines __FLT_EVAL_METHOD__ as 16.
CPC_FP_OK in enum_q.c requires 0, so the A1B0 cube-pair cut stays off there. The hypothesis is
that method 16 only concerns expressions of type _Float16, that enum_q.c has none, and that its
double arithmetic is therefore unchanged. This test looks for a counterexample:

1. Static: compiles enum_q.c with the node flags for x86-64-v3 (method 0) and for FP16 targets
   (method 16) and disassembles them: no half-precision (*sh, *ph) instruction may appear. A small
   _Float16 source is the positive control: the same search must find such instructions there.
2. Differential: build A is x86-64-v3, build B an FP16 target plus
   -fpermitted-flt-eval-methods=c11, which makes CPC_FP_OK 1 so that the cut and its
   certification run. On one or more small windows for each of the 18 (t, L) the cut allows, the
   survivors and all counters (nodes and cuts per depth included) must be the same. For t = 13..16,
   L = 4..8 the constants the cut reads (hex floats), the certification's reference values
   (31 digits, enough to identify an 80-bit long double) and its largest differences (dw, dk, dm,
   dc, as hex floats) must be the same text. A 1e-9 change to one weight must show up.
3. Today's guard: without that flag the cut is off in an FP16 build. test_current_guard_* record
   this; update them when the guard is repaired.

Where B runs: the CPU must list every instruction set B's flags allow. The one exception is
avx512fp16 itself, which is needed only if the disassembly of that very binary has an AVX512-FP16
instruction. On a CPU that has avx512fp16, a -march=native build (the node build) is compared too.
Whatever cannot run here is skipped and the reason printed.

What a pass means: computer-assisted evidence of identical arithmetic on these windows, on the
first E_1 slice of each (t, L), and for this compiler. Only two of the windows (t = 13, L = 5 and 6)
have a survivor; in the others the comparison rests on the node and cut counts. It is not a proof that the guard is
unnecessary, and it does not replace the check on a node or a mathematical review.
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
WINDOWS = IN_GATE + IN_GATE_NEW + MORE
GATE = {(t, L) for t, top in ((13, 8), (14, 7), (15, 7), (16, 8)) for L in range(4, top + 1)}
SLICES = [(t, L) for t in range(13, 17) for L in range(4, 9)]
# Includes enum_q.c unchanged and, when its constants dump exits, prints the certification's four
# largest differences exactly (the dump itself prints them with 4 digits).
HARNESS = '''#include "%s"
static void diffbits(void){ fprintf(stderr,"DIFFBITS %%La %%La %%La %%La\\n",cpc_dw,cpc_dk,cpc_dm,cpc_dc); }
__attribute__((constructor)) static void diffbits_at_exit(void){ atexit(diffbits); }
'''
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


def mnemonics(path):
    p = subprocess.run([OBJDUMP, '-d', '--no-show-raw-insn', path], capture_output=True, text=True, check=True)
    return re.findall(r'^\s*[0-9a-f]+:\t(?:\{\w+\} )?(\S+)', p.stdout, re.M)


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
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        ctl = os.path.join(tmp.name, 'control.c')
        with open(ctl, 'w') as fh:
            fh.write(CONTROL)
        cls.obj, jobs = {}, []
        for name, flags in {'v3': V3, **cls.targets}.items():
            for src, extra, kind in ((SRC, [TEST], 'enum_q'), (ctl, [], 'control')):
                if name == 'v3' and kind == 'control':
                    continue                      # x86-64-v3 has no half-precision arithmetic
                cls.obj[kind, name] = os.path.join(tmp.name, f'{kind}_{name}.o')
                jobs.append([*flags, *extra, '-c', '-o', cls.obj[kind, name], src])
        compile_all(jobs)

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
            with open('/proc/cpuinfo') as fh:
                text = fh.read()
        except OSError:
            skip('no /proc/cpuinfo to say what this CPU can run')
        cls.cpu = set((re.search(r'^flags\s*:(.*)$', text, re.M) or [0, ''])[1].split())
        model = (re.search(r'^model name\s*:\s*(.*)$', text, re.M) or [0, 'unknown CPU'])[1]
        cls.where = f'{model}, avx512fp16: {"yes" if "avx512fp16" in cls.cpu else "no"}'
        cls.targets = {'v3_fp16': FP16['v3_fp16']}
        native = NODE + ['-march=native']
        if cls.NATIVE and 'avx512fp16' in cls.cpu and eval_method(native) == 16:
            cls.targets['native'] = native
        for flags in cls.targets.values():
            if eval_method(flags) != 16:
                skip(f'this compiler gives evaluation method {eval_method(flags)}, not 16, for {" ".join(flags)}')
        sets = {'avx512' + m.lower() for m in re.findall(r'__AVX512(\w+?)__', ' '.join(macros(cls.targets['v3_fp16'])))}
        assert 'avx512fp16' in sets, sets
        missing = (V3_CPU | sets) - {'avx512fp16'} - cls.cpu
        if missing:
            skip(f'this CPU ({cls.where}) lacks {" ".join(sorted(missing))}, which the FP16 build may use')

    @classmethod
    def build(cls, jobs):
        """jobs: {name: gcc arguments}. FP16 builds are disassembled before anything runs them."""
        cls.exe = {n: os.path.join(cls.tmp, n) for n in jobs}
        compile_all([[*a, '-o', cls.exe[n], '-lm'] for n, a in jobs.items()])
        if 'avx512fp16' not in cls.cpu:
            for n in jobs:
                used = sorted(set(half_or_vmovw(mnemonics(cls.exe[n]))))
                if used:
                    skip(f'this CPU ({cls.where}) has no avx512fp16 and build {n} uses {" ".join(used)}')
        print(f'\n running on {cls.where}')

    def run_exe(self, name, mode, args, **env):
        full = {k: v for k, v in os.environ.items() if not k.startswith(('ENUM_Q_', 'CPC_TEST_'))}
        full.update(ENUM_Q_MODE=mode, ENUM_Q_TRACE='2', **env)
        p = subprocess.run([self.exe[name], *map(str, args)], env=full, capture_output=True, text=True, timeout=600)
        self.assertEqual(p.returncode, 0, (name, args, p.stderr[-500:]))
        return p.stdout, p.stderr

    def dump(self, name, t, L):
        """The constants dump of A1B0 (t, L), as test_cube_pair_consts_a.ConstsA.dump asks for it."""
        return self.run_exe('dump_' + name, 'A1B0', (t, L, 4 * t - 4 - L, 2), ENUM_Q_CUBE_PAIR_PROBE_A='1')


class Differential(Builds):
    """Build A (x86-64-v3) against each FP16 build B with the cut on."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        harness = os.path.join(cls.tmp, 'dump.c')
        with open(harness, 'w') as fh:
            fh.write(HARNESS % SRC)
        flags = {'A': V3, **{'B_' + k: f + C11 for k, f in cls.targets.items()}}
        dump = [TEST, '-DCK_DUMP_A=1', harness]
        jobs = {'dump_bump': [*V3, '-DCK_DUMP_A_BUMP=3', *dump]}
        for n, f in flags.items():
            jobs[n], jobs['dump_' + n] = [*f, TEST, SRC], [*f, *dump]
        cls.bs = [n for n in flags if n != 'A']
        cls.build(jobs)

    def test_windows_cover_the_gate(self):
        self.assertEqual({tuple(map(int, w[1].split()[:2])) for w in WINDOWS}, GATE)
        for n in self.bs:
            self.assertEqual(fp_ok(CC, self.targets[n[2:]] + C11), 1)

    def test_same_survivors_nodes_and_cuts(self):
        t0, lines, cuts = time.time(), 0, 0
        for mode, args in WINDOWS:
            t = int(args.split()[0])
            a_out, a_err = self.run_exe('A', mode, args.split(), **{CUT: '1'})
            a = counters(a_err)
            self.assertEqual((a['cpc_mode'], a['cpc_cert_fail'], a['cpc_ovf']), (1, 0, 0), args)
            self.assertGreater(a['cpc_cuts'], 0, args)
            lines, cuts = lines + len(a_out.splitlines()), cuts + a['cpc_cuts']
            print(f' t={t} L={args.split()[1]}: survivors {len(a_out.splitlines())}, '
                  f'nodes {sum(per_depth_nodes(a_err))}, cuts {a["cpc_cuts"]}')
            for n in self.bs:
                with self.subTest(build=n, window=args):
                    b_out, b_err = self.run_exe(n, mode, args.split(), **{CUT: '1'})
                    b = counters(b_err)
                    self.assertEqual((b['cpc_mode'], b['cpc_cert_fail'], b['cpc_ovf']), (1, 0, 0))
                    self.assertEqual(b_out, a_out)
                    self.assertEqual(per_depth_nodes(b_err), per_depth_nodes(a_err))
                    self.assertEqual(b['cpc_cuts'], a['cpc_cuts'])
                    self.assertEqual(depth_counts(b, 'cpc_cuts', t), depth_counts(a, 'cpc_cuts', t))
                    self.assertEqual(strip(b_err, NOTHING), strip(a_err, NOTHING))   # every other counter too
        self.assertGreater(lines, 0)
        print(f' {len(WINDOWS)} windows, {lines} survivors, {cuts} cuts, {time.time() - t0:.1f} s')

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

    def test_same_constants_bit_for_bit(self):
        compared = 0
        for t, L in SLICES:
            a, da = self.constants('A', t, L)
            self.assertEqual((da['cert']['pass'], da['cert']['reps']), ('1000', '1000'))
            for n in self.bs:
                with self.subTest(build=n, t=t, L=L):
                    b, db = self.constants(n, t, L)
                    self.assertEqual((db['cert']['pass'], db['cert']['reps']), ('1000', '1000'))
                    self.assertEqual(b, a)
                    compared += len(b)
        print(f' {len(SLICES)} slices, {compared} lines the same')

    def test_control_a_changed_weight_is_noticed(self):
        a, bumped = self.constants('A', 13, 5)[0], self.constants('bump', 13, 5)[0]
        diff = {x.split()[0] for x, y in zip(a, bumped) if x != y}
        self.assertEqual(len(a), len(bumped))
        self.assertLessEqual({'KAP', 'CERT', 'DIFFBITS'}, diff)


class CurrentGuard(Builds):
    """Records what the guard does today, not what it should do: update when CPC_FP_OK is repaired."""
    NATIVE = False

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        f = cls.targets['v3_fp16']
        cls.build({'B': [*f, TEST, SRC], 'dump_B': [*f, TEST, '-DCK_DUMP_A=1', SRC]})

    def test_current_guard_turns_the_cut_off_in_an_fp16_run(self):
        d = parse(self.dump('B', 13, 5)[0])
        self.assertEqual((d['cert']['pass'], d['cert']['reps']), ('0', '1000'))
        for mode, args in (WA6, T15):
            with self.subTest(window=args):
                on_out, on_err = self.run_exe('B', mode, args.split(), **{CUT: '1'})
                off_out, off_err = self.run_exe('B', mode, args.split(), **{CUT: '0'})
                c = counters(on_err)
                self.assertGreater(c['cpc_cert_fail'], 0)
                self.assertEqual((c['cpc_cuts'], c['cpc_ovf']), (0, 0))
                self.assertEqual((on_out, strip(on_err)), (off_out, strip(off_err)))


class CurrentGuardPredicate(unittest.TestCase):
    """The same record from the preprocessor alone, so it runs where an FP16 build cannot."""

    def test_current_guard_is_off_for_fp16_targets(self):
        need_compiler()
        seen = 0
        for name, flags in FP16.items():
            if eval_method(flags) == 16:
                with self.subTest(target=name):
                    self.assertEqual((fp_ok(CC, flags), fp_ok(CC, flags + C11)), (0, 1))
                    seen += 1
        if not seen:
            skip('this compiler gives evaluation method 16 for no FP16 target')


if __name__ == '__main__':
    unittest.main()
